"""ML training service + model registry (ADR-033)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from app.repositories.instruments import InstrumentRepository
from app.repositories.ml_models import MLModelRecord, MLModelRepository
from sdk.ml import (
    load_model,
    metrics,
    predict,
    save_model,
    train_logistic,
    training_frame,
)
from sdk.ml import (
    walk_forward as walk_forward_core,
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
        models: MLModelRepository,
        model_dir: Path,
    ) -> None:
        self._store = store
        self._instruments = instruments
        self._models = models
        self._model_dir = model_dir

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
        self._model_dir.mkdir(parents=True, exist_ok=True)
        artifact = self._model_dir / f"{instrument_id}-{timeframe.value}-{uuid4().hex[:10]}.json"
        save_model(
            weights=weights,
            bias=bias,
            mean=mean,
            std=std,
            metadata={
                "instrument_id": instrument_id,
                "symbol": record.symbol,
                "timeframe": timeframe.value,
                "horizon": horizon,
                "rows": int(features.shape[0]),
                "threshold": threshold,
                "metrics": report,
                "trained_at": datetime.now(UTC).isoformat(),
            },
            path=artifact,
        )
        model_id = self._models.create(
            instrument_id=instrument_id,
            symbol=record.symbol,
            timeframe=timeframe.value,
            horizon=horizon,
            threshold=threshold,
            rows=int(features.shape[0]),
            path=str(artifact),
            created_at=datetime.now(UTC).isoformat(),
        )
        self._models.finish(model_id, path=str(artifact), metrics=report)
        active = self._models.activate(model_id)
        self.write_manifest()
        logger.info(
            "ml model trained",
            extra={"model_id": model_id, "instrument_id": instrument_id, "rows": len(labels)},
        )
        return {
            "status": "trained",
            "model_id": model_id,
            "active": active.is_active if active is not None else True,
            "model_path": str(artifact),
            "instrument": {"id": record.id, "symbol": record.symbol},
            "timeframe": timeframe.value,
            "horizon": horizon,
            "rows": int(features.shape[0]),
            "metrics": report,
            "last_ts": timestamps[-1].isoformat() if timestamps else None,
        }

    def walk_forward(
        self,
        *,
        instrument_id: int,
        timeframe: Timeframe,
        horizon: int = 5,
        windows: int = 5,
        threshold: float = 0.55,
    ) -> dict[str, Any]:
        record = self._instruments.get(instrument_id)
        if record is None:
            raise MLTrainError(f"unknown instrument id {instrument_id}")
        bars = self._store.read_silver(instrument_id, timeframe)
        if bars.height < 150:
            raise MLTrainError("need at least 150 closed bars; sync history first")
        features, labels, timestamps, _ = training_frame(bars, horizon=horizon, threshold=0.0)
        try:
            result = walk_forward_core(features, labels, windows=windows, threshold=threshold)
        except ValueError as exc:
            raise MLTrainError(str(exc)) from exc
        return {
            "status": "ok",
            "instrument": {"id": record.id, "symbol": record.symbol},
            "timeframe": timeframe.value,
            "horizon": horizon,
            "rows": int(features.shape[0]),
            "last_ts": timestamps[-1].isoformat() if timestamps else None,
            **result,
        }

    def list_models(self) -> list[dict[str, Any]]:
        return [_out(record) for record in self._models.list_all()]

    def activate(self, model_id: int) -> dict[str, Any] | None:
        record = self._models.activate(model_id)
        return _out(record) if record is not None else None

    def status(
        self,
        *,
        model_id: int | None = None,
        instrument_id: int | None = None,
        timeframe: str | None = None,
    ) -> dict[str, Any]:
        record: MLModelRecord | None = None
        if model_id is not None:
            record = self._models.get(model_id)
        elif instrument_id is not None and timeframe is not None:
            record = self._models.active(instrument_id, timeframe)
        else:
            models = self._models.list_all()
            record = models[0] if models else None
        if record is None:
            return {"trained": False, "model_path": str(self._model_dir / "latest.json")}
        model = load_model(Path(record.path))
        if model is None:
            return {"trained": False, "model_path": record.path, "model_id": record.id}
        return {
            "trained": True,
            "model_id": record.id,
            "active": record.is_active,
            "model_path": record.path,
            "metadata": model.metadata,
            "features": list(model.metadata.get("features", [])),
        }

    def manifest(self) -> dict[str, str]:
        """Active model id per `instrument_id:timeframe` for the SDK."""
        return {
            f"{record.instrument_id}:{record.timeframe}": record.path
            for record in self._models.list_all()
            if record.is_active
        }

    def write_manifest(self) -> Path:
        path = self._model_dir / "registry.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.manifest()), encoding="utf-8")
        return path

    def delete(self, model_id: int) -> dict[str, Any] | None:
        record = self._models.get(model_id)
        if record is None:
            return None
        self._remove_artifact(record)
        self._models.delete(model_id)
        if record.is_active:
            remaining = self._models.list_pair(record.instrument_id, record.timeframe)
            if remaining:
                self._models.activate(remaining[0].id)
        self.write_manifest()
        return _out(record)

    def prune(self, *, keep: int = 5) -> dict[str, Any]:
        if keep < 1 or keep > 100:
            raise MLTrainError("keep must be within 1..100")
        removed: list[int] = []
        pairs = {(record.instrument_id, record.timeframe) for record in self._models.list_all()}
        for instrument_id, timeframe in pairs:
            records = self._models.list_pair(instrument_id, timeframe)
            active = [record for record in records if record.is_active]
            inactive = [record for record in records if not record.is_active]
            drop = inactive[max(0, keep - len(active)) :]
            for record in drop:
                self._remove_artifact(record)
                self._models.delete(record.id)
                removed.append(record.id)
        self.write_manifest()
        return {"status": "pruned", "removed": removed, "count": len(removed)}

    def _remove_artifact(self, record: MLModelRecord) -> None:
        artifact = Path(record.path)
        try:
            artifact.resolve().relative_to(self._model_dir.resolve())
        except ValueError:
            logger.warning("ml artifact outside model dir; row deleted only")
            return
        artifact.unlink(missing_ok=True)


def _out(record: MLModelRecord) -> dict[str, Any]:
    return {
        "id": record.id,
        "instrument_id": record.instrument_id,
        "symbol": record.symbol,
        "timeframe": record.timeframe,
        "horizon": record.horizon,
        "threshold": record.threshold,
        "rows": record.rows,
        "metrics": record.metrics,
        "path": record.path,
        "is_active": record.is_active,
        "created_at": record.created_at,
    }


__all__ = ["MLService", "MLTrainError"]
