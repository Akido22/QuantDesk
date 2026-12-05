from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from engine.optimization import (
    OptimizationError,
    aggregate_oos,
    generate_windows,
    multiple_testing_accounting,
    objective_value,
)

START = datetime(2026, 1, 1, tzinfo=UTC)


def test_rolling_windows_advance_by_step() -> None:
    windows = generate_windows(
        start=START,
        end=START + timedelta(days=30),
        train_days=10,
        test_days=5,
        step_days=5,
    )
    assert len(windows) == 4
    assert windows[0].is_start == START
    assert windows[0].is_end == START + timedelta(days=10)
    assert windows[0].oos_start == windows[0].is_end
    assert windows[0].oos_end == START + timedelta(days=15)
    assert windows[1].is_start == START + timedelta(days=5)
    assert windows[1].oos_end == START + timedelta(days=20)


def test_anchored_windows_keep_the_train_start() -> None:
    windows = generate_windows(
        start=START,
        end=START + timedelta(days=40),
        train_days=10,
        test_days=10,
        step_days=10,
        anchored=True,
    )
    assert all(window.is_start == START for window in windows)
    assert windows[-1].oos_end <= START + timedelta(days=40)


def test_window_that_does_not_fit_is_rejected() -> None:
    with pytest.raises(OptimizationError, match="too short"):
        generate_windows(
            start=START,
            end=START + timedelta(days=10),
            train_days=8,
            test_days=8,
        )


def test_invalid_window_parameters_are_rejected() -> None:
    with pytest.raises(OptimizationError):
        generate_windows(start=START, end=START + timedelta(days=10), train_days=0, test_days=5)
    with pytest.raises(OptimizationError):
        generate_windows(start=START, end=START, train_days=5, test_days=5)


def test_objective_value_reads_metrics() -> None:
    metrics = {"sharpe": 1.5, "total_return_pct": 10.0, "profit_factor": 2.0}
    assert objective_value(metrics, "sharpe") == 1.5
    assert objective_value(metrics, "total_return_pct") == 10.0
    assert objective_value({}, "sharpe") == float("-inf")
    with pytest.raises(OptimizationError):
        objective_value(metrics, "magic")


def test_multiple_testing_penalises_more_trials() -> None:
    few = multiple_testing_accounting(trials=5, best_is_value=2.0, best_oos_value=1.0)
    many = multiple_testing_accounting(trials=500, best_is_value=2.0, best_oos_value=1.0)
    assert float(many["expected_max_sharpe_under_null"]) > float(
        few["expected_max_sharpe_under_null"]
    )
    assert float(many["bonferroni_alpha"]) < float(few["bonferroni_alpha"])
    assert many["is_minus_oos"] == 1.0
    assert many["is_oos_ratio"] == 0.5


def test_aggregate_oos_summarises_windows() -> None:
    windows = [
        {"total_return_pct": 5.0, "sharpe": 1.0, "max_drawdown_pct": 2.0, "trades": 4},
        {"total_return_pct": -2.0, "sharpe": -0.5, "max_drawdown_pct": 4.0, "trades": 2},
    ]
    result = aggregate_oos(windows)
    assert result["windows"] == 2
    assert result["total_return_pct_mean"] == pytest.approx(1.5)
    assert result["total_return_pct_median"] == pytest.approx(1.5)
    assert result["profitable_windows"] == 1
    assert result["positive_oos_share_pct"] == pytest.approx(50.0)
    assert aggregate_oos([]) == {}
