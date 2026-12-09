"""ML training service: silver bars -> logistic model artifact."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from app.repositories.instruments import InstrumentRepository
from sdk.ml import (
    latest_model_path,
    load_model,
    metrics,
    predict,
    save_model,
    train_logistic,
    training_frame,
)

logger = logging.getLogger(__name__)


class MLTrainError(ValueError):
    """Bad training request; surfaced as HTTP 400."""


class MLService:
    def __init__(
        self,
        *,
        store: ParquetStore,
        instruments: InstrumentRepository,
        model_path: Path | None = None,
    ) -> None:
        self._store = store
        self._instruments = instruments
        self._model_path = model_path or latest_model_path()

    def train(
        self,
        *,
        instrument_id: int,
        timeframe: Timeframe,
        horizon: int = 5,
        threshold: float = 0.55,
    ) -> dict[str, Any]:
        record = self._instruments.get(instrument_id)
        if record is None:
            raise MLTrainError(f"unknown instrument id {instrument_id}")
        if horizon < 1 or horizon > 100:
            raise MLTrainError("horizon must be within 1..100")
        bars = self._store.read_silver(instrument_id, timeframe)
        if bars.height < 120:
            raise MLTrainError("need at least 120 closed bars; sync history first")
        features, labels, timestamps, _ = training_frame(bars, horizon=horizon, threshold=0.0)
        if features.shape[0] < 100:
            raise MLTrainError("not enough rows after feature warmup")
        try:
            weights, bias, mean, std = train_logistic(features, labels)
        except ValueError as exc:
            raise MLTrainError(str(exc)) from exc
        probabilities = predict(features, weights, bias, mean, std)
        split = max(20, int(len(labels) * 0.8))
        report = metrics(labels[split:], probabilities[split:], threshold=threshold)
        metadata = {
            "instrument_id": instrument_id,
            "symbol": record.symbol,
            "timeframe": timeframe.value,
            "horizon": horizon,
            "rows": int(features.shape[0]),
            "threshold": threshold,
            "metrics": report,
            "trained_at": datetime.now(UTC).isoformat(),
        }
        path = save_model(
            weights=weights,
            bias=bias,
            mean=mean,
            std=std,
            metadata=metadata,
            path=self._model_path,
        )
        logger.info(
            "ml model trained",
            extra={"instrument_id": instrument_id, "rows": len(labels), "path": str(path)},
        )
        return {
            "status": "trained",
            "model_path": str(path),
            "instrument": {"id": record.id, "symbol": record.symbol},
            "timeframe": timeframe.value,
            "horizon": horizon,
            "rows": int(features.shape[0]),
            "metrics": report,
            "last_ts": timestamps[-1].isoformat() if timestamps else None,
        }

    def status(self) -> dict[str, Any]:
        model = load_model(self._model_path)
        if model is None:
            return {"trained": False, "model_path": str(self._model_path)}
        return {
            "trained": True,
            "model_path": str(self._model_path),
            "metadata": model.metadata,
            "features": list(model.metadata.get("features", [])),
        }

    def latest(self) -> Path:
        return self._model_path


__all__ = ["MLService", "MLTrainError"]
