from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from sdk.composite import (
    IndicatorRule,
    composite_signal,
    evaluate_composite,
    validate_rule,
)


def frame(count: int = 120) -> pl.DataFrame:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    timestamps = [start + timedelta(hours=index) for index in range(count)]
    closes = [100.0 + index * 0.5 for index in range(count)]
    return pl.DataFrame(
        {
            "ts": timestamps,
            "open": closes,
            "high": [value + 1.0 for value in closes],
            "low": [value - 1.0 for value in closes],
            "close": closes,
            "volume": [1000.0] * count,
            "is_closed": [True] * count,
        }
    )


EMA_ABOVE = IndicatorRule("ema", (10,), "price_above")
RSI_ABOVE = IndicatorRule("rsi", (14,), "above", 50.0)
RSI_BELOW = IndicatorRule("rsi", (14,), "below", 50.0)
ADX_BELOW = IndicatorRule("adx", (14,), "below", 101.0)
ALLIGATOR_BULL = IndicatorRule("alligator", (13, 8, 5), "bullish")


def test_two_of_two_buys_in_an_uptrend() -> None:
    decision = evaluate_composite(frame(), [EMA_ABOVE, RSI_ABOVE], min_matches=2)
    assert decision.side is not None
    assert decision.side.value == "buy"
    assert decision.matches == 2
    assert len(decision.reasons) == 2


def test_one_of_two_does_not_emit() -> None:
    decision = evaluate_composite(frame(), [EMA_ABOVE, RSI_BELOW], min_matches=2)
    assert decision.side is None


def test_conflict_blocks_signal_unless_disabled() -> None:
    rules = [EMA_ABOVE, RSI_ABOVE, ADX_BELOW]
    strict = evaluate_composite(frame(), rules, min_matches=2)
    assert strict.side is None

    relaxed = evaluate_composite(frame(), rules, min_matches=2, require_no_conflict=False)
    assert relaxed.side is not None
    assert relaxed.side.value == "buy"


def test_alligator_participates_in_the_intersection() -> None:
    decision = evaluate_composite(frame(), [EMA_ABOVE, ALLIGATOR_BULL], min_matches=2)
    assert decision.side is not None
    assert decision.side.value == "buy"


def test_composite_signal_has_atr_targets() -> None:
    signal = composite_signal(frame(), [EMA_ABOVE, RSI_ABOVE], min_matches=2)
    assert signal is not None
    assert signal.side.value == "buy"
    assert signal.stop < signal.entry < signal.take
    assert signal.confidence == 1.0


def test_rule_validation_rejects_bad_condition_and_length() -> None:
    with pytest.raises(ValueError, match="does not support"):
        validate_rule(IndicatorRule("ema", (10,), "bullish"))
    with pytest.raises(ValueError, match="requires a value"):
        validate_rule(IndicatorRule("rsi", (14,), "above"))
    with pytest.raises(ValueError, match="at least two"):
        evaluate_composite(frame(), [EMA_ABOVE], min_matches=2)
    with pytest.raises(ValueError, match="min_matches"):
        evaluate_composite(frame(), [EMA_ABOVE, RSI_ABOVE], min_matches=3)
