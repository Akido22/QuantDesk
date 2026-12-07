"""SQL for the user-strategy signal audit trail."""

from __future__ import annotations

import json

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.models.strategy_definition_signals import StrategyDefinitionSignalRecord
from app.repositories.base import BaseRepository


class StrategyDefinitionSignalRepository(BaseRepository):
    def create(
        self,
        *,
        definition_id: int,
        instrument_id: int,
        side: str,
        entry: float,
        stop: float,
        take: float,
        confidence: float,
        qty: float,
        reasons: list[str],
        status: str,
        order_ref: str | None,
        message: str | None,
    ) -> StrategyDefinitionSignalRecord:
        with self.engine.begin() as connection:
            result = connection.exec_driver_sql(
                "INSERT INTO strategy_definition_signals"
                " (definition_id, instrument_id, side, entry, stop, take, confidence,"
                "  qty, reasons, status, order_ref, message, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    definition_id,
                    instrument_id,
                    side,
                    entry,
                    stop,
                    take,
                    confidence,
                    qty,
                    json.dumps(reasons),
                    status,
                    order_ref,
                    message,
                    utc_now_iso(),
                ),
            )
            new_id = int(result.lastrowid or 0)
        record = self.get(new_id)
        if record is None:  # pragma: no cover - just inserted
            raise RuntimeError("strategy signal vanished after insert")
        return record

    def get(self, signal_id: int) -> StrategyDefinitionSignalRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    "SELECT * FROM strategy_definition_signals WHERE id = ?",
                    (signal_id,),
                )
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def list(self, definition_id: int, limit: int = 50) -> list[StrategyDefinitionSignalRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    "SELECT * FROM strategy_definition_signals"
                    " WHERE definition_id = ? ORDER BY id DESC LIMIT ?",
                    (definition_id, limit),
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]


def _to_record(row: RowMapping) -> StrategyDefinitionSignalRecord:
    raw_reasons = row["reasons"]
    reasons: list[str] = []
    if isinstance(raw_reasons, str):
        parsed = json.loads(raw_reasons)
        if isinstance(parsed, list):
            reasons = [str(item) for item in parsed]
    return StrategyDefinitionSignalRecord(
        id=int(row["id"]),
        definition_id=int(row["definition_id"]),
        instrument_id=int(row["instrument_id"]),
        side=str(row["side"]),
        entry=float(row["entry"]),
        stop=float(row["stop"]),
        take=float(row["take"]),
        confidence=float(row["confidence"]),
        qty=float(row["qty"]),
        reasons=tuple(reasons),
        status=str(row["status"]),
        order_ref=None if row["order_ref"] is None else str(row["order_ref"]),
        message=None if row["message"] is None else str(row["message"]),
        created_at=str(row["created_at"]),
    )


__all__ = ["StrategyDefinitionSignalRepository"]
