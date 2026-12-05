"""Backtest metrics (SPEC FR-5, FR-10).

Sharpe/Sortino/Calmar are computed on **daily-resampled** equity, so a result
does not depend on the bar timeframe. All values are rounded to six decimals:
the report is deterministic and comparable side-by-side.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime

from engine.portfolio import Trade

TRADING_DAYS = 252
PNL_BUCKETS: tuple[tuple[float, float, str], ...] = (
    (-math.inf, -5.0, "lt_-5"),
    (-5.0, -2.0, "-5_-2"),
    (-2.0, 0.0, "-2_0"),
    (0.0, 2.0, "0_2"),
    (2.0, 5.0, "2_5"),
    (5.0, math.inf, "gt_5"),
)


@dataclass(frozen=True, slots=True)
class EquityPoint:
    ts: datetime
    equity: float
    cash: float
    open_positions: int

    def as_dict(self) -> dict[str, object]:
        return {
            "ts": self.ts.isoformat(),
            "equity": round(self.equity, 6),
            "cash": round(self.cash, 6),
            "open_positions": self.open_positions,
        }


def daily_equity(points: list[EquityPoint]) -> list[tuple[date, float]]:
    """Last equity value of every UTC day — timeframe-independent metrics."""
    per_day: dict[date, float] = {}
    for point in points:
        per_day[point.ts.date()] = point.equity
    return sorted(per_day.items())


def _returns(values: list[float]) -> list[float]:
    return [
        values[index] / values[index - 1] - 1.0
        for index in range(1, len(values))
        if values[index - 1] > 0
    ]


def _std(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance)


def compute_metrics(
    points: list[EquityPoint],
    trades: list[Trade],
    *,
    initial_cash: float,
) -> dict[str, float | int]:
    summary: dict[str, float | int] = {
        "initial_cash": round(initial_cash, 6),
        "final_equity": round(points[-1].equity, 6) if points else round(initial_cash, 6),
        "total_return_pct": 0.0,
        "cagr_pct": 0.0,
        "sharpe": 0.0,
        "sortino": 0.0,
        "calmar": 0.0,
        "max_drawdown_pct": 0.0,
        "max_drawdown_days": 0,
        "recovery_days": 0,
        "trades": len(trades),
        "wins": 0,
        "losses": 0,
        "win_rate_pct": 0.0,
        "profit_factor": 0.0,
        "expectancy": 0.0,
        "avg_trade_pct": 0.0,
        "best_trade_pct": 0.0,
        "worst_trade_pct": 0.0,
        "fees_paid": round(sum(trade.fees for trade in trades), 6),
        "turnover_pct": 0.0,
        "exposure_pct": 0.0,
    }
    if not points:
        return summary

    daily = daily_equity(points)
    dates = [day for day, _ in daily]
    values = [value for _, value in daily]
    summary["total_return_pct"] = round((values[-1] / initial_cash - 1.0) * 100.0, 6)

    span_days = max((dates[-1] - dates[0]).days, 1)
    if values[-1] > 0:
        summary["cagr_pct"] = round(
            ((values[-1] / initial_cash) ** (365.0 / span_days) - 1.0) * 100.0, 6
        )

    returns = _returns(values)
    if len(returns) >= 2:
        deviation = _std(returns)
        if deviation > 0:
            summary["sharpe"] = round(
                sum(returns) / len(returns) / deviation * math.sqrt(TRADING_DAYS), 6
            )
        downside = [min(value, 0.0) for value in returns]
        downside_deviation = math.sqrt(sum(value * value for value in downside) / len(downside))
        if downside_deviation > 0:
            summary["sortino"] = round(
                sum(returns) / len(returns) / downside_deviation * math.sqrt(TRADING_DAYS), 6
            )

    peak = values[0]
    peak_index = 0
    max_drawdown = 0.0
    drawdown_start = 0
    drawdown_end = 0
    for index, value in enumerate(values):
        if value > peak:
            peak = value
            peak_index = index
        drawdown = (peak - value) / peak if peak > 0 else 0.0
        if drawdown > max_drawdown:
            max_drawdown = drawdown
            drawdown_start = peak_index
            drawdown_end = index
    summary["max_drawdown_pct"] = round(max_drawdown * 100.0, 6)
    summary["max_drawdown_days"] = (dates[drawdown_end] - dates[drawdown_start]).days
    peak_value = values[drawdown_start]
    recovery_index = next(
        (index for index in range(drawdown_end, len(values)) if values[index] >= peak_value),
        None,
    )
    if recovery_index is not None:
        summary["recovery_days"] = (dates[recovery_index] - dates[drawdown_end]).days

    if summary["max_drawdown_pct"]:
        summary["calmar"] = round(
            float(summary["cagr_pct"]) / abs(float(summary["max_drawdown_pct"])), 6
        )

    pnls = [trade.pnl for trade in trades]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    summary["wins"] = len(wins)
    summary["losses"] = len(losses)
    if trades:
        summary["win_rate_pct"] = round(len(wins) / len(trades) * 100.0, 6)
        summary["expectancy"] = round(sum(pnls) / len(pnls), 6)
        summary["avg_trade_pct"] = round(sum(trade.pnl_pct for trade in trades) / len(trades), 6)
        summary["best_trade_pct"] = round(max(trade.pnl_pct for trade in trades), 6)
        summary["worst_trade_pct"] = round(min(trade.pnl_pct for trade in trades), 6)
    gross_loss = abs(sum(losses))
    if gross_loss > 0:
        summary["profit_factor"] = round(sum(wins) / gross_loss, 6)
    elif wins:
        summary["profit_factor"] = 999.0

    average_equity = sum(values) / len(values)
    if average_equity > 0:
        traded_notional = sum(
            trade.qty * (trade.entry_price + trade.exit_price) for trade in trades
        )
        summary["turnover_pct"] = round(traded_notional / average_equity * 100.0, 6)

    in_market = sum(1 for point in points if point.open_positions > 0)
    summary["exposure_pct"] = round(in_market / len(points) * 100.0, 6)
    return summary


def pnl_histogram(trades: list[Trade]) -> dict[str, int]:
    buckets = {label: 0 for *_, label in PNL_BUCKETS}
    for trade in trades:
        for low, high, label in PNL_BUCKETS:
            if low <= trade.pnl_pct < high:
                buckets[label] += 1
                break
    return buckets
