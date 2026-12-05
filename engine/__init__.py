"""Trading loop shared by backtest, paper and live (SPEC §8)."""

from engine.backtest import (
    BacktestConfig,
    BacktestEngine,
    BacktestError,
    BacktestOutcome,
    StrategyLike,
)
from engine.costs import CostModel
from engine.events import BarEvent, EventQueue, FillEvent, OrderEvent
from engine.metrics import EquityPoint, compute_metrics, pnl_histogram
from engine.portfolio import Portfolio, Position, Trade

__all__ = [
    "BacktestConfig",
    "BacktestEngine",
    "BacktestError",
    "BacktestOutcome",
    "BarEvent",
    "CostModel",
    "EquityPoint",
    "EventQueue",
    "FillEvent",
    "OrderEvent",
    "Portfolio",
    "Position",
    "StrategyLike",
    "Trade",
    "compute_metrics",
    "pnl_histogram",
]
