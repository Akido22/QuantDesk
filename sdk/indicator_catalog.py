"""Indicator catalog: metadata that drives the strategy builder UI and API.

Every indicator declares its parameters and the named conditions the composite
evaluator understands. Adding an indicator is one catalog entry plus the
matching computation in `sdk.indicators`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ParamType = Literal["int", "float"]


@dataclass(frozen=True, slots=True)
class IndicatorParam:
    name: str
    type: ParamType
    default: int | float
    minimum: float = 1
    maximum: float = 500

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "type": self.type,
            "default": self.default,
            "min": self.minimum,
            "max": self.maximum,
        }


@dataclass(frozen=True, slots=True)
class IndicatorMeta:
    kind: str
    title: str
    params: tuple[IndicatorParam, ...]
    conditions: tuple[str, ...]
    warmup: int
    description: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "title": self.title,
            "params": [item.as_dict() for item in self.params],
            "conditions": list(self.conditions),
            "warmup": self.warmup,
            "description": self.description,
        }


def _p(
    name: str, default: int | float, *, kind: ParamType = "int", maximum: float = 500
) -> IndicatorParam:
    return IndicatorParam(name=name, type=kind, default=default, maximum=maximum)


_CATALOG: tuple[IndicatorMeta, ...] = (
    IndicatorMeta(
        kind="macd",
        title="MACD",
        params=(_p("fast", 12), _p("slow", 26), _p("signal", 9)),
        conditions=("bullish", "bearish", "cross_up", "cross_down"),
        warmup=35,
        description="MACD line vs signal line; histogram zero crosses.",
    ),
    IndicatorMeta(
        kind="alligator",
        title="Alligator",
        params=(_p("jaw", 13), _p("teeth", 8), _p("lips", 5)),
        conditions=("bullish", "bearish"),
        warmup=21,
        description="SMMA of median price, shifted 8/5/3 bars.",
    ),
    IndicatorMeta(
        kind="rsi",
        title="RSI",
        params=(_p("period", 14),),
        conditions=("above", "below", "bullish", "bearish"),
        warmup=15,
        description="RSI threshold or the 50-level trend split.",
    ),
    IndicatorMeta(
        kind="ema",
        title="EMA",
        params=(_p("period", 20),),
        conditions=("price_above", "price_below", "cross_up", "cross_down"),
        warmup=21,
        description="Price relative to an exponential moving average.",
    ),
    IndicatorMeta(
        kind="sma",
        title="SMA",
        params=(_p("period", 20),),
        conditions=("price_above", "price_below", "cross_up", "cross_down"),
        warmup=21,
        description="Price relative to a simple moving average.",
    ),
    IndicatorMeta(
        kind="bollinger",
        title="Bollinger Bands",
        params=(_p("period", 20), _p("deviations", 2.0, kind="float", maximum=10)),
        conditions=("above_upper", "below_lower", "above_middle", "below_middle"),
        warmup=21,
        description="Close relative to the bands and middle line.",
    ),
    IndicatorMeta(
        kind="adx",
        title="ADX",
        params=(_p("period", 14),),
        conditions=("above", "below"),
        warmup=28,
        description="Trend strength threshold.",
    ),
)


def indicator_catalog() -> list[IndicatorMeta]:
    return list(_CATALOG)


def indicator_meta(kind: str) -> IndicatorMeta | None:
    return next((item for item in _CATALOG if item.kind == kind), None)


__all__ = [
    "IndicatorMeta",
    "IndicatorParam",
    "indicator_catalog",
    "indicator_meta",
]
