"""Walk-forward windows, objectives and multiple-testing accounting (SPEC FR-6).

Kept engine-pure: no DB, no HTTP. The optimization service supplies bars and
persistence; this module decides *how* the period is split and how results are
deflated for the number of trials.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

OBJECTIVES = ("sharpe", "total_return_pct", "profit_factor", "calmar", "expectancy")


class OptimizationError(ValueError):
    """Invalid walk-forward configuration."""


@dataclass(frozen=True, slots=True)
class WalkForwardWindow:
    index: int
    is_start: datetime
    is_end: datetime
    oos_start: datetime
    oos_end: datetime

    def as_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "is": {"start": self.is_start.isoformat(), "end": self.is_end.isoformat()},
            "oos": {"start": self.oos_start.isoformat(), "end": self.oos_end.isoformat()},
        }


def generate_windows(
    *,
    start: datetime,
    end: datetime,
    train_days: int,
    test_days: int,
    step_days: int | None = None,
    anchored: bool = False,
) -> list[WalkForwardWindow]:
    """Rolling (or anchored) IS/OOS windows that fit entirely inside the period."""
    if train_days <= 0 or test_days <= 0:
        msg = "train_days and test_days must be positive"
        raise OptimizationError(msg)
    if step_days is not None and step_days <= 0:
        msg = "step_days must be positive"
        raise OptimizationError(msg)
    if end <= start:
        msg = "period end must be after start"
        raise OptimizationError(msg)
    step = timedelta(days=step_days if step_days is not None else test_days)
    train = timedelta(days=train_days)
    test = timedelta(days=test_days)

    windows: list[WalkForwardWindow] = []
    anchor = start
    cursor = start
    index = 0
    while True:
        is_start = anchor if anchored else cursor
        is_end = cursor + train
        oos_start = is_end
        oos_end = is_end + test
        if oos_end > end:
            break
        windows.append(
            WalkForwardWindow(
                index=index,
                is_start=is_start,
                is_end=is_end,
                oos_start=oos_start,
                oos_end=oos_end,
            )
        )
        index += 1
        cursor += step
    if not windows:
        msg = (
            "period is too short for one walk-forward window: "
            f"need at least {train_days + test_days} days"
        )
        raise OptimizationError(msg)
    return windows


def objective_value(metrics: dict[str, float | int], objective: str) -> float:
    if objective not in OBJECTIVES:
        msg = f"unknown objective {objective!r}"
        raise OptimizationError(msg)
    value = metrics.get(objective)
    if value is None:
        return float("-inf")
    return float(value)


def multiple_testing_accounting(
    *, trials: int, best_is_value: float, best_oos_value: float
) -> dict[str, float | int | str]:
    """Cheap, honest deflation for the number of trials (not a full DSR).

    Under the null the maximum of `trials` independent Sharpe estimates grows like
    `sqrt(2 ln trials)`; we report that expectation next to the achieved value so
    a "great" IS number can be read against the search effort. A Bonferroni alpha
    is reported for completeness.
    """
    safe_trials = max(trials, 2)
    expected_max = math.sqrt(2.0 * math.log(safe_trials))
    return {
        "trials": trials,
        "expected_max_sharpe_under_null": round(expected_max, 4),
        "bonferroni_alpha": round(0.05 / max(trials, 1), 6),
        "is_minus_oos": round(best_is_value - best_oos_value, 4),
        "is_oos_ratio": (
            round(best_oos_value / best_is_value, 4) if abs(best_is_value) > 1e-9 else 0.0
        ),
        "note": (
            "Оценка консервативна: sqrt(2 ln N) — ожидаемый максимум Sharpe под нулевой "
            "гипотезой при N испытаниях; это не полноценный Deflated Sharpe Ratio."
        ),
    }


def aggregate_oos(windows: list[dict[str, float | int]]) -> dict[str, float | int]:
    """Mean/median OOS metrics across windows plus the share of profitable ones."""
    if not windows:
        return {}
    numeric_keys = (
        "total_return_pct",
        "sharpe",
        "max_drawdown_pct",
        "profit_factor",
        "trades",
        "win_rate_pct",
    )
    result: dict[str, float | int] = {"windows": len(windows)}
    for key in numeric_keys:
        values = [float(window[key]) for window in windows if key in window]
        if not values:
            continue
        result[f"{key}_mean"] = round(sum(values) / len(values), 6)
        ordered = sorted(values)
        middle = len(ordered) // 2
        median = (
            ordered[middle]
            if len(ordered) % 2 == 1
            else (ordered[middle - 1] + ordered[middle]) / 2.0
        )
        result[f"{key}_median"] = round(median, 6)
    returns = [float(window["total_return_pct"]) for window in windows]
    result["profitable_windows"] = sum(1 for value in returns if value > 0)
    result["positive_oos_share_pct"] = round(
        sum(1 for value in returns if value > 0) / len(returns) * 100.0, 6
    )
    return result
