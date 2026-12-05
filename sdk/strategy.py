"""Strategy contract shared by the screener, backtest and optimization (SPEC FR-4).

A strategy is a pure function of a bar frame. To make year-long M1 backtests
tractable, a strategy produces a **prepared series** (one signal row per bar,
computed vectorized in polars) and the consumers pick what they need:

* the screener calls `evaluate(window)` and gets the signal at the last bar;
* the backtest calls `signals(frame)` once per instrument and executes fills in a
  cheap event loop (ADR-006).

Both paths use the same `prepare()`, so the screener and the backtest can never
disagree about whether a signal exists.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import polars as pl

from sdk.indicators import compute_indicators, parse_indicator
from sdk.signals import SignalSide, StrategySignal
from sdk.timeframe import Timeframe

Params = Mapping[str, float | int]


@dataclass(frozen=True, slots=True)
class StrategyMeta:
    key: str
    name: str
    description: str
    timeframe: Timeframe
    params: dict[str, float | int]
    required_bars: int


class BaseStrategy:
    """A strategy is a pure function of a bar frame; it never touches storage."""

    key: str = ""
    name: str = ""
    description: str = ""
    timeframe: Timeframe = Timeframe.H1
    defaults: dict[str, float | int] = {}

    def __init__(self, params: Params | None = None) -> None:
        merged: dict[str, float | int] = dict(self.defaults)
        for name, value in (params or {}).items():
            if name in merged:
                merged[name] = value
        self.params: dict[str, float | int] = merged

    @property
    def required_bars(self) -> int:
        return 60

    @property
    def meta(self) -> StrategyMeta:
        return StrategyMeta(
            key=self.key,
            name=self.name,
            description=self.description,
            timeframe=self.timeframe,
            params=dict(self.params),
            required_bars=self.required_bars,
        )

    def _int(self, name: str) -> int:
        return int(self.params[name])

    def _float(self, name: str) -> float:
        return float(self.params[name])

    # -- the two public shapes ---------------------------------------------

    def prepare(self, bars: pl.DataFrame) -> pl.DataFrame:
        """Vectorized signal table: `ts, close, _side, _stop, _take, _confidence`."""
        raise NotImplementedError

    def describe(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        """Human-readable reasons for one prepared signal row."""
        raise NotImplementedError

    def signals(self, bars: pl.DataFrame) -> dict[datetime, StrategySignal]:
        """Every signal in the frame, keyed by the bar close timestamp."""
        if bars.height < self.required_bars:
            return {}
        prepared = self.prepare(bars)
        if prepared.is_empty():
            return {}
        result: dict[datetime, StrategySignal] = {}
        for row in prepared.filter(pl.col("_side") != 0).iter_rows(named=True):
            moment = row.get("ts")
            signal = self._to_signal(row)
            if signal is not None and isinstance(moment, datetime):
                result[moment] = signal
        return result

    def evaluate(self, bars: pl.DataFrame) -> StrategySignal | None:
        """The signal at the last bar of the frame (screener contract)."""
        if bars.height < self.required_bars:
            return None
        prepared = self.prepare(bars)
        if prepared.is_empty():
            return None
        return self._to_signal(prepared.row(-1, named=True))

    def _to_signal(self, row: Mapping[str, Any]) -> StrategySignal | None:
        side_value = row.get("_side")
        if side_value is None or int(side_value) == 0:
            return None
        entry = row.get("close")
        stop = row.get("_stop")
        take = row.get("_take")
        confidence = row.get("_confidence")
        if entry is None or stop is None or take is None or confidence is None:
            return None
        entry_f, stop_f, take_f, confidence_f = (
            float(entry),
            float(stop),
            float(take),
            float(confidence),
        )
        if not all(math.isfinite(value) for value in (entry_f, stop_f, take_f, confidence_f)):
            return None
        side = SignalSide.BUY if int(side_value) > 0 else SignalSide.SELL
        try:
            return StrategySignal(
                side=side,
                entry=entry_f,
                stop=stop_f,
                take=take_f,
                confidence=confidence_f,
                reasons=tuple(self.describe(row)),
            )
        except ValueError:
            return None


# -- shared helpers used by the strategy library ----------------------------


def base_frame(bars: pl.DataFrame) -> pl.DataFrame:
    return bars.select(
        pl.col("ts"),
        pl.col("close").cast(pl.Float64),
        pl.col("high").cast(pl.Float64),
        pl.col("low").cast(pl.Float64),
    )


def indicator_column(bars: pl.DataFrame, spec: str, alias: str) -> pl.Series:
    name = parse_indicator(spec).name
    values = compute_indicators(bars, [spec])[name]
    if not isinstance(values, list):
        msg = f"{name} is not a single-value indicator"
        raise TypeError(msg)
    return pl.Series(alias, values, dtype=pl.Float64)


def indicator_parts(bars: pl.DataFrame, spec: str) -> dict[str, list[float | None]]:
    name = parse_indicator(spec).name
    value = compute_indicators(bars, [spec])[name]
    if not isinstance(value, dict):
        msg = f"{name} is not a multi-value indicator"
        raise TypeError(msg)
    return value


def side_expression(up: pl.Expr, down: pl.Expr) -> pl.Expr:
    return pl.when(up).then(1).when(down).then(-1).otherwise(0).cast(pl.Int8).alias("_side")


def atr_exits(data: pl.DataFrame, *, stop_atr: float, take_atr: float) -> pl.DataFrame:
    """Stop/take around the close, mirrored for the short side."""
    stop = (
        pl.when(pl.col("_side") == 1)
        .then(pl.col("close") - pl.col("atr") * stop_atr)
        .when(pl.col("_side") == -1)
        .then(pl.col("close") + pl.col("atr") * stop_atr)
        .otherwise(None)
    )
    take = (
        pl.when(pl.col("_side") == 1)
        .then(pl.col("close") + pl.col("atr") * take_atr)
        .when(pl.col("_side") == -1)
        .then(pl.col("close") - pl.col("atr") * take_atr)
        .otherwise(None)
    )
    return data.with_columns(stop.alias("_stop"), take.alias("_take"))


def confidence_expression(value: pl.Expr) -> pl.Expr:
    return value.clip(0.05, 0.95).round(3).alias("_confidence")
