"""Walk-forward optimization (SPEC FR-6).

One job = one strategy over a period split into IS/OOS windows. Inside a window
the sampler proposes parameter sets; each set is backtested in its own process
(`ProcessPoolExecutor`, up to `workers`), the best IS candidate is then checked on
the OOS slice, and every trial is persisted in `optimization_trials`.

Grid/random sampling shares one candidate list across windows (comparable trials);
Optuna runs a fresh TPE study per window (a study must not leak future windows
into the past). Progress lives in SQLite, so the UI polls it and a cancel request
is visible between batches.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import Engine

from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from app.repositories.instruments import InstrumentRepository
from app.repositories.optimizations import OptimizationJobRecord, OptimizationRepository
from app.repositories.strategies import StrategyRepository
from app.services.bars import load_bars
from engine.backtest import BacktestConfig, BacktestEngine, BacktestError
from engine.costs import CostModel
from engine.events import BarEvent
from engine.optimization import (
    OBJECTIVES,
    OptimizationError,
    WalkForwardWindow,
    aggregate_oos,
    generate_windows,
    multiple_testing_accounting,
    objective_value,
)
from sdk.registry import create_strategy, strategy_keys
from sdk.search_space import (
    ParamSpec,
    ParamValue,
    SearchSpaceError,
    grid,
    sample_random,
    search_space,
    validate_params,
)

logger = logging.getLogger(__name__)

SAMPLERS = ("grid", "random", "optuna")
DEFAULT_SEED = 42
_KNOWN_STRATEGIES = set(strategy_keys())


class OptimizationRequestError(ValueError):
    """Invalid job request — HTTP 400."""


class OptimizationNotFoundError(LookupError):
    """Unknown job id — HTTP 404."""

    def __init__(self, job_id: int) -> None:
        super().__init__(f"optimization job {job_id} not found")
        self.job_id = job_id


class OptimizationCancelledError(Exception):
    """The operator asked to stop; partial trials stay in the database."""


@dataclass(frozen=True, slots=True)
class OptimizationParams:
    strategy_key: str
    instrument_ids: tuple[int, ...]
    timeframe: Timeframe
    start: date
    end: date
    objective: str = "sharpe"
    sampler: str = "random"
    trials: int = 50
    train_days: int = 30
    test_days: int = 7
    step_days: int = 7
    anchored: bool = False
    workers: int = 4
    initial_cash: float = 10_000.0
    commission_bps: float = 5.0
    spread_bps: float = 2.0
    slippage_bps: float = 1.0

    def validate(self) -> None:
        if not self.instrument_ids:
            raise OptimizationRequestError("at least one instrument is required")
        if self.strategy_key not in _KNOWN_STRATEGIES:
            raise OptimizationRequestError(f"unknown strategy {self.strategy_key!r}")
        if self.objective not in OBJECTIVES:
            raise OptimizationRequestError(f"unknown objective {self.objective!r}")
        if self.sampler not in SAMPLERS:
            raise OptimizationRequestError(f"unknown sampler {self.sampler!r}")
        if not 1 <= self.trials <= 2000:
            raise OptimizationRequestError("trials must be within [1, 2000]")
        if not 1 <= self.workers <= 8:
            raise OptimizationRequestError("workers must be within [1, 8]")
        if self.end <= self.start:
            raise OptimizationRequestError("end date must be after start date")
        if (self.end - self.start).days > 5 * 365:
            raise OptimizationRequestError("period longer than 5 years is not supported")
        if (self.end - self.start).days < self.train_days + self.test_days:
            raise OptimizationRequestError(
                "period is shorter than one train+test window; extend the period"
            )
        if self.train_days <= 0 or self.test_days <= 0 or self.step_days <= 0:
            raise OptimizationRequestError("train/test/step days must be positive")
        try:
            search_space(self.strategy_key)
        except SearchSpaceError as exc:
            raise OptimizationRequestError(str(exc)) from exc

    def as_dict(self) -> dict[str, Any]:
        return {
            "strategy_key": self.strategy_key,
            "instrument_ids": list(self.instrument_ids),
            "timeframe": self.timeframe.value,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "objective": self.objective,
            "sampler": self.sampler,
            "trials": self.trials,
            "train_days": self.train_days,
            "test_days": self.test_days,
            "step_days": self.step_days,
            "anchored": self.anchored,
            "workers": self.workers,
            "initial_cash": self.initial_cash,
            "commission_bps": self.commission_bps,
            "spread_bps": self.spread_bps,
            "slippage_bps": self.slippage_bps,
        }


@dataclass(frozen=True, slots=True)
class TrialPayload:
    data_dir: str
    strategy_key: str
    timeframe: str
    instrument_ids: tuple[int, ...]
    start_iso: str
    end_iso: str
    params: dict[str, ParamValue]
    initial_cash: float
    commission_bps: float
    spread_bps: float
    slippage_bps: float


def run_trial(payload: TrialPayload) -> dict[str, Any]:
    """One backtest in a worker process. Returns metrics or an error string."""
    try:
        store = ParquetStore(Path(payload.data_dir))
        timeframe = Timeframe(payload.timeframe)
        start = datetime.fromisoformat(payload.start_iso)
        end = datetime.fromisoformat(payload.end_iso)
        bars: dict[int, list[BarEvent]] = {}
        for instrument_id in payload.instrument_ids:
            loaded = load_bars(store, instrument_id, timeframe, start, end)
            if loaded:
                bars[instrument_id] = loaded
        if not bars:
            return {"error": "no closed bars in the window", "params": payload.params}
        strategy = create_strategy(payload.strategy_key, dict(payload.params))
        outcome = BacktestEngine(
            strategy,
            BacktestConfig(
                initial_cash=payload.initial_cash,
                position_size_pct=100.0,
                costs=CostModel(
                    commission_bps=payload.commission_bps,
                    spread_bps=payload.spread_bps,
                    slippage_bps=payload.slippage_bps,
                ),
            ),
        ).run(bars)
        return {
            "params": payload.params,
            "metrics": outcome.metrics,
            "duration_ms": outcome.duration_ms,
        }
    except (BacktestError, OptimizationError, SearchSpaceError, ValueError) as exc:
        return {"error": str(exc), "params": payload.params}
    except Exception as exc:
        logger.exception("trial failed", extra={"strategy": payload.strategy_key})
        return {"error": f"{type(exc).__name__}: {exc}", "params": payload.params}


class OptimizationService:
    def __init__(
        self,
        *,
        store: ParquetStore,
        data_dir: Path,
        engine: Engine,
        jobs: OptimizationRepository,
        strategies: StrategyRepository,
        instruments: InstrumentRepository,
        report_dir: Path,
        enqueue: Callable[[int], None] | None = None,
    ) -> None:
        self._store = store
        self._data_dir = data_dir
        self._engine = engine
        self._jobs = jobs
        self._strategies = strategies
        self._instruments = instruments
        self._report_dir = report_dir
        self._enqueue = enqueue

    # -- lifecycle ----------------------------------------------------------

    def create(self, params: OptimizationParams) -> int:
        params.validate()
        return self._jobs.create(
            strategy_key=params.strategy_key,
            timeframe=params.timeframe.value,
            instrument_ids=list(params.instrument_ids),
            period_start=params.start.isoformat(),
            period_end=params.end.isoformat(),
            objective=params.objective,
            sampler=params.sampler,
            trials=params.trials,
            train_days=params.train_days,
            test_days=params.test_days,
            step_days=params.step_days,
            anchored=params.anchored,
            workers=params.workers,
            initial_cash=params.initial_cash,
            commission_bps=params.commission_bps,
            spread_bps=params.spread_bps,
            slippage_bps=params.slippage_bps,
        )

    def start(self, job_id: int) -> None:
        """Hand the job to huey (worker) or a daemon thread fallback."""
        if self._enqueue is not None:
            self._enqueue(job_id)
            return
        import threading

        thread = threading.Thread(
            target=self._guarded_run,
            args=(job_id,),
            name=f"optimization-{job_id}",
            daemon=True,
        )
        thread.start()

    def _guarded_run(self, job_id: int) -> None:
        try:
            self.run(job_id)
        except Exception:  # pragma: no cover - run() already records failures
            logger.exception("optimization thread crashed", extra={"job_id": job_id})

    def run(self, job_id: int) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            raise OptimizationNotFoundError(job_id)
        if job.status not in {"queued", "running"}:
            return
        self._jobs.mark_running(job_id)
        executor: ProcessPoolExecutor | None = None
        try:
            executor = ProcessPoolExecutor(max_workers=job.workers) if job.workers > 1 else None
            report = self._execute(job, executor)
            path = self._write_report(job.id, report)
            self._jobs.finish(
                job.id,
                status="done",
                metrics={
                    "aggregate_oos": report["aggregate_oos"],
                    "multiple_testing": report["multiple_testing"],
                    "windows": report["windows_count"],
                },
                best_params=report["last_best_params"],
                report_path=str(path),
            )
        except OptimizationCancelledError:
            self._jobs.finish(job.id, status="cancelled")
        except OptimizationRequestError as exc:
            self._jobs.finish(job.id, status="failed", error=str(exc))
        except Exception as exc:
            logger.exception("optimization failed", extra={"job_id": job.id})
            self._jobs.finish(job.id, status="failed", error=f"{type(exc).__name__}: {exc}")
        finally:
            if executor is not None:
                executor.shutdown(wait=False, cancel_futures=True)

    def cancel(self, job_id: int) -> bool:
        if self._jobs.get(job_id) is None:
            raise OptimizationNotFoundError(job_id)
        return self._jobs.request_cancel(job_id)

    # -- reads --------------------------------------------------------------

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        return [_job_dict(job) for job in self._jobs.list_jobs(limit)]

    def status(self, job_id: int) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            raise OptimizationNotFoundError(job_id)
        return _job_dict(job)

    def report(self, job_id: int) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None or job.report_path is None:
            raise OptimizationNotFoundError(job_id)
        path = Path(job.report_path)
        if not path.is_file():
            raise OptimizationNotFoundError(job_id)
        return dict(json.loads(path.read_text(encoding="utf-8")))

    def trials_csv(self, job_id: int) -> str:
        if self._jobs.get(job_id) is None:
            raise OptimizationNotFoundError(job_id)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "job_id",
                "window",
                "trial",
                "phase",
                "params",
                "sharpe",
                "total_return_pct",
                "max_drawdown_pct",
                "trades",
                "win_rate_pct",
                "profit_factor",
            ]
        )
        for trial in self._jobs.list_trials(job_id):
            metrics = trial.metrics
            writer.writerow(
                [
                    job_id,
                    trial.window_index,
                    trial.trial_index,
                    trial.phase,
                    json.dumps(trial.params, ensure_ascii=False, separators=(",", ":")),
                    metrics.get("sharpe"),
                    metrics.get("total_return_pct"),
                    metrics.get("max_drawdown_pct"),
                    metrics.get("trades"),
                    metrics.get("win_rate_pct"),
                    metrics.get("profit_factor"),
                ]
            )
        return buffer.getvalue()

    # -- execution ----------------------------------------------------------

    def _execute(
        self, job: OptimizationJobRecord, executor: ProcessPoolExecutor | None
    ) -> dict[str, Any]:
        strategy_record = self._strategies.get_by_key(job.strategy_key)
        if strategy_record is None:
            raise OptimizationRequestError(f"unknown strategy {job.strategy_key!r}")

        start = datetime.combine(date.fromisoformat(job.period_start), time.min, tzinfo=UTC)
        end = datetime.combine(date.fromisoformat(job.period_end), time.max, tzinfo=UTC)
        windows = generate_windows(
            start=start,
            end=end,
            train_days=job.train_days,
            test_days=job.test_days,
            step_days=job.step_days,
            anchored=job.anchored,
        )
        bars_by_instrument = {
            instrument_id: load_bars(
                self._store, instrument_id, Timeframe(job.timeframe), start, end
            )
            for instrument_id in job.instrument_ids
        }
        if not any(bars_by_instrument.values()):
            raise OptimizationRequestError("no closed bars for the requested period")

        strategy = create_strategy(job.strategy_key, dict(strategy_record.params))
        specs = search_space(job.strategy_key)
        candidates = self._candidates(job, specs)
        per_window = job.trials if job.sampler == "optuna" else len(candidates)
        total = len(windows) * (per_window + 1)
        self._jobs.update_progress(job.id, done=0, total=total)

        done = 0
        window_reports: list[dict[str, Any]] = []
        oos_metrics: list[dict[str, float | int]] = []
        last_best: dict[str, Any] | None = None

        for window in windows:
            if self._jobs.is_cancel_requested(job.id):
                raise OptimizationCancelledError
            is_bars, oos_bars = _slice_window(bars_by_instrument, window)
            if not _has_enough(is_bars, strategy.required_bars) or not _has_enough(
                oos_bars, strategy.required_bars
            ):
                window_reports.append(
                    {
                        **window.as_dict(),
                        "skipped": True,
                        "reason": "not enough bars in IS/OOS",
                    }
                )
                continue

            if job.sampler == "optuna":
                results = self._run_optuna(
                    job,
                    window,
                    is_bars,
                    specs,
                    executor,
                    base_done=done,
                    total=total,
                )
            else:
                results = self._evaluate_window(
                    job,
                    window,
                    candidates,
                    is_bars,
                    executor,
                    base_done=done,
                    total=total,
                )

            for offset, result in enumerate(results, start=1):
                self._jobs.add_trial(
                    job_id=job.id,
                    window_index=window.index,
                    trial_index=offset,
                    phase="is",
                    params=result.get("params", {}),
                    metrics=result.get("metrics", {}),
                )
            done += len(results)
            self._tick(job.id, done, total)

            valid = [item for item in results if "error" not in item and item.get("metrics")]
            if not valid:
                window_reports.append(
                    {**window.as_dict(), "skipped": True, "reason": "no valid trials"}
                )
                continue

            is_capacity = max(len(bars) for bars in is_bars.values())
            oos_capacity = max(len(bars) for bars in oos_bars.values())
            fitted = [
                item
                for item in valid
                if _fits(item.get("params", {}), job.strategy_key, is_capacity)
                and _fits(item.get("params", {}), job.strategy_key, oos_capacity)
            ]
            if not fitted:
                window_reports.append(
                    {
                        **window.as_dict(),
                        "skipped": True,
                        "reason": "no candidate fits the IS/OOS history length",
                    }
                )
                continue

            best = max(
                fitted,
                key=lambda item: objective_value(item["metrics"], job.objective),
            )
            best_params = dict(best["params"])
            oos_result = self._evaluate(
                [
                    _payload(
                        job,
                        window,
                        best_params,
                        data_dir=self._data_dir,
                        is_bars=False,
                    )
                ],
                executor,
            )[0]
            oos = oos_result.get("metrics", {})
            if oos:
                oos_metrics.append(oos)
                self._jobs.add_trial(
                    job_id=job.id,
                    window_index=window.index,
                    trial_index=0,
                    phase="oos",
                    params=best_params,
                    metrics=oos,
                )
                done += 1
                self._tick(job.id, done, total)

            last_best = {
                "window": window.index,
                "params": best_params,
                "is_metrics": best["metrics"],
                "oos_metrics": oos,
                "objective": job.objective,
                "objective_value": objective_value(best["metrics"], job.objective),
                "trials": len(results),
            }
            window_reports.append(
                {
                    **window.as_dict(),
                    "skipped": False,
                    "best_params": best_params,
                    "is_metrics": best["metrics"],
                    "oos_metrics": oos,
                    "is_objective": objective_value(best["metrics"], job.objective),
                    "oos_objective": objective_value(oos, job.objective),
                    "trials": len(results),
                }
            )

        self._jobs.update_progress(job.id, done=total, total=total)
        aggregate = aggregate_oos(oos_metrics)
        mean_is = _mean_metric(
            [window["is_metrics"]["sharpe"] for window in window_reports if "is_metrics" in window]
        )
        mean_oos = _mean_metric(
            [
                window["oos_metrics"]["sharpe"]
                for window in window_reports
                if "oos_metrics" in window
            ]
        )
        accounting = multiple_testing_accounting(
            trials=max(per_window, 1), best_is_value=mean_is, best_oos_value=mean_oos
        )
        return {
            "job_id": job.id,
            "strategy_key": job.strategy_key,
            "timeframe": job.timeframe,
            "instrument_ids": list(job.instrument_ids),
            "period": {"start": job.period_start, "end": job.period_end},
            "config": _config_dict(job),
            "windows": window_reports,
            "windows_count": len(window_reports),
            "skipped_windows": sum(1 for window in window_reports if window.get("skipped")),
            "aggregate_oos": aggregate,
            "multiple_testing": accounting,
            "trials_total": self._jobs.count_trials(job.id),
            "last_best_params": last_best["params"] if last_best else None,
            "last_best": last_best,
        }

    def _run_optuna(
        self,
        job: OptimizationJobRecord,
        window: WalkForwardWindow,
        is_bars: dict[int, list[BarEvent]],
        specs: tuple[ParamSpec, ...],
        executor: ProcessPoolExecutor | None,
        *,
        base_done: int,
        total: int,
    ) -> list[dict[str, Any]]:
        import optuna

        study = optuna.create_study(
            direction="maximize",
            sampler=optuna.samplers.TPESampler(seed=DEFAULT_SEED),
        )
        results: list[dict[str, Any]] = []
        batch_size = max(1, min(job.workers, job.trials))
        evaluated = 0
        while evaluated < job.trials:
            if self._jobs.is_cancel_requested(job.id):
                raise OptimizationCancelledError
            size = min(batch_size, job.trials - evaluated)
            trials = [study.ask() for _ in range(size)]
            prepared: list[tuple[Any, dict[str, ParamValue] | None]] = []
            for trial in trials:
                params = _suggest_params(trial, specs)
                prepared.append(
                    (trial, params if validate_params(job.strategy_key, params) else None)
                )
            payloads = [
                _payload(job, window, candidate, data_dir=self._data_dir, is_bars=True)
                for _, candidate in prepared
                if candidate is not None
            ]
            batch = iter(self._evaluate(payloads, executor))
            for trial, chosen in prepared:
                if chosen is None:
                    study.tell(trial, state=optuna.trial.TrialState.FAIL)
                    results.append({"error": "invalid parameter combination", "params": {}})
                    continue
                result = next(batch)
                if "error" in result or not result.get("metrics"):
                    study.tell(trial, state=optuna.trial.TrialState.FAIL)
                else:
                    study.tell(trial, objective_value(result["metrics"], job.objective))
                results.append(result)
            evaluated += size
            self._tick(job.id, base_done + evaluated, total)
        return results

    def _evaluate_window(
        self,
        job: OptimizationJobRecord,
        window: WalkForwardWindow,
        candidates: list[dict[str, ParamValue]],
        is_bars: dict[int, list[BarEvent]],
        executor: ProcessPoolExecutor | None,
        *,
        base_done: int,
        total: int,
    ) -> list[dict[str, Any]]:
        payloads = [
            _payload(job, window, params, data_dir=self._data_dir, is_bars=True)
            for params in candidates
        ]
        results: list[dict[str, Any]] = []
        chunk = max(job.workers, 1)
        for start in range(0, len(payloads), chunk):
            if self._jobs.is_cancel_requested(job.id):
                raise OptimizationCancelledError
            results.extend(self._evaluate(payloads[start : start + chunk], executor))
            self._tick(job.id, base_done + len(results), total)
        return results

    def _candidates(
        self, job: OptimizationJobRecord, specs: tuple[ParamSpec, ...]
    ) -> list[dict[str, ParamValue]]:
        if job.sampler == "grid":
            raw = grid(job.strategy_key)
        elif job.sampler == "random":
            raw = sample_random(job.strategy_key, job.trials, seed=DEFAULT_SEED)
        else:
            return []
        return [params for params in raw if validate_params(job.strategy_key, params)]

    def _evaluate(
        self, payloads: list[TrialPayload], executor: ProcessPoolExecutor | None
    ) -> list[dict[str, Any]]:
        if not payloads:
            return []
        if executor is None:
            return [run_trial(payload) for payload in payloads]
        futures = [executor.submit(run_trial, payload) for payload in payloads]
        return [future.result() for future in futures]

    def _tick(self, job_id: int, done: int, total: int) -> None:
        self._jobs.update_progress(job_id, done=done, total=total)

    def _write_report(self, job_id: int, report: dict[str, Any]) -> Path:
        self._report_dir.mkdir(parents=True, exist_ok=True)
        path = self._report_dir / f"optimization-{job_id}.json"
        temporary = path.with_name(f".tmp-{uuid4().hex}-{path.name}")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, path)
        return path


# -- helpers ----------------------------------------------------------------


def _payload(
    job: OptimizationJobRecord,
    window: WalkForwardWindow,
    params: dict[str, ParamValue],
    *,
    data_dir: Path,
    is_bars: bool,
) -> TrialPayload:
    interval = (window.is_start, window.is_end) if is_bars else (window.oos_start, window.oos_end)
    return TrialPayload(
        data_dir=str(data_dir),
        strategy_key=job.strategy_key,
        timeframe=job.timeframe,
        instrument_ids=job.instrument_ids,
        start_iso=interval[0].isoformat(),
        end_iso=interval[1].isoformat(),
        params=params,
        initial_cash=job.initial_cash,
        commission_bps=job.commission_bps,
        spread_bps=job.spread_bps,
        slippage_bps=job.slippage_bps,
    )


def _suggest_params(trial: Any, specs: tuple[ParamSpec, ...]) -> dict[str, ParamValue]:
    params: dict[str, ParamValue] = {}
    for spec in specs:
        if spec.kind == "int":
            params[spec.name] = trial.suggest_int(
                spec.name, int(spec.low or 0), int(spec.high or 0), step=int(spec.step or 1)
            )
        elif spec.kind == "float":
            params[spec.name] = trial.suggest_float(
                spec.name,
                float(spec.low or 0.0),
                float(spec.high or 0.0),
                step=float(spec.step or 0.1),
            )
        else:
            params[spec.name] = trial.suggest_categorical(spec.name, list(spec.choices))
    return params


def _slice_window(
    bars_by_instrument: dict[int, list[BarEvent]], window: WalkForwardWindow
) -> tuple[dict[int, list[BarEvent]], dict[int, list[BarEvent]]]:
    is_bars: dict[int, list[BarEvent]] = {}
    oos_bars: dict[int, list[BarEvent]] = {}
    for instrument_id, bars in bars_by_instrument.items():
        is_bars[instrument_id] = [bar for bar in bars if window.is_start <= bar.ts < window.is_end]
        oos_bars[instrument_id] = [
            bar for bar in bars if window.oos_start <= bar.ts < window.oos_end
        ]
    return is_bars, oos_bars


def _has_enough(bars_by_instrument: dict[int, list[BarEvent]], minimum: int) -> bool:
    return any(len(bars) >= minimum for bars in bars_by_instrument.values())


def _fits(params: dict[str, Any], strategy_key: str, bars_available: int) -> bool:
    try:
        required = create_strategy(strategy_key, dict(params)).required_bars
    except (KeyError, ValueError):
        return False
    return required <= bars_available


def _mean_metric(values: list[Any]) -> float:
    numeric = [float(value) for value in values if isinstance(value, (int, float))]
    return sum(numeric) / len(numeric) if numeric else 0.0


def _config_dict(job: OptimizationJobRecord) -> dict[str, Any]:
    return {
        "objective": job.objective,
        "sampler": job.sampler,
        "trials": job.trials,
        "train_days": job.train_days,
        "test_days": job.test_days,
        "step_days": job.step_days,
        "anchored": job.anchored,
        "workers": job.workers,
        "initial_cash": job.initial_cash,
        "commission_bps": job.commission_bps,
        "spread_bps": job.spread_bps,
        "slippage_bps": job.slippage_bps,
    }


def _job_dict(job: OptimizationJobRecord) -> dict[str, Any]:
    progress = (
        round(job.progress_done / job.progress_total * 100.0, 2) if job.progress_total > 0 else 0.0
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "strategy_key": job.strategy_key,
        "timeframe": job.timeframe,
        "instrument_ids": list(job.instrument_ids),
        "period": {"start": job.period_start, "end": job.period_end},
        "objective": job.objective,
        "sampler": job.sampler,
        "trials": job.trials,
        "train_days": job.train_days,
        "test_days": job.test_days,
        "step_days": job.step_days,
        "anchored": job.anchored,
        "workers": job.workers,
        "status_detail": {
            "progress_done": job.progress_done,
            "progress_total": job.progress_total,
            "progress_pct": progress,
            "cancel_requested": job.cancel_requested,
            "elapsed_seconds": _elapsed_seconds(job.started_at, job.finished_at),
        },
        "best_params": job.best_params,
        "metrics": job.metrics,
        "error": job.error,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }


def _elapsed_seconds(started_at: str | None, finished_at: str | None) -> float:
    if not started_at:
        return 0.0
    try:
        started = datetime.fromisoformat(started_at)
        finished = datetime.fromisoformat(finished_at) if finished_at else datetime.now(UTC)
    except ValueError:
        return 0.0
    return round(max(0.0, (finished - started).total_seconds()), 1)
