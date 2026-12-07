"""Composite strategy: N indicators, M-of-N intersection (ADR-025).

Rules are data, not code: `{kind, params, condition, value}`. The evaluator
computes each indicator through `sdk.indicators`, maps it to buy/sell/neutral,
and emits a signal only when at least `min_matches` rules agree without
conflicting rules. Signals use ATR-based stop/take, like the built-in library.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import polars as pl

from sdk.indicator_catalog import indicator_meta
from sdk.indicators import compute_indicators, parse_indicator
from sdk.signals import SignalSide, StrategySignal

Direction = Literal["both", "buy", "sell"]

BUY = 1
SELL = -1
NEUTRAL = 0


@dataclass(frozen=True, slots=True)
class IndicatorRule:
    kind: str
    params: tuple[int | float, ...]
    condition: str
    value: float | None = None

    @property
    def spec(self) -> str:
        return ":".join([self.kind, *(f"{param:g}" for param in self.params)])

    @property
    def label(self) -> str:
        suffix = f" {self.value:g}" if self.value is not None else ""
        return f"{self.kind} {self.condition}{suffix}"


@dataclass(frozen=True, slots=True)
class RuleResult:
    side: int
    reason: str | None


@dataclass(frozen=True, slots=True)
class CompositeDecision:
    side: SignalSide | None
    matches: int
    reasons: tuple[str, ...]
    rule_sides: tuple[int, ...]
    confidence: float


def validate_rule(rule: IndicatorRule) -> None:
    meta = indicator_meta(rule.kind)
    if meta is None:
        raise ValueError(f"unknown indicator {rule.kind!r}")
    if len(rule.params) != len(meta.params):
        raise ValueError(f"{rule.kind} expects {len(meta.params)} parameter(s)")
    for param, raw in zip(meta.params, rule.params, strict=True):
        number = float(raw)
        if not param.minimum <= number <= param.maximum:
            raise ValueError(f"{rule.kind}.{param.name} is out of range")
        if param.type == "int" and not float(number).is_integer():
            raise ValueError(f"{rule.kind}.{param.name} must be an integer")
    if rule.condition not in meta.conditions:
        raise ValueError(f"{rule.kind} does not support {rule.condition!r}")
    if rule.condition in {"above", "below"} and rule.value is None:
        raise ValueError(f"{rule.kind} {rule.condition} requires a value")


def evaluate_composite(
    frame: pl.DataFrame,
    rules: Sequence[IndicatorRule],
    *,
    min_matches: int = 2,
    require_no_conflict: bool = True,
    direction: Direction = "both",
) -> CompositeDecision:
    if len(rules) < 2:
        raise ValueError("a composite strategy needs at least two rules")
    if not 2 <= min_matches <= len(rules):
        raise ValueError("min_matches must be between 2 and the number of rules")
    for rule in rules:
        validate_rule(rule)
    if frame.is_empty() or (
        "is_closed" in frame.columns and not bool(frame.get_column("is_closed")[-1])
    ):
        return CompositeDecision(None, 0, (), (), 0.0)
    metas = [indicator_meta(rule.kind) for rule in rules]
    warmup = max(meta.warmup for meta in metas if meta is not None)
    if frame.height < warmup + 2:
        return CompositeDecision(None, 0, (), (), 0.0)

    results = [_safe_rule(frame, rule) for rule in rules]
    buy_matches = sum(1 for result in results if result.side == BUY)
    sell_matches = sum(1 for result in results if result.side == SELL)

    side: SignalSide | None = None
    if (
        direction in {"both", "buy"}
        and buy_matches >= min_matches
        and (not require_no_conflict or sell_matches == 0)
    ):
        side = SignalSide.BUY
    if (
        side is None
        and direction in {"both", "sell"}
        and sell_matches >= min_matches
        and (not require_no_conflict or buy_matches == 0)
    ):
        side = SignalSide.SELL

    if side is None:
        return CompositeDecision(None, 0, (), tuple(item.side for item in results), 0.0)
    matches = buy_matches if side is SignalSide.BUY else sell_matches
    wanted = BUY if side is SignalSide.BUY else SELL
    reasons = tuple(result.reason or "" for result in results if result.side == wanted)
    return CompositeDecision(
        side=side,
        matches=matches,
        reasons=reasons,
        rule_sides=tuple(item.side for item in results),
        confidence=matches / len(rules),
    )


def composite_signal(
    frame: pl.DataFrame,
    rules: Sequence[IndicatorRule],
    *,
    min_matches: int = 2,
    require_no_conflict: bool = True,
    direction: Direction = "both",
    atr_period: int = 14,
    stop_atr: float = 2.0,
    take_atr: float = 4.0,
) -> StrategySignal | None:
    decision = evaluate_composite(
        frame,
        rules,
        min_matches=min_matches,
        require_no_conflict=require_no_conflict,
        direction=direction,
    )
    if decision.side is None:
        return None
    atr_series = compute_indicators(frame, [f"atr:{atr_period}"])
    atr = _last(_series_values(atr_series.get(f"atr_{atr_period}")))
    entry = float(frame.get_column("close")[-1])
    if atr is None or atr <= 0:
        return None
    if decision.side is SignalSide.BUY:
        stop = entry - atr * stop_atr
        take = entry + atr * take_atr
    else:
        stop = entry + atr * stop_atr
        take = entry - atr * take_atr
    return StrategySignal(
        side=decision.side,
        entry=entry,
        stop=stop,
        take=take,
        confidence=decision.confidence,
        reasons=decision.reasons,
    )


def _safe_rule(frame: pl.DataFrame, rule: IndicatorRule) -> RuleResult:
    try:
        return _evaluate_rule(frame, rule)
    except (ValueError, IndexError):
        return RuleResult(NEUTRAL, None)


def _evaluate_rule(frame: pl.DataFrame, rule: IndicatorRule) -> RuleResult:
    parsed = parse_indicator(rule.spec)
    series = compute_indicators(frame, [rule.spec])[parsed.name]
    condition = rule.condition
    kind = rule.kind

    if kind == "macd":
        histogram = _series_values(series, "histogram")
        if _is_cross(histogram, condition):
            return RuleResult(BUY, f"MACD histogram crossed above zero ({rule.spec})")
        if _is_cross(histogram, condition, down=True):
            return RuleResult(SELL, f"MACD histogram crossed below zero ({rule.spec})")
        if condition == "bullish" and _last(histogram) > 0:
            return RuleResult(BUY, f"MACD histogram is positive ({rule.spec})")
        if condition == "bearish" and _last(histogram) < 0:
            return RuleResult(SELL, f"MACD histogram is negative ({rule.spec})")
        return RuleResult(NEUTRAL, None)

    if kind == "alligator":
        jaw = _last(_series_values(series, "jaw"))
        teeth = _last(_series_values(series, "teeth"))
        lips = _last(_series_values(series, "lips"))
        if condition == "bullish" and lips > teeth > jaw:
            return RuleResult(BUY, f"Alligator lips > teeth > jaw ({rule.spec})")
        if condition == "bearish" and lips < teeth < jaw:
            return RuleResult(SELL, f"Alligator lips < teeth < jaw ({rule.spec})")
        return RuleResult(NEUTRAL, None)

    if kind == "rsi":
        value = _last(_series_values(series))
        if condition == "above" and value > (rule.value or 0):
            return RuleResult(BUY, f"RSI above {rule.value:g} ({rule.spec})")
        if condition == "below" and value < (rule.value or 0):
            return RuleResult(SELL, f"RSI below {rule.value:g} ({rule.spec})")
        if condition == "bullish" and value > 50:
            return RuleResult(BUY, f"RSI above 50 ({rule.spec})")
        if condition == "bearish" and value < 50:
            return RuleResult(SELL, f"RSI below 50 ({rule.spec})")
        return RuleResult(NEUTRAL, None)

    if kind in {"ema", "sma"}:
        line = _series_values(series)
        close = _close_values(frame)
        if condition == "price_above" and close[-1] > _last(line):
            return RuleResult(BUY, f"price above {kind.upper()} ({rule.spec})")
        if condition == "price_below" and close[-1] < _last(line):
            return RuleResult(SELL, f"price below {kind.upper()} ({rule.spec})")
        if condition == "cross_up" and close[-2] <= _at(line, -2) < close[-1]:
            return RuleResult(BUY, f"price crossed above {kind.upper()} ({rule.spec})")
        if condition == "cross_down" and close[-2] >= _at(line, -2) > close[-1]:
            return RuleResult(SELL, f"price crossed below {kind.upper()} ({rule.spec})")
        return RuleResult(NEUTRAL, None)

    if kind == "bollinger":
        close = _close_values(frame)
        upper = _last(_series_values(series, "upper"))
        lower = _last(_series_values(series, "lower"))
        middle = _last(_series_values(series, "middle"))
        if condition == "above_upper" and close[-1] > upper:
            return RuleResult(BUY, f"close above upper band ({rule.spec})")
        if condition == "below_lower" and close[-1] < lower:
            return RuleResult(SELL, f"close below lower band ({rule.spec})")
        if condition == "above_middle" and close[-1] > middle:
            return RuleResult(BUY, f"close above middle band ({rule.spec})")
        if condition == "below_middle" and close[-1] < middle:
            return RuleResult(SELL, f"close below middle band ({rule.spec})")
        return RuleResult(NEUTRAL, None)

    if kind == "adx":
        value = _last(_series_values(series, "adx"))
        if condition == "above" and value > (rule.value or 0):
            return RuleResult(BUY, f"ADX above {rule.value:g} ({rule.spec})")
        if condition == "below" and value < (rule.value or 0):
            return RuleResult(SELL, f"ADX below {rule.value:g} ({rule.spec})")
        return RuleResult(NEUTRAL, None)

    return RuleResult(NEUTRAL, None)


def _series_values(series: Any, key: str | None = None) -> list[float | None]:
    if key is not None:
        if not isinstance(series, dict):
            raise ValueError("expected an indicator mapping")
        series = series.get(key)
    if not isinstance(series, list):
        raise ValueError("indicator series is missing")
    return [None if value is None else float(value) for value in series]


def _close_values(frame: pl.DataFrame) -> list[float]:
    return [float(value) for value in frame.get_column("close").to_list()]


def _at(series: Sequence[float | None], index: int) -> float:
    value = series[index]
    if value is None:
        raise ValueError("indicator is still warming up")
    return float(value)


def _last(series: Sequence[float | None]) -> float:
    value = series[-1]
    if value is None:
        raise ValueError("indicator is still warming up")
    return float(value)


def _is_cross(series: Sequence[float | None], condition: str, *, down: bool = False) -> bool:
    expected = "cross_down" if down else "cross_up"
    if condition != expected or len(series) < 2:
        return False
    previous, current = series[-2], series[-1]
    if previous is None or current is None:
        return False
    return previous <= 0 < current if not down else previous >= 0 > current


__all__ = [
    "CompositeDecision",
    "Direction",
    "IndicatorRule",
    "RuleResult",
    "composite_signal",
    "evaluate_composite",
    "validate_rule",
]
