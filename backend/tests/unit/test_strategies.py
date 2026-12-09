from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from app.models.signals import SignalSide, StrategySignal
from sdk.library import (
    BollingerBreakoutStrategy,
    DonchianBreakoutStrategy,
    EmaCrossStrategy,
    MacdTrendStrategy,
    RsiReversionStrategy,
)
from sdk.registry import create_strategy, strategy_catalog, strategy_keys

START = datetime(2026, 1, 1, tzinfo=UTC)


def frame(
    closes: list[float],
    *,
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    spread: float = 1.0,
    volume: float | None = 1000.0,
) -> pl.DataFrame:
    highs = highs if highs is not None else [value + spread for value in closes]
    lows = lows if lows is not None else [value - spread for value in closes]
    return pl.DataFrame(
        {
            "ts": [START + timedelta(hours=index) for index in range(len(closes))],
            "open": closes,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": [volume] * len(closes),
        }
    )


def flat_then_spike(before: int, level: float, spike: float) -> pl.DataFrame:
    closes = [level] * before + [spike]
    return frame(closes)


def test_ema_cross_fires_on_the_crossing_bar() -> None:
    bars = flat_then_spike(79, 100.0, 120.0)
    signal = EmaCrossStrategy().evaluate(bars)

    assert signal is not None
    assert signal.side is SignalSide.BUY
    assert signal.stop < signal.entry < signal.take
    assert 0.0 <= signal.confidence <= 1.0
    assert any("EMA20" in reason for reason in signal.reasons)


def test_ema_cross_is_quiet_on_a_flat_series() -> None:
    assert EmaCrossStrategy().evaluate(frame([100.0] * 120)) is None


def test_ema_cross_requires_enough_bars() -> None:
    assert EmaCrossStrategy().evaluate(frame([100.0] * 10)) is None


def test_rsi_reversion_buys_after_an_oversold_cross() -> None:
    closes = [100.0 - index for index in range(30)] + [73.0]
    bars = frame(closes)
    signal = RsiReversionStrategy({"period": 5}).evaluate(bars)

    assert signal is not None
    assert signal.side is SignalSide.BUY
    assert signal.stop < signal.entry < signal.take
    assert any("RSI5" in reason for reason in signal.reasons)


def test_rsi_reversion_is_quiet_without_a_cross() -> None:
    assert RsiReversionStrategy().evaluate(frame([100.0] * 60)) is None


def test_bollinger_breakout_buys_above_the_upper_band() -> None:
    bars = flat_then_spike(60, 100.0, 106.0)
    signal = BollingerBreakoutStrategy().evaluate(bars)

    assert signal is not None
    assert signal.side is SignalSide.BUY
    assert any("Bollinger" in reason for reason in signal.reasons)


def test_donchian_breakout_buys_above_the_previous_channel() -> None:
    closes = [100.0 + index * 0.5 for index in range(40)] + [125.0]
    signal = DonchianBreakoutStrategy().evaluate(frame(closes))

    assert signal is not None
    assert signal.side is SignalSide.BUY
    assert any("Donchian20" in reason for reason in signal.reasons)


def test_macd_trend_buys_on_a_positive_cross() -> None:
    bars = flat_then_spike(60, 100.0, 112.0)
    signal = MacdTrendStrategy().evaluate(bars)

    assert signal is not None
    assert signal.side is SignalSide.BUY
    assert any("MACD" in reason for reason in signal.reasons)


def test_macd_trend_is_quiet_on_a_flat_series() -> None:
    assert MacdTrendStrategy().evaluate(frame([100.0] * 120)) is None


def test_registry_exposes_six_strategies() -> None:
    assert strategy_keys() == [
        "ema_cross",
        "rsi_reversion",
        "bollinger_breakout",
        "donchian_breakout",
        "macd_trend",
        "ml",
    ]
    catalog = {meta.key: meta for meta in strategy_catalog()}
    assert len(catalog) == 6
    assert catalog["ema_cross"].params["slow"] == 50
    assert all(meta.description for meta in catalog.values())


def test_registry_accepts_parameter_overrides() -> None:
    strategy = create_strategy("ema_cross", {"fast": 5, "slow": 12, "bogus": 1})
    assert strategy.meta.params["fast"] == 5
    assert strategy.meta.params["slow"] == 12
    assert "bogus" not in strategy.meta.params
    assert strategy.required_bars == 12 + 14 + 2


def test_registry_rejects_unknown_keys() -> None:
    with pytest.raises(KeyError):
        create_strategy("astrology")


def test_signal_validation_rejects_bad_geometry() -> None:
    with pytest.raises(ValueError, match="stop < entry < take"):
        StrategySignal(
            side=SignalSide.BUY,
            entry=100.0,
            stop=101.0,
            take=110.0,
            confidence=0.5,
            reasons=("x",),
        )
    with pytest.raises(ValueError, match="confidence"):
        StrategySignal(
            side=SignalSide.BUY,
            entry=100.0,
            stop=99.0,
            take=110.0,
            confidence=1.5,
            reasons=("x",),
        )
    with pytest.raises(ValueError, match="explain"):
        StrategySignal(
            side=SignalSide.BUY,
            entry=100.0,
            stop=99.0,
            take=110.0,
            confidence=0.5,
            reasons=(),
        )


def test_sell_geometry_is_mirrored() -> None:
    closes = [100.0] * 79 + [80.0]
    signal = EmaCrossStrategy().evaluate(frame(closes))
    assert signal is not None
    assert signal.side is SignalSide.SELL
    assert signal.take < signal.entry < signal.stop
