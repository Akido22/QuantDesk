"""Repository for the per-instrument ML model registry (ADR-033)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, text


@dataclass(frozen=True, slots=True)
class MLModelRecord:
    id: int
    instrument_id: int
    symbol: str
    timeframe: str
    horizon: int
    threshold: float
    rows: int
    metrics: dict[str, float]
    path: str
    is_active: bool
    created_at: str


class MLModelRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create(
        self,
        *,
        instrument_id: int,
        symbol: str,
        timeframe: str,
        horizon: int,
        threshold: float,
        rows: int,
        path: str,
        created_at: str,
    ) -> int:
        with self._engine.begin() as conn:
            result = conn.execute(
                text(
                    "INSERT INTO ml_models "
                    "(instrument_id, symbol, timeframe, horizon, threshold, "
                    "rows, path, created_at) "
                    "VALUES (:instrument_id, :symbol, :timeframe, :horizon, "
                    ":threshold, :rows, :path, :created_at)"
                ),
                {
                    "instrument_id": instrument_id,
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "horizon": horizon,
                    "threshold": threshold,
                    "rows": rows,
                    "path": path,
                    "created_at": created_at,
                },
            )
            return int(result.lastrowid or 0)

    def finish(self, model_id: int, *, path: str, metrics: dict[str, float]) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text("UPDATE ml_models SET path = :path, metrics_json = :metrics WHERE id = :id"),
                {"path": path, "metrics": json.dumps(metrics), "id": model_id},
            )

    def get(self, model_id: int) -> MLModelRecord | None:
        with self._engine.connect() as conn:
            row = (
                conn.execute(text("SELECT * FROM ml_models WHERE id = :id"), {"id": model_id})
                .mappings()
                .first()
            )
        return _record(row) if row is not None else None

    def list_all(self) -> list[MLModelRecord]:
        with self._engine.connect() as conn:
            rows = (
                conn.execute(text("SELECT * FROM ml_models ORDER BY created_at DESC, id DESC"))
                .mappings()
                .all()
            )
        return [_record(row) for row in rows]

    def list_pair(self, instrument_id: int, timeframe: str) -> list[MLModelRecord]:
        with self._engine.connect() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT * FROM ml_models WHERE instrument_id = :instrument_id "
                        "AND timeframe = :timeframe ORDER BY created_at DESC, id DESC"
                    ),
                    {"instrument_id": instrument_id, "timeframe": timeframe},
                )
                .mappings()
                .all()
            )
        return [_record(row) for row in rows]

    def active(self, instrument_id: int, timeframe: str) -> MLModelRecord | None:
        with self._engine.connect() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT * FROM ml_models WHERE instrument_id = :instrument_id "
                        "AND timeframe = :timeframe AND is_active = 1"
                    ),
                    {"instrument_id": instrument_id, "timeframe": timeframe},
                )
                .mappings()
                .first()
            )
        return _record(row) if row is not None else None

    def activate(self, model_id: int) -> MLModelRecord | None:
        record = self.get(model_id)
        if record is None:
            return None
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE ml_models SET is_active = 0 "
                    "WHERE instrument_id = :instrument_id AND timeframe = :timeframe"
                ),
                {"instrument_id": record.instrument_id, "timeframe": record.timeframe},
            )
            conn.execute(
                text("UPDATE ml_models SET is_active = 1 WHERE id = :id"),
                {"id": model_id},
            )
        return self.get(model_id)

    def delete(self, model_id: int) -> MLModelRecord | None:
        record = self.get(model_id)
        if record is None:
            return None
        with self._engine.begin() as conn:
            conn.execute(text("DELETE FROM ml_models WHERE id = :id"), {"id": model_id})
        return record


def _record(row: Any) -> MLModelRecord:
    return MLModelRecord(
        id=int(row["id"]),
        instrument_id=int(row["instrument_id"]),
        symbol=str(row["symbol"]),
        timeframe=str(row["timeframe"]),
        horizon=int(row["horizon"]),
        threshold=float(row["threshold"]),
        rows=int(row["rows"]),
        metrics=dict(json.loads(row["metrics_json"] or "{}")),
        path=str(row["path"]),
        is_active=bool(row["is_active"]),
        created_at=str(row["created_at"]),
    )
