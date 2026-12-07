"""Indicators on polars/numpy (SPEC FR-4).

The full FR-4 library: SMA/EMA/WMA, RSI, MACD, Bollinger, ATR, Stochastic, ADX,
OBV, VWAP, Donchian, Ichimoku, Supertrend. No TA-Lib (C dependency, SPEC §11).
Formulas follow the conventional definitions; tests pin reference values.

Every function returns plain lists with `None` during warm-up, so the API and the
chart never see NaN.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

MAX_PERIOD = 500

DEFAULTS: dict[str, tuple[int | float, ...]] = {
    "sma": (20,),
    "ema": (20,),
    "wma": (20,),
    "rsi": (14,),
    "atr": (14,),
    "macd": (12, 26, 9),
    "alligator": (13, 8, 5),
    "bollinger": (20, 2.0),
    "stochastic": (14, 3),
    "adx": (14,),
    "obv": (),
    "vwap": (),
    "donchian": (20,),
    "ichimoku": (9, 26, 52),
    "supertrend": (10, 3.0),
}


class IndicatorError(ValueError):
    """Unknown indicator or bad parameters — surfaced as HTTP 400."""


@dataclass(frozen=True, slots=True)
class IndicatorSpec:
    kind: str
    params: tuple[int | float, ...]

    @property
    def name(self) -> str:
        return "_".join([self.kind, *(f"{param:g}" for param in self.params)])


def _p(spec: IndicatorSpec, index: int) -> int:
    return int(spec.params[index])


def _pf(spec: IndicatorSpec, index: int) -> float:
    return float(spec.params[index])


def parse_indicator(raw: str) -> IndicatorSpec:
    parts = [part.strip().lower() for part in raw.split(":") if part.strip()]
    if not parts:
        raise IndicatorError("empty indicator")
    kind, raw_params = parts[0], parts[1:]
    if kind not in DEFAULTS:
        raise IndicatorError(f"unknown indicator {kind!r}")
    defaults = DEFAULTS[kind]
    if not raw_params:
        return IndicatorSpec(kind=kind, params=defaults)
    if len(raw_params) != len(defaults):
        msg = f"indicator {kind!r} expects {len(defaults)} parameter(s)"
        raise IndicatorError(msg)
    params: list[int | float] = []
    for raw_value, expected in zip(raw_params, defaults, strict=True):
        try:
            number = float(raw_value)
        except ValueError as exc:
            msg = f"indicator {kind!r} expects numeric parameters"
            raise IndicatorError(msg) from exc
        if isinstance(expected, int) and not number.is_integer():
            msg = f"indicator {kind!r} expects integer parameters"
            raise IndicatorError(msg)
        if number <= 0 or number > MAX_PERIOD:
            msg = f"indicator {kind!r} parameters must be between 1 and {MAX_PERIOD}"
            raise IndicatorError(msg)
        params.append(int(number) if isinstance(expected, int) else number)
    return IndicatorSpec(kind=kind, params=tuple(params))


def compute_indicators(frame: pl.DataFrame, raw_specs: list[str]) -> dict[str, Any]:
    """Return `{name: series}`; a series is a list with `None` during warm-up."""
    specs = [parse_indicator(raw) for raw in raw_specs]
    if frame.is_empty():
        return {}
    columns = [
        pl.col("close").cast(pl.Float64),
        pl.col("high").cast(pl.Float64),
        pl.col("low").cast(pl.Float64),
    ]
    if "volume" in frame.columns:
        columns.append(pl.col("volume").cast(pl.Float64))
    if "ts" in frame.columns:
        columns.append(pl.col("ts").alias("_ts"))
    data = frame.select(columns)
    close = pl.col("close")

    result: dict[str, Any] = {}
    for spec in specs:
        match spec.kind:
            case "sma":
                result[spec.name] = _series(data, close.rolling_mean(_p(spec, 0)))
            case "ema":
                result[spec.name] = _series(
                    data, close.ewm_mean(span=_p(spec, 0), adjust=False, min_samples=1)
                )
            case "wma":
                result[spec.name] = _wma(data, _p(spec, 0))
            case "rsi":
                result[spec.name] = _series(data, _rsi(close, _p(spec, 0)))
            case "atr":
                result[spec.name] = _series(
                    data, _atr(pl.col("high"), pl.col("low"), close, _p(spec, 0))
                )
            case "alligator":
                result[spec.name] = _alligator(data, _p(spec, 0), _p(spec, 1), _p(spec, 2))
            case "macd":
                fast = _p(spec, 0)
                slow = _p(spec, 1)
                signal = _p(spec, 2)
                macd = close.ewm_mean(span=fast, adjust=False, min_samples=1) - close.ewm_mean(
                    span=slow, adjust=False, min_samples=1
                )
                signal_line = macd.ewm_mean(span=signal, adjust=False, min_samples=signal)
                result[spec.name] = {
                    "macd": _series(data, macd),
                    "signal": _series(data, signal_line),
                    "histogram": _series(data, macd - signal_line),
                }
            case "bollinger":
                period = _p(spec, 0)
                deviations = _pf(spec, 1)
                middle = close.rolling_mean(period)
                spread = close.rolling_std(period, ddof=0) * float(deviations)
                result[spec.name] = {
                    "middle": _series(data, middle),
                    "upper": _series(data, middle + spread),
                    "lower": _series(data, middle - spread),
                }
            case "stochastic":
                k_period = _p(spec, 0)
                d_period = _p(spec, 1)
                lowest = pl.col("low").rolling_min(k_period)
                highest = pl.col("high").rolling_max(k_period)
                spread = highest - lowest
                raw_k = pl.when(spread == 0).then(50.0).otherwise((close - lowest) / spread * 100.0)
                result[spec.name] = {
                    "k": _series(data, raw_k),
                    "d": _series(data, raw_k.rolling_mean(d_period)),
                }
            case "adx":
                period = _p(spec, 0)
                result[spec.name] = _adx(data, period)
            case "obv":
                result[spec.name] = _obv(data)
            case "vwap":
                result[spec.name] = _vwap(data)
            case "donchian":
                period = _p(spec, 0)
                result[spec.name] = {
                    "upper": _series(data, pl.col("high").rolling_max(period)),
                    "middle": _series(
                        data,
                        (pl.col("high").rolling_max(period) + pl.col("low").rolling_min(period))
                        / 2.0,
                    ),
                    "lower": _series(data, pl.col("low").rolling_min(period)),
                }
            case "ichimoku":
                result[spec.name] = _ichimoku(data, _p(spec, 0), _p(spec, 1), _p(spec, 2))
            case "supertrend":
                result[spec.name] = _supertrend(data, _p(spec, 0), _pf(spec, 1))
    return result


# -- individual indicators --------------------------------------------------


def _smma(values: list[float], period: int) -> list[float | None]:
    """Wilder's smoothed moving average with a plain SMA seed."""
    result: list[float | None] = [None] * len(values)
    if len(values) < period:
        return result
    seed = sum(values[:period]) / period
    result[period - 1] = seed
    previous = seed
    for index in range(period, len(values)):
        previous = (previous * (period - 1) + values[index]) / period
        result[index] = previous
    return result


def _alligator(
    data: pl.DataFrame, jaw: int, teeth: int, lips: int
) -> dict[str, list[float | None]]:
    """Bill Williams Alligator: SMMA of median price, shifted 8/5/3 bars."""
    median = (
        data.select(((pl.col("high") + pl.col("low")) / 2.0).alias("median"))
        .get_column("median")
        .to_list()
    )
    prices = [float(value) for value in median]
    lines = {
        "jaw": (_smma(prices, jaw), 8),
        "teeth": (_smma(prices, teeth), 5),
        "lips": (_smma(prices, lips), 3),
    }
    result: dict[str, list[float | None]] = {}
    for name, (series, shift) in lines.items():
        shifted: list[float | None] = [None] * len(series)
        for index in range(shift, len(series)):
            shifted[index] = series[index - shift]
        result[name] = shifted
    return result


def _rsi(close: pl.Expr, period: int) -> pl.Expr:
    delta = close.diff()
    gain = pl.when(delta > 0).then(delta).otherwise(0.0)
    loss = pl.when(delta < 0).then(-delta).otherwise(0.0)
    average_gain = gain.ewm_mean(alpha=1.0 / period, adjust=False, min_samples=period + 1)
    average_loss = loss.ewm_mean(alpha=1.0 / period, adjust=False, min_samples=period + 1)
    relative = average_gain / average_loss
    return (
        pl.when(average_loss == 0.0)
        .then(pl.when(average_gain == 0.0).then(50.0).otherwise(100.0))
        .otherwise(100.0 - 100.0 / (1.0 + relative))
    )


def _atr(high: pl.Expr, low: pl.Expr, close: pl.Expr, period: int) -> pl.Expr:
    previous_close = close.shift(1)
    true_range = pl.max_horizontal(
        high - low,
        (high - previous_close).abs(),
        (low - previous_close).abs(),
    )
    return true_range.ewm_mean(alpha=1.0 / period, adjust=False, min_samples=period + 1)


def _wma(data: pl.DataFrame, period: int) -> list[float | None]:
    values = data.get_column("close").to_numpy().astype(float)
    weights = np.arange(1, period + 1, dtype=float)
    output = np.full(values.shape, np.nan)
    if values.size >= period:
        output[period - 1 :] = np.convolve(values, weights[::-1], mode="valid") / weights.sum()
    return _from_numpy(output)


def _adx(data: pl.DataFrame, period: int) -> dict[str, list[float | None]]:
    plus_dm = (
        pl.when((pl.col("high").diff() > -pl.col("low").diff()) & (pl.col("high").diff() > 0))
        .then(pl.col("high").diff())
        .otherwise(0.0)
    )
    minus_dm = (
        pl.when((-pl.col("low").diff() > pl.col("high").diff()) & (-pl.col("low").diff() > 0))
        .then(-pl.col("low").diff())
        .otherwise(0.0)
    )
    atr = _atr(pl.col("high"), pl.col("low"), pl.col("close"), period)
    alpha = 1.0 / period
    plus_smoothed = plus_dm.ewm_mean(alpha=alpha, adjust=False, min_samples=period)
    minus_smoothed = minus_dm.ewm_mean(alpha=alpha, adjust=False, min_samples=period)
    plus_di = 100.0 * plus_smoothed / atr
    minus_di = 100.0 * minus_smoothed / atr
    denominator = plus_di + minus_di
    dx = (
        pl.when(denominator == 0)
        .then(0.0)
        .otherwise(100.0 * (plus_di - minus_di).abs() / denominator)
    )
    adx = dx.ewm_mean(alpha=alpha, adjust=False, min_samples=period)
    return {
        "adx": _series(data, adx),
        "plus_di": _series(data, plus_di),
        "minus_di": _series(data, minus_di),
    }


def _obv(data: pl.DataFrame) -> list[float | None]:
    if "volume" not in data.columns:
        return [None] * data.height
    volume = data.get_column("volume")
    if volume.null_count() * 2 >= data.height:
        return [None] * data.height
    signed = pl.when(pl.col("close").diff() > 0).then(1.0).when(pl.col("close").diff() < 0).then(
        -1.0
    ).otherwise(0.0) * volume.fill_null(0.0)
    return _series(data, signed.cum_sum())


def _vwap(data: pl.DataFrame) -> list[float | None]:
    if "volume" not in data.columns or data.get_column("volume").null_count() * 2 >= data.height:
        return [None] * data.height
    typical = (pl.col("high") + pl.col("low") + pl.col("close")) / 3.0
    volume = pl.col("volume").fill_null(0.0)
    ts_dtype = data.schema.get("_ts")
    if isinstance(ts_dtype, pl.Datetime):
        day = pl.col("_ts").dt.date()
        cumulative_volume = volume.cum_sum().over(day)
        cumulative_value = (typical * volume).cum_sum().over(day)
    else:
        cumulative_volume = volume.cum_sum()
        cumulative_value = (typical * volume).cum_sum()
    return _series(
        data,
        pl.when(cumulative_volume == 0).then(None).otherwise(cumulative_value / cumulative_volume),
    )


def _ichimoku(
    data: pl.DataFrame, tenkan: int, kijun: int, senkou: int
) -> dict[str, list[float | None]]:
    high, low = pl.col("high"), pl.col("low")

    def midpoint(period: int) -> pl.Expr:
        return (high.rolling_max(period) + low.rolling_min(period)) / 2.0

    tenkan_line = midpoint(tenkan)
    kijun_line = midpoint(kijun)
    senkou_a = ((tenkan_line + kijun_line) / 2.0).shift(kijun)
    senkou_b = midpoint(senkou).shift(kijun)
    chikou = pl.col("close").shift(-kijun)
    return {
        "tenkan": _series(data, tenkan_line),
        "kijun": _series(data, kijun_line),
        "senkou_a": _series(data, senkou_a),
        "senkou_b": _series(data, senkou_b),
        "chikou": _series(data, chikou),
    }


def _supertrend(
    data: pl.DataFrame, period: int, multiplier: float
) -> dict[str, list[float | None]]:
    high = data.get_column("high").to_numpy().astype(float)
    low = data.get_column("low").to_numpy().astype(float)
    close = data.get_column("close").to_numpy().astype(float)
    atr = np.asarray(
        data.select(_atr(pl.col("high"), pl.col("low"), pl.col("close"), period).alias("atr"))
        .get_column("atr")
        .to_numpy(),
        dtype=float,
    )
    size = close.size
    midpoint = (high + low) / 2.0
    basic_upper = midpoint + multiplier * atr
    basic_lower = midpoint - multiplier * atr
    final_upper = np.full(size, np.nan)
    final_lower = np.full(size, np.nan)
    trend = np.zeros(size, dtype=float)
    line = np.full(size, np.nan)

    start = int(np.argmax(~np.isnan(atr))) if np.any(~np.isnan(atr)) else size
    if start >= size:
        return {"supertrend": [None] * size, "direction": [None] * size}

    final_upper[start] = basic_upper[start]
    final_lower[start] = basic_lower[start]
    trend[start] = 1.0 if close[start] > final_upper[start] else -1.0
    for index in range(start + 1, size):
        final_upper[index] = (
            basic_upper[index]
            if basic_upper[index] < final_upper[index - 1]
            or close[index - 1] > final_upper[index - 1]
            else final_upper[index - 1]
        )
        final_lower[index] = (
            basic_lower[index]
            if basic_lower[index] > final_lower[index - 1]
            or close[index - 1] < final_lower[index - 1]
            else final_lower[index - 1]
        )
        if trend[index - 1] > 0:
            trend[index] = 1.0 if close[index] > final_lower[index] else -1.0
        else:
            trend[index] = -1.0 if close[index] < final_upper[index] else 1.0

    for index in range(start, size):
        line[index] = final_lower[index] if trend[index] > 0 else final_upper[index]

    return {
        "supertrend": _from_numpy(line),
        "direction": _from_numpy(trend, nan_value=None, before=start),
    }


# -- helpers ----------------------------------------------------------------


def _series(data: pl.DataFrame, expression: pl.Expr) -> list[float | None]:
    values = data.select(expression.alias("value").cast(pl.Float64)).get_column("value").to_list()
    return [None if value is None else round(float(value), 10) for value in values]


def _from_numpy(
    values: np.ndarray, *, nan_value: float | None = None, before: int = 0
) -> list[float | None]:
    result: list[float | None] = []
    for index, value in enumerate(values):
        if index < before or not np.isfinite(value):
            result.append(nan_value)
        else:
            result.append(round(float(value), 10))
    return result
