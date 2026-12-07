"""QuantDesk Python SDK: strategy contract, indicators and reference strategies.

Public surface used by the backend (screener, backtest, optimization) and, later,
by user strategies. The SDK must not import the backend — enforced by a test.
"""

from __future__ import annotations

from sdk.indicators import (
    DEFAULTS,
    IndicatorError,
    IndicatorSpec,
    compute_indicators,
    parse_indicator,
)
from sdk.library import (
    STRATEGY_TYPES,
    BollingerBreakoutStrategy,
    DonchianBreakoutStrategy,
    EmaCrossStrategy,
    MacdTrendStrategy,
    RsiReversionStrategy,
)
from sdk.registry import STRATEGY_CLASSES, create_strategy, strategy_catalog, strategy_keys
from sdk.signals import SignalSide, StrategySignal
from sdk.strategy import BaseStrategy, StrategyMeta
from sdk.timeframe import Timeframe

__version__ = "0.2.0"

__all__ = [
    "DEFAULTS",
    "STRATEGY_CLASSES",
    "STRATEGY_TYPES",
    "BaseStrategy",
    "BollingerBreakoutStrategy",
    "DonchianBreakoutStrategy",
    "EmaCrossStrategy",
    "IndicatorError",
    "IndicatorSpec",
    "MacdTrendStrategy",
    "RsiReversionStrategy",
    "SignalSide",
    "StrategyMeta",
    "StrategySignal",
    "Timeframe",
    "compute_indicators",
    "create_strategy",
    "parse_indicator",
    "strategy_catalog",
    "strategy_keys",
]
