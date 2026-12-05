"""Signals repository (SPEC §10 `signals`, FR-4)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.models.market import Timeframe
from app.models.signals import SignalRecord, SignalSide, SignalStatus
from app.repositories.base import BaseRepository

_SELECT = """
    SELECT s.id, s.strategy_id, st.code_ref AS strategy_key, st.name AS strategy_name,
           s.instrument_id, i.symbol, s.timeframe, s.side, s.entry, s.stop, s.take,
           s.confidence, s.reasons, s.status, s.created_at, s.expires_at
    FROM signals s
    JOIN strategies st ON st.id = s.strategy_id
    JOIN instruments i ON i.id = s.instrument_id
"""


class SignalRepository(BaseRepository):
    def insert(
        self,
        *,
        strategy_id: int,
        instrument_id: int,
        timeframe: Timeframe,
        side: SignalSide,
        entry: float,
        stop: float,
        take: float,
        confidence: float,
        reasons: tuple[str, ...],
        expires_at: str | None,
        created_at: str | None = None,
    ) -> int:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO signals"
                " (strategy_id, instrument_id, timeframe, side, entry, stop, take,"
                "  confidence, reasons, status, created_at, expires_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)",
                (
                    strategy_id,
                    instrument_id,
                    timeframe.value,
                    side.value,
                    entry,
                    stop,
                    take,
                    confidence,
                    json.dumps(list(reasons), ensure_ascii=False),
                    created_at or utc_now_iso(),
                    expires_at,
                ),
            )
            signal_id = int(connection.exec_driver_sql("SELECT last_insert_rowid()").scalar_one())
        return signal_id

    def get(self, signal_id: int) -> SignalRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(f"{_SELECT} WHERE s.id = ?", (signal_id,))
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def recent_exists(
        self,
        *,
        strategy_id: int,
        instrument_id: int,
        side: SignalSide,
        since: datetime,
    ) -> bool:
        with self.engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT 1 FROM signals"
                " WHERE strategy_id = ? AND instrument_id = ? AND side = ?"
                "   AND created_at >= ? AND status IN ('new', 'acknowledged')"
                " LIMIT 1",
                (strategy_id, instrument_id, side.value, since.isoformat(timespec="seconds")),
            ).first()
        return row is not None

    def list(
        self,
        *,
        status: str | None = None,
        strategy_id: int | None = None,
        instrument_id: int | None = None,
        limit: int = 100,
    ) -> list[SignalRecord]:
        clauses: list[str] = []
        parameters: list[Any] = []
        if status is not None:
            clauses.append("s.status = ?")
            parameters.append(status)
        if strategy_id is not None:
            clauses.append("s.strategy_id = ?")
            parameters.append(strategy_id)
        if instrument_id is not None:
            clauses.append("s.instrument_id = ?")
            parameters.append(instrument_id)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        parameters.append(max(1, min(limit, 1000)))
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    f"{_SELECT}{where} ORDER BY s.id DESC LIMIT ?", tuple(parameters)
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]

    def acknowledge(self, signal_id: int) -> bool:
        with self.engine.begin() as connection:
            cursor = connection.exec_driver_sql(
                "UPDATE signals SET status = 'acknowledged' WHERE id = ? AND status = 'new'",
                (signal_id,),
            )
            return cursor.rowcount > 0

    def expire(self, *, before: datetime) -> int:
        with self.engine.begin() as connection:
            cursor = connection.exec_driver_sql(
                "UPDATE signals SET status = 'expired'"
                " WHERE status = 'new' AND expires_at IS NOT NULL AND expires_at < ?",
                (before.isoformat(timespec="seconds"),),
            )
            return int(cursor.rowcount)


def _to_record(row: RowMapping) -> SignalRecord:
    raw_reasons = row["reasons"]
    reasons: tuple[str, ...] = ()
    if isinstance(raw_reasons, str) and raw_reasons:
        try:
            parsed = json.loads(raw_reasons)
        except json.JSONDecodeError:
            parsed = []
        if isinstance(parsed, list):
            reasons = tuple(str(item) for item in parsed)
    try:
        timeframe = Timeframe(str(row["timeframe"]))
    except ValueError:
        timeframe = Timeframe.H1
    return SignalRecord(
        id=int(row["id"]),
        strategy_id=int(row["strategy_id"]),
        strategy_key=str(row["strategy_key"]),
        strategy_name=str(row["strategy_name"]),
        instrument_id=int(row["instrument_id"]),
        symbol=str(row["symbol"]),
        timeframe=timeframe,
        side=SignalSide(str(row["side"])),
        entry=None if row["entry"] is None else float(row["entry"]),
        stop=None if row["stop"] is None else float(row["stop"]),
        take=None if row["take"] is None else float(row["take"]),
        confidence=float(row["confidence"]),
        reasons=reasons,
        status=str(row["status"]),
        created_at=str(row["created_at"]),
        expires_at=None if row["expires_at"] is None else str(row["expires_at"]),
    )


__all__ = ["SignalRepository", "SignalStatus"]
