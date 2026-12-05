"""Optimization jobs and trials (SPEC FR-6)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.repositories.base import BaseRepository

_JOB_COLUMNS = (
    "id, strategy_key, timeframe, instrument_ids, period_start, period_end, objective,"
    " sampler, trials, train_days, test_days, step_days, anchored, workers, initial_cash,"
    " commission_bps, spread_bps, slippage_bps, status, cancel_requested, progress_total,"
    " progress_done, best_params, metrics, report_path, error, created_at, started_at,"
    " finished_at"
)


@dataclass(frozen=True, slots=True)
class OptimizationJobRecord:
    id: int
    strategy_key: str
    timeframe: str
    instrument_ids: tuple[int, ...]
    period_start: str
    period_end: str
    objective: str
    sampler: str
    trials: int
    train_days: int
    test_days: int
    step_days: int
    anchored: bool
    workers: int
    initial_cash: float
    commission_bps: float
    spread_bps: float
    slippage_bps: float
    status: str
    cancel_requested: bool
    progress_total: int
    progress_done: int
    best_params: dict[str, Any] | None
    metrics: dict[str, Any] | None
    report_path: str | None
    error: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None


@dataclass(frozen=True, slots=True)
class OptimizationTrialRecord:
    id: int
    job_id: int
    window_index: int
    trial_index: int
    phase: str
    params: dict[str, Any]
    metrics: dict[str, Any]
    created_at: str


class OptimizationRepository(BaseRepository):
    def create(
        self,
        *,
        strategy_key: str,
        timeframe: str,
        instrument_ids: list[int],
        period_start: str,
        period_end: str,
        objective: str,
        sampler: str,
        trials: int,
        train_days: int,
        test_days: int,
        step_days: int,
        anchored: bool,
        workers: int,
        initial_cash: float,
        commission_bps: float,
        spread_bps: float,
        slippage_bps: float,
    ) -> int:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO optimization_jobs"
                " (strategy_key, timeframe, instrument_ids, period_start, period_end,"
                "  objective, sampler, trials, train_days, test_days, step_days, anchored,"
                "  workers, initial_cash, commission_bps, spread_bps, slippage_bps,"
                "  status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?)",
                (
                    strategy_key,
                    timeframe,
                    json.dumps(instrument_ids),
                    period_start,
                    period_end,
                    objective,
                    sampler,
                    trials,
                    train_days,
                    test_days,
                    step_days,
                    1 if anchored else 0,
                    workers,
                    initial_cash,
                    commission_bps,
                    spread_bps,
                    slippage_bps,
                    utc_now_iso(),
                ),
            )
            job_id = int(connection.exec_driver_sql("SELECT last_insert_rowid()").scalar_one())
        return job_id

    def get(self, job_id: int) -> OptimizationJobRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    f"SELECT {_JOB_COLUMNS} FROM optimization_jobs WHERE id = ?", (job_id,)
                )
                .mappings()
                .one_or_none()
            )
        return _to_job(row) if row is not None else None

    def list_jobs(self, limit: int = 50) -> list[OptimizationJobRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    f"SELECT {_JOB_COLUMNS} FROM optimization_jobs ORDER BY id DESC LIMIT ?",
                    (max(1, min(limit, 500)),),
                )
                .mappings()
                .all()
            )
        return [_to_job(row) for row in rows]

    def mark_running(self, job_id: int) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE optimization_jobs SET status = 'running', started_at = ? WHERE id = ?",
                (utc_now_iso(), job_id),
            )

    def update_progress(self, job_id: int, *, done: int, total: int) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE optimization_jobs SET progress_done = ?, progress_total = ? WHERE id = ?",
                (done, total, job_id),
            )

    def request_cancel(self, job_id: int) -> bool:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE optimization_jobs SET cancel_requested = 1"
                " WHERE id = ? AND status IN ('queued', 'running')",
                (job_id,),
            )
            row = connection.exec_driver_sql(
                "SELECT status FROM optimization_jobs WHERE id = ?", (job_id,)
            ).one_or_none()
        return row is not None and str(row[0]) in {"queued", "running"}

    def is_cancel_requested(self, job_id: int) -> bool:
        with self.engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT cancel_requested FROM optimization_jobs WHERE id = ?", (job_id,)
            ).one_or_none()
        return bool(row is not None and row[0])

    def finish(
        self,
        job_id: int,
        *,
        status: str,
        metrics: dict[str, Any] | None = None,
        best_params: dict[str, Any] | None = None,
        report_path: str | None = None,
        error: str | None = None,
    ) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE optimization_jobs SET status = ?, metrics = ?, best_params = ?,"
                " report_path = ?, error = ?, finished_at = ? WHERE id = ?",
                (
                    status,
                    json.dumps(metrics, ensure_ascii=False) if metrics is not None else None,
                    json.dumps(best_params, ensure_ascii=False)
                    if best_params is not None
                    else None,
                    report_path,
                    error,
                    utc_now_iso(),
                    job_id,
                ),
            )

    def add_trial(
        self,
        *,
        job_id: int,
        window_index: int,
        trial_index: int,
        phase: str,
        params: dict[str, Any],
        metrics: dict[str, Any],
    ) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO optimization_trials"
                " (job_id, window_index, trial_index, phase, params, metrics, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id,
                    window_index,
                    trial_index,
                    phase,
                    json.dumps(params, ensure_ascii=False),
                    json.dumps(metrics, ensure_ascii=False),
                    utc_now_iso(),
                ),
            )

    def list_trials(self, job_id: int, limit: int | None = None) -> list[OptimizationTrialRecord]:
        sql = (
            "SELECT id, job_id, window_index, trial_index, phase, params, metrics, created_at"
            " FROM optimization_trials WHERE job_id = ? ORDER BY id"
        )
        parameters: list[object] = [job_id]
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(max(1, limit))
        with self.engine.connect() as connection:
            rows = connection.exec_driver_sql(sql, tuple(parameters)).mappings().all()
        return [_to_trial(row) for row in rows]

    def count_trials(self, job_id: int) -> int:
        with self.engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT count(1) FROM optimization_trials WHERE job_id = ?", (job_id,)
            ).one()
        return int(row[0])


def _loads(value: object) -> dict[str, Any] | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    return cast(dict[str, Any], parsed) if isinstance(parsed, dict) else None


def _load_ids(value: object) -> tuple[int, ...]:
    try:
        parsed = json.loads(str(value)) if isinstance(value, str) else value
    except json.JSONDecodeError:
        return ()
    if not isinstance(parsed, list):
        return ()
    return tuple(int(item) for item in parsed)


def _to_job(row: RowMapping) -> OptimizationJobRecord:
    return OptimizationJobRecord(
        id=int(row["id"]),
        strategy_key=str(row["strategy_key"]),
        timeframe=str(row["timeframe"]),
        instrument_ids=_load_ids(row["instrument_ids"]),
        period_start=str(row["period_start"]),
        period_end=str(row["period_end"]),
        objective=str(row["objective"]),
        sampler=str(row["sampler"]),
        trials=int(row["trials"]),
        train_days=int(row["train_days"]),
        test_days=int(row["test_days"]),
        step_days=int(row["step_days"]),
        anchored=bool(row["anchored"]),
        workers=int(row["workers"]),
        initial_cash=float(row["initial_cash"]),
        commission_bps=float(row["commission_bps"]),
        spread_bps=float(row["spread_bps"]),
        slippage_bps=float(row["slippage_bps"]),
        status=str(row["status"]),
        cancel_requested=bool(row["cancel_requested"]),
        progress_total=int(row["progress_total"]),
        progress_done=int(row["progress_done"]),
        best_params=_loads(row["best_params"]),
        metrics=_loads(row["metrics"]),
        report_path=None if row["report_path"] is None else str(row["report_path"]),
        error=None if row["error"] is None else str(row["error"]),
        created_at=str(row["created_at"]),
        started_at=None if row["started_at"] is None else str(row["started_at"]),
        finished_at=None if row["finished_at"] is None else str(row["finished_at"]),
    )


def _to_trial(row: RowMapping) -> OptimizationTrialRecord:
    return OptimizationTrialRecord(
        id=int(row["id"]),
        job_id=int(row["job_id"]),
        window_index=int(row["window_index"]),
        trial_index=int(row["trial_index"]),
        phase=str(row["phase"]),
        params=_loads(row["params"]) or {},
        metrics=_loads(row["metrics"]) or {},
        created_at=str(row["created_at"]),
    )
