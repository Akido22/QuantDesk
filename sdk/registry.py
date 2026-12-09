"""Strategy registry: the five M2 strategies by key (SPEC §13)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sdk.library import (
    BollingerBreakoutStrategy,
    DonchianBreakoutStrategy,
    EmaCrossStrategy,
    MacdTrendStrategy,
    MlStrategy,
    RsiReversionStrategy,
)
from sdk.strategy import BaseStrategy, StrategyMeta

STRATEGY_CLASSES: dict[str, type[BaseStrategy]] = {
    EmaCrossStrategy.key: EmaCrossStrategy,
    RsiReversionStrategy.key: RsiReversionStrategy,
    BollingerBreakoutStrategy.key: BollingerBreakoutStrategy,
    DonchianBreakoutStrategy.key: DonchianBreakoutStrategy,
    MacdTrendStrategy.key: MacdTrendStrategy,
    MlStrategy.key: MlStrategy,
}


def strategy_keys() -> list[str]:
    return list(STRATEGY_CLASSES)


def create_strategy(key: str, params: Mapping[str, Any] | None = None) -> BaseStrategy:
    strategy_class = STRATEGY_CLASSES.get(key)
    if strategy_class is None:
        msg = f"unknown strategy {key!r}"
        raise KeyError(msg)
    numeric: dict[str, float | int] = {}
    for name, value in (params or {}).items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numeric[name] = value
    return strategy_class(numeric)


def strategy_catalog() -> list[StrategyMeta]:
    return [strategy_class().meta for strategy_class in STRATEGY_CLASSES.values()]
