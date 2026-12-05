"""Backtest runs (SPEC §10 `runs`, FR-5)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.repositories.base import BaseRepository

_COLUMNS = (
    "id, strategy_id, kind, params, period_start, period_end, status, metrics,"
    " report_path, started_at, finished_at"
)


@dataclass(frozen=True, slots=True)
class RunRecord:
    id: int
    strategy_id: int | None
    kind: str
    params: dict[str, Any]
    period_start: str | None
    period_end: str | None
    status: str
    metrics: dict[str, Any] | None
    report_path: str | None
    started_at: str | None
    finished_at: str | None


class RunRepository(BaseRepository):
    def create(
        self,
        *,
        strategy_id: int | None,
        kind: str,
        params: dict[str, Any],
        period_start: str | None,
        period_end: str | None,
    ) -> int:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO runs"
                " (strategy_id, kind, params, period_start, period_end, status, started_at)"
                " VALUES (?, ?, ?, ?, ?, 'running', ?)",
                (
                    strategy_id,
                    kind,
                    json.dumps(params, ensure_ascii=False),
                    period_start,
                    period_end,
                    utc_now_iso(),
                ),
            )
            run_id = int(connection.exec_driver_sql("SELECT last_insert_rowid()").scalar_one())
        return run_id

    def finish(
        self,
        run_id: int,
        *,
        status: str,
        metrics: dict[str, Any] | None,
        report_path: str | None,
    ) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE runs SET status = ?, metrics = ?, report_path = ?, finished_at = ?"
                " WHERE id = ?",
                (
                    status,
                    json.dumps(metrics, ensure_ascii=False) if metrics is not None else None,
                    report_path,
                    utc_now_iso(),
                    run_id,
                ),
            )

    def get(self, run_id: int) -> RunRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(f"SELECT {_COLUMNS} FROM runs WHERE id = ?", (run_id,))
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def list(self, *, kind: str = "backtest", limit: int = 50) -> list[RunRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    f"SELECT {_COLUMNS} FROM runs WHERE kind = ? ORDER BY id DESC LIMIT ?",
                    (kind, max(1, min(limit, 500))),
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]


def _loads(value: object) -> dict[str, Any] | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    return cast(dict[str, Any], parsed) if isinstance(parsed, dict) else None


def _to_record(row: RowMapping) -> RunRecord:
    strategy_id = row["strategy_id"]
    return RunRecord(
        id=int(row["id"]),
        strategy_id=int(strategy_id) if strategy_id is not None else None,
        kind=str(row["kind"]),
        params=_loads(row["params"]) or {},
        period_start=None if row["period_start"] is None else str(row["period_start"]),
        period_end=None if row["period_end"] is None else str(row["period_end"]),
        status=str(row["status"]),
        metrics=_loads(row["metrics"]),
        report_path=None if row["report_path"] is None else str(row["report_path"]),
        started_at=None if row["started_at"] is None else str(row["started_at"]),
        finished_at=None if row["finished_at"] is None else str(row["finished_at"]),
    )
