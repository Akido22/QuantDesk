"""Five strategies for stage M2/M4 (SPEC §13).

Every strategy explains itself: `reasons` is a list of concrete numbers, so the
signals page can show *why* a signal exists instead of a black box.
Reasons are English on purpose — indicator names and formulas are English, and
the same strings go to logs and Telegram.

Each strategy implements `prepare()` as vectorized polars expressions, so the
same code serves the screener (`evaluate`) and a year-long backtest (`signals`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import polars as pl

from sdk.ml import (
    active_model_path,
    feature_frame,
    infer_timeframe,
    load_model,
    probability_column,
)
from sdk.strategy import (
    BaseStrategy,
    atr_exits,
    base_frame,
    confidence_expression,
    indicator_column,
    indicator_parts,
    side_expression,
)
from sdk.timeframe import Timeframe


class EmaCrossStrategy(BaseStrategy):
    key = "ema_cross"
    name = "EMA cross"
    description = "Fast EMA crosses the slow EMA; ATR-based stop and take."
    timeframe = Timeframe.H1
    defaults = {
        "fast": 20,
        "slow": 50,
        "atr_period": 14,
        "stop_atr": 2.0,
        "take_atr": 4.0,
    }

    @property
    def required_bars(self) -> int:
        return self._int("slow") + self._int("atr_period") + 2

    def prepare(self, bars: pl.DataFrame) -> pl.DataFrame:
        fast, slow, atr_period = self._int("fast"), self._int("slow"), self._int("atr_period")
        data = base_frame(bars).with_columns(
            indicator_column(bars, f"ema:{fast}", "fast"),
            indicator_column(bars, f"ema:{slow}", "slow"),
            indicator_column(bars, f"atr:{atr_period}", "atr"),
        )
        data = data.with_columns(
            pl.col("fast").shift(1).alias("fast_prev"),
            pl.col("slow").shift(1).alias("slow_prev"),
        )
        cross_up = (pl.col("fast_prev") <= pl.col("slow_prev")) & (pl.col("fast") > pl.col("slow"))
        cross_down = (pl.col("fast_prev") >= pl.col("slow_prev")) & (
            pl.col("fast") < pl.col("slow")
        )
        data = data.with_columns(side_expression(cross_up, cross_down))
        data = atr_exits(data, stop_atr=self._float("stop_atr"), take_atr=self._float("take_atr"))
        divergence = ((pl.col("fast") - pl.col("slow")).abs() / pl.col("atr")).clip(0.0, 2.0)
        return data.with_columns(confidence_expression(0.55 + divergence * 0.15))

    def describe(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        fast, slow, atr_period = self._int("fast"), self._int("slow"), self._int("atr_period")
        direction = "above" if int(row["_side"]) > 0 else "below"
        return (
            f"EMA{fast} crossed {direction} EMA{slow}",
            f"EMA{fast}={float(row['fast']):.4f}, EMA{slow}={float(row['slow']):.4f},"
            f" ATR{atr_period}={float(row['atr']):.4f}",
            f"close={float(row['close']):.4f}",
        )


class RsiReversionStrategy(BaseStrategy):
    key = "rsi_reversion"
    name = "RSI reversion"
    description = "RSI leaves oversold/overbought zone; fade the move with an ATR stop."
    timeframe = Timeframe.H1
    defaults = {
        "period": 14,
        "lower": 30.0,
        "upper": 70.0,
        "atr_period": 14,
        "stop_atr": 1.5,
        "take_atr": 3.0,
    }

    @property
    def required_bars(self) -> int:
        return self._int("period") + self._int("atr_period") + 5

    def prepare(self, bars: pl.DataFrame) -> pl.DataFrame:
        period, atr_period = self._int("period"), self._int("atr_period")
        lower, upper = self._float("lower"), self._float("upper")
        data = base_frame(bars).with_columns(
            indicator_column(bars, f"rsi:{period}", "rsi"),
            indicator_column(bars, f"atr:{atr_period}", "atr"),
        )
        data = data.with_columns(pl.col("rsi").shift(1).alias("rsi_prev"))
        from_oversold = (pl.col("rsi_prev") < lower) & (pl.col("rsi") >= lower)
        from_overbought = (pl.col("rsi_prev") > upper) & (pl.col("rsi") <= upper)
        data = data.with_columns(side_expression(from_oversold, from_overbought))
        depth = (
            pl.when(pl.col("_side") == 1)
            .then((lower - pl.col("rsi_prev")) / lower)
            .when(pl.col("_side") == -1)
            .then((pl.col("rsi_prev") - upper) / (100.0 - upper))
            .otherwise(0.0)
        )
        data = atr_exits(data, stop_atr=self._float("stop_atr"), take_atr=self._float("take_atr"))
        return data.with_columns(confidence_expression(0.5 + depth.clip(0.0, 1.0) * 0.35))

    def describe(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        period, atr_period = self._int("period"), self._int("atr_period")
        zone = "oversold" if int(row["_side"]) > 0 else "overbought"
        return (
            f"RSI{period} left {zone} zone: {float(row['rsi_prev']):.1f} ->"
            f" {float(row['rsi']):.1f}",
            f"ATR{atr_period}={float(row['atr']):.4f}, close={float(row['close']):.4f}",
        )


class BollingerBreakoutStrategy(BaseStrategy):
    key = "bollinger_breakout"
    name = "Bollinger breakout"
    description = "Close leaves the Bollinger band; trend continuation with ATR targets."
    timeframe = Timeframe.H1
    defaults = {
        "period": 20,
        "deviations": 2.0,
        "atr_period": 14,
        "stop_atr": 2.0,
        "take_atr": 4.0,
    }

    @property
    def required_bars(self) -> int:
        return self._int("period") + self._int("atr_period") + 2

    def prepare(self, bars: pl.DataFrame) -> pl.DataFrame:
        period, atr_period = self._int("period"), self._int("atr_period")
        deviations = self._float("deviations")
        parts = indicator_parts(bars, f"bollinger:{period}:{deviations:g}")
        data = base_frame(bars).with_columns(
            pl.Series("upper", parts["upper"], dtype=pl.Float64),
            pl.Series("lower", parts["lower"], dtype=pl.Float64),
            indicator_column(bars, f"atr:{atr_period}", "atr"),
        )
        data = data.with_columns(
            pl.col("close").shift(1).alias("close_prev"),
            pl.col("upper").shift(1).alias("upper_prev"),
            pl.col("lower").shift(1).alias("lower_prev"),
        )
        broke_upper = (pl.col("close_prev") <= pl.col("upper_prev")) & (
            pl.col("close") > pl.col("upper")
        )
        broke_lower = (pl.col("close_prev") >= pl.col("lower_prev")) & (
            pl.col("close") < pl.col("lower")
        )
        data = data.with_columns(side_expression(broke_upper, broke_lower))
        push = (
            pl.when(pl.col("_side") == 1)
            .then(pl.col("close") - pl.col("upper"))
            .when(pl.col("_side") == -1)
            .then(pl.col("lower") - pl.col("close"))
            .otherwise(0.0)
        )
        data = atr_exits(data, stop_atr=self._float("stop_atr"), take_atr=self._float("take_atr"))
        return data.with_columns(
            confidence_expression(0.5 + (push / pl.col("atr")).clip(0.0, 2.0) * 0.15)
        )

    def describe(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        period, atr_period = self._int("period"), self._int("atr_period")
        deviations = self._float("deviations")
        buy = int(row["_side"]) > 0
        edge = "upper" if buy else "lower"
        band = float(row["upper"] if buy else row["lower"])
        return (
            f"close broke the Bollinger {edge} band ({period}, {deviations:g} sigma)",
            f"close={float(row['close']):.4f}, band={band:.4f},"
            f" ATR{atr_period}={float(row['atr']):.4f}",
        )


class DonchianBreakoutStrategy(BaseStrategy):
    key = "donchian_breakout"
    name = "Donchian breakout"
    description = "Close breaks the previous N-bar channel; classic trend following."
    timeframe = Timeframe.H1
    defaults = {
        "period": 20,
        "atr_period": 14,
        "stop_atr": 2.0,
        "take_atr": 4.0,
    }

    @property
    def required_bars(self) -> int:
        return self._int("period") + self._int("atr_period") + 2

    def prepare(self, bars: pl.DataFrame) -> pl.DataFrame:
        period, atr_period = self._int("period"), self._int("atr_period")
        parts = indicator_parts(bars, f"donchian:{period}")
        data = base_frame(bars).with_columns(
            pl.Series("upper", parts["upper"], dtype=pl.Float64),
            pl.Series("lower", parts["lower"], dtype=pl.Float64),
            indicator_column(bars, f"atr:{atr_period}", "atr"),
        )
        data = data.with_columns(
            pl.col("upper").shift(1).alias("upper_prev"),
            pl.col("lower").shift(1).alias("lower_prev"),
        )
        broke_up = pl.col("close") > pl.col("upper_prev")
        broke_down = pl.col("close") < pl.col("lower_prev")
        data = data.with_columns(side_expression(broke_up, broke_down))
        reference = (
            pl.when(pl.col("_side") == 1)
            .then(pl.col("upper_prev"))
            .when(pl.col("_side") == -1)
            .then(pl.col("lower_prev"))
            .otherwise(None)
        )
        data = data.with_columns(reference.alias("reference"))
        data = atr_exits(data, stop_atr=self._float("stop_atr"), take_atr=self._float("take_atr"))
        distance = ((pl.col("close") - pl.col("reference")).abs() / pl.col("atr")).clip(0.0, 2.0)
        return data.with_columns(confidence_expression(0.5 + distance * 0.15))

    def describe(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        period, atr_period = self._int("period"), self._int("atr_period")
        edge = "upper" if int(row["_side"]) > 0 else "lower"
        return (
            f"close broke the previous Donchian{period} {edge} ({float(row['reference']):.4f})",
            f"close={float(row['close']):.4f}, ATR{atr_period}={float(row['atr']):.4f}",
        )


class MacdTrendStrategy(BaseStrategy):
    key = "macd_trend"
    name = "MACD trend"
    description = "MACD crosses its signal line; momentum entry with ATR targets."
    timeframe = Timeframe.H1
    defaults = {
        "fast": 12,
        "slow": 26,
        "signal": 9,
        "atr_period": 14,
        "stop_atr": 2.0,
        "take_atr": 4.0,
    }

    @property
    def required_bars(self) -> int:
        return self._int("slow") + self._int("signal") + self._int("atr_period") + 2

    def prepare(self, bars: pl.DataFrame) -> pl.DataFrame:
        fast, slow, signal = self._int("fast"), self._int("slow"), self._int("signal")
        atr_period = self._int("atr_period")
        parts = indicator_parts(bars, f"macd:{fast}:{slow}:{signal}")
        data = base_frame(bars).with_columns(
            pl.Series("macd", parts["macd"], dtype=pl.Float64),
            pl.Series("signal_line", parts["signal"], dtype=pl.Float64),
            pl.Series("histogram", parts["histogram"], dtype=pl.Float64),
            indicator_column(bars, f"atr:{atr_period}", "atr"),
        )
        data = data.with_columns(
            pl.col("macd").shift(1).alias("macd_prev"),
            pl.col("signal_line").shift(1).alias("signal_prev"),
        )
        cross_up = (pl.col("macd_prev") <= pl.col("signal_prev")) & (
            pl.col("macd") > pl.col("signal_line")
        )
        cross_down = (pl.col("macd_prev") >= pl.col("signal_prev")) & (
            pl.col("macd") < pl.col("signal_line")
        )
        data = data.with_columns(side_expression(cross_up, cross_down))
        data = atr_exits(data, stop_atr=self._float("stop_atr"), take_atr=self._float("take_atr"))
        momentum = (pl.col("histogram").abs() / pl.col("atr")).clip(0.0, 2.0)
        return data.with_columns(confidence_expression(0.5 + momentum * 0.15))

    def describe(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        fast, slow, signal = self._int("fast"), self._int("slow"), self._int("signal")
        atr_period = self._int("atr_period")
        return (
            f"MACD({fast},{slow},{signal}) crossed its signal line",
            f"macd={float(row['macd']):.4f}, signal={float(row['signal_line']):.4f},"
            f" histogram={float(row['histogram']):.4f}",
            f"ATR{atr_period}={float(row['atr']):.4f}, close={float(row['close']):.4f}",
        )


STRATEGY_TYPES: tuple[type[BaseStrategy], ...] = (
    EmaCrossStrategy,
    RsiReversionStrategy,
    BollingerBreakoutStrategy,
    DonchianBreakoutStrategy,
    MacdTrendStrategy,
)

__all__ = [
    "STRATEGY_TYPES",
    "BollingerBreakoutStrategy",
    "DonchianBreakoutStrategy",
    "EmaCrossStrategy",
    "MacdTrendStrategy",
    "RsiReversionStrategy",
]


class MlStrategy(BaseStrategy):
    key = "ml"
    name = "ML logistic"
    description = "Logistic model trained offline; probability threshold with ATR exits."
    timeframe = Timeframe.H1
    defaults = {
        "threshold": 0.55,
        "atr_period": 14,
        "stop_atr": 2.0,
        "take_atr": 4.0,
    }

    @property
    def required_bars(self) -> int:
        return 60

    def prepare(self, bars: pl.DataFrame) -> pl.DataFrame:
        data = feature_frame(bars)
        model = None
        if "instrument_id" in bars.columns and bars.height > 0:
            instrument_id = int(bars.get_column("instrument_id")[0])
            inferred = infer_timeframe(bars.get_column("ts")) or self.timeframe.value
            selected = active_model_path(instrument_id, inferred)
            if selected is not None:
                model = load_model(selected)
        if model is None:
            model = load_model()
        if model is None:
            return data.with_columns(
                pl.lit(0).cast(pl.Int8).alias("_side"),
                pl.lit(None, dtype=pl.Float64).alias("_stop"),
                pl.lit(None, dtype=pl.Float64).alias("_take"),
                pl.lit(0.0).alias("_confidence"),
                pl.lit(0.0).alias("_prob"),
            )
        threshold = self._float("threshold")
        atr_period = self._int("atr_period")
        data = data.with_columns(probability_column(model, data))
        data = data.with_columns(
            pl.when(pl.col("_prob") >= threshold)
            .then(1)
            .when(pl.col("_prob") <= 1.0 - threshold)
            .then(-1)
            .otherwise(0)
            .cast(pl.Int8)
            .alias("_side"),
            indicator_column(bars, f"atr:{atr_period}", "atr"),
        )
        data = atr_exits(data, stop_atr=self._float("stop_atr"), take_atr=self._float("take_atr"))
        confidence = pl.max_horizontal(pl.col("_prob"), 1.0 - pl.col("_prob")).clip(0.5, 1.0)
        return data.with_columns(confidence.alias("_confidence"))

    def describe(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        probability = float(row.get("_prob", 0.0))
        return (
            f"ML probability up={probability:.3f} (threshold {self._float('threshold'):.2f})",
            "model: data/models/latest.json",
            f"close={float(row['close']):.4f}",
        )
