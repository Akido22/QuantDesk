"""Backtest orchestration: load silver -> run the engine -> persist the report.

The service owns no trading logic: it validates the request, converts stored
bars into events, calls `engine.BacktestEngine`, saves the report file and the
`runs` row. Reproducibility is checked by `result_hash` computed by the engine.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import Engine

from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from app.models.signals import StrategyRecord
from app.repositories.instruments import InstrumentRepository
from app.repositories.runs import RunRecord, RunRepository
from app.repositories.strategies import StrategyRepository
from app.services.bars import load_bars
from engine.backtest import BacktestConfig, BacktestEngine, BacktestError, StrategyLike
from engine.costs import CostModel
from engine.events import BarEvent
from sdk.registry import create_strategy

logger = logging.getLogger(__name__)


class BacktestRequestError(ValueError):
    """Invalid run request — surfaced as HTTP 400."""


class BacktestRunNotFoundError(LookupError):
    """Unknown run id — surfaced as HTTP 404."""

    def __init__(self, run_id: int) -> None:
        super().__init__(f"backtest run {run_id} not round")
        self.run_id = run_id


@dataclass(frozen=True, slots=True)
class PortfolioAllocation:
    instrument_id: int
    strategy_key: str
    weight_pct: float = 100.0


@dataclass(frozen=True, slots=True)
class BacktestParams:
    strategy_key: str
    instrument_ids: tuple[int, ...]
    timeframe: Timeframe
    start: date
    end: date
    initial_cash: float = 10_000.0
    position_size_pct: float = 100.0
    max_holding_bars: int = 0
    participation: float = 1.0
    commission_bps: float = 5.0
    spread_bps: float = 2.0
    slippage_bps: float = 1.0
    allow_shorts: bool = False
    allocations: tuple[PortfolioAllocation, ...] = ()

    def validate(self) -> None:
        if not self.instrument_ids and not self.allocations:
            raise BacktestRequestError("at least one instrument is required")
        if self.allocations:
            ids = [item.instrument_id for item in self.allocations]
            if len(ids) != len(set(ids)):
                raise BacktestRequestError("allocations must use unique instruments")
            total = sum(item.weight_pct for item in self.allocations)
            if total > 100.0 + 1e-9:
                raise BacktestRequestError("allocation weights must not exceed 100%")
            if any(item.weight_pct <= 0 for item in self.allocations):
                raise BacktestRequestError("allocation weights must be positive")
            if any(not item.strategy_key for item in self.allocations):
                raise BacktestRequestError("allocation strategy_key is required")
        if self.end < self.start:
            raise BacktestRequestError("end date must not be before start date")
        if (self.end - self.start).days > 5 * 365:
            raise BacktestRequestError("period longer than 5 years is not supported in M3")
        if self.initial_cash <= 0:
            raise BacktestRequestError("initial_cash must be positive")
        if not 0 < self.position_size_pct <= 100:
            raise BacktestRequestError("position_size_pct must be within (0, 100]")
        if self.max_holding_bars < 0:
            raise BacktestRequestError("max_holding_bars must be non-negative")
        if not 0 < self.participation <= 1:
            raise BacktestRequestError("participation must be within (0, 1]")

    def config(self) -> BacktestConfig:
        return BacktestConfig(
            initial_cash=self.initial_cash,
            position_size_pct=self.position_size_pct,
            max_holding_bars=self.max_holding_bars,
            participation=self.participation,
            allow_shorts=self.allow_shorts,
            position_size_pct_by_instrument={
                item.instrument_id: item.weight_pct for item in self.allocations
            },
            costs=CostModel(
                commission_bps=self.commission_bps,
                spread_bps=self.spread_bps,
                slippage_bps=self.slippage_bps,
            ),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "strategy_key": self.strategy_key,
            "instrument_ids": list(self.instrument_ids),
            "timeframe": self.timeframe.value,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "initial_cash": self.initial_cash,
            "position_size_pct": self.position_size_pct,
            "max_holding_bars": self.max_holding_bars,
            "participation": self.participation,
            "commission_bps": self.commission_bps,
            "spread_bps": self.spread_bps,
            "slippage_bps": self.slippage_bps,
        }


class BacktestService:
    def __init__(
        self,
        *,
        store: ParquetStore,
        engine: Engine,
        runs: RunRepository,
        strategies: StrategyRepository,
        instruments: InstrumentRepository,
        report_dir: Path,
    ) -> None:
        self._store = store
        self._engine = engine
        self._runs = runs
        self._strategies = strategies
        self._instruments = instruments
        self._report_dir = report_dir

    # -- execution ----------------------------------------------------------

    def run(self, params: BacktestParams) -> dict[str, Any]:
        params.validate()
        strategy_map: dict[int, StrategyLike] | None = None
        strategy_record: StrategyRecord | None = None
        strategy: StrategyLike | None = None
        if params.allocations:
            strategy_map = {}
            for allocation in params.allocations:
                candidate = self._strategies.get_by_key(allocation.strategy_key)
                if candidate is None:
                    raise BacktestRequestError(f"unknown strategy {allocation.strategy_key!r}")
                if strategy_record is None:
                    strategy_record = candidate
                strategy_map[allocation.instrument_id] = create_strategy(
                    candidate.key, candidate.params
                )
            effective_ids = [item.instrument_id for item in params.allocations]
        else:
            strategy_record = self._strategies.get_by_key(params.strategy_key)
            if strategy_record is None:
                raise BacktestRequestError(f"unknown strategy {params.strategy_key!r}")
            strategy = create_strategy(strategy_record.key, strategy_record.params)
            effective_ids = list(params.instrument_ids)
        if strategy_record is None:  # pragma: no cover - guarded above
            raise BacktestRequestError("no strategy selected")

        instruments = []
        bars: dict[int, list[BarEvent]] = {}
        start_dt = datetime.combine(params.start, time.min, tzinfo=UTC)
        end_dt = datetime.combine(params.end, time.max, tzinfo=UTC)
        for instrument_id in effective_ids:
            instrument_record = self._instruments.get(instrument_id)
            if instrument_record is None:
                raise BacktestRequestError(f"unknown instrument id {instrument_id}")
            instruments.append({"id": instrument_record.id, "symbol": instrument_record.symbol})
            loaded = self._load_bars(instrument_id, params.timeframe, start_dt, end_dt)
            if loaded:
                bars[instrument_id] = loaded
        if not bars:
            raise BacktestRequestError(
                "no closed bars for the requested instruments and period; sync history first"
            )

        run_id = self._runs.create(
            strategy_id=strategy_record.id,
            kind="backtest",
            params=params.as_dict(),
            period_start=params.start.isoformat(),
            period_end=params.end.isoformat(),
        )
        logger.info(
            "backtest started",
            extra={
                "run_id": run_id,
                "strategy": params.strategy_key,
                "instruments": len(bars),
                "timeframe": params.timeframe.value,
            },
        )
        try:
            engine_strategy = strategy_map if strategy_map is not None else strategy
            if engine_strategy is None:  # pragma: no cover - guarded above
                raise BacktestRequestError("no strategy selected")
            outcome = BacktestEngine(engine_strategy, params.config()).run(bars)
        except BacktestError as exc:
            self._runs.finish(
                run_id, status="failed", metrics={"error": str(exc)}, report_path=None
            )
            raise BacktestRequestError(str(exc)) from exc

        report = {
            "run_id": run_id,
            "strategy": {
                "key": "portfolio" if params.allocations else strategy_record.key,
                "name": "Portfolio" if params.allocations else strategy_record.name,
                "params": dict(params.config().as_dict()),
            },
            "allocations": [
                {
                    "instrument_id": item.instrument_id,
                    "strategy_key": item.strategy_key,
                    "weight_pct": item.weight_pct,
                }
                for item in params.allocations
            ],
            "params": params.as_dict(),
            "instruments": instruments,
            "timeframe": params.timeframe.value,
            "period": {"start": params.start.isoformat(), "end": params.end.isoformat()},
            "metrics": outcome.metrics,
            "pnl_histogram": outcome.pnl_histogram,
            "equity": outcome.equity,
            "trades": outcome.trades,
            "fills": outcome.fills,
            "bars_processed": outcome.bars_processed,
            "duration_ms": outcome.duration_ms,
            "result_hash": outcome.result_hash,
        }
        report_path = self._write_report(run_id, report)
        self._runs.finish(
            run_id,
            status="done",
            metrics={**outcome.metrics, "result_hash": outcome.result_hash},
            report_path=str(report_path),
        )
        logger.info(
            "backtest finished",
            extra={
                "run_id": run_id,
                "trades": outcome.metrics["trades"],
                "duration_ms": outcome.duration_ms,
            },
        )
        return {
            "run_id": run_id,
            "status": "done",
            "strategy_key": "portfolio" if params.allocations else strategy_record.key,
            "timeframe": params.timeframe.value,
            "period": {"start": params.start.isoformat(), "end": params.end.isoformat()},
            "instruments": instruments,
            "metrics": outcome.metrics,
            "pnl_histogram": outcome.pnl_histogram,
            "bars_processed": outcome.bars_processed,
            "duration_ms": outcome.duration_ms,
            "result_hash": outcome.result_hash,
        }

    # -- reads --------------------------------------------------------------

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        return [_summary(record) for record in self._runs.list(kind="backtest", limit=limit)]

    def report(self, run_id: int) -> dict[str, Any]:
        record = self._runs.get(run_id)
        if record is None or record.kind != "backtest":
            raise BacktestRunNotFoundError(run_id)
        if record.report_path is None:
            raise BacktestRunNotFoundError(run_id)
        path = Path(record.report_path)
        if not path.is_file():
            raise BacktestRunNotFoundError(run_id)
        payload = json.loads(path.read_text(encoding="utf-8"))
        return cast(dict[str, Any], payload)

    def compare_equity(self, run_ids: list[int]) -> list[dict[str, Any]]:
        series: list[dict[str, Any]] = []
        for run_id in run_ids[:5]:
            report = self.report(run_id)
            series.append(
                {
                    "run_id": run_id,
                    "strategy_key": report.get("strategy_key"),
                    "initial_cash": (report.get("metrics") or {}).get("initial_cash"),
                    "equity": report.get("equity") or [],
                }
            )
        return series

    def compare(self, run_ids: list[int]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for run_id in run_ids:
            record = self._runs.get(run_id)
            if record is None or record.kind != "backtest":
                raise BacktestRunNotFoundError(run_id)
            result.append(_summary(record))
        return result

    def trades_csv(self, run_id: int) -> str:
        report = self.report(run_id)
        buffer = io.StringIO()
        fieldnames = [
            "instrument_id",
            "side",
            "qty",
            "entry_ts",
            "exit_ts",
            "entry_price",
            "exit_price",
            "gross_pnl",
            "fees",
            "pnl",
            "pnl_pct",
            "bars_held",
            "exit_reason",
        ]
        writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for trade in report.get("trades", []):
            writer.writerow(trade)
        return buffer.getvalue()

    # -- helpers ------------------------------------------------------------

    def _load_bars(
        self,
        instrument_id: int,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> list[BarEvent]:
        return load_bars(self._store, instrument_id, timeframe, start, end)

    def _write_report(self, run_id: int, report: dict[str, Any]) -> Path:
        self._report_dir.mkdir(parents=True, exist_ok=True)
        path = self._report_dir / f"backtest-{run_id}.json"
        temporary = path.with_name(f".tmp-{uuid4().hex}-{path.name}")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, path)
        return path


def _summary(record: RunRecord) -> dict[str, Any]:
    metrics = record.metrics or {}
    params = record.params
    return {
        "run_id": record.id,
        "status": record.status,
        "strategy_key": params.get("strategy_key"),
        "timeframe": params.get("timeframe"),
        "period": {"start": record.period_start, "end": record.period_end},
        "instrument_ids": params.get("instrument_ids", []),
        "started_at": record.started_at,
        "finished_at": record.finished_at,
        "metrics": metrics,
        "result_hash": metrics.get("result_hash"),
    }


__all__ = [
    "BacktestParams",
    "BacktestRequestError",
    "BacktestRunNotFoundError",
    "BacktestService",
    "timedelta",
]
