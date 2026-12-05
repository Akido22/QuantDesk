from __future__ import annotations

from datetime import UTC, datetime

import polars as pl
import pytest

from sdk.indicators import IndicatorError, compute_indicators, parse_indicator


def frame(
    closes: list[float], *, highs: list[float] | None = None, lows: list[float] | None = None
) -> pl.DataFrame:
    highs = highs if highs is not None else [value + 1 for value in closes]
    lows = lows if lows is not None else [value - 1 for value in closes]
    return pl.DataFrame(
        {
            "close": closes,
            "high": highs,
            "low": lows,
            "open": closes,
            "volume": [1.0] * len(closes),
            "ts": list(range(len(closes))),
        }
    )


def test_sma_reference_values() -> None:
    result = compute_indicators(frame([1, 2, 3, 4, 5]), ["sma:3"])
    assert result["sma_3"] == [None, None, 2.0, 3.0, 4.0]


def test_ema_reference_values() -> None:
    result = compute_indicators(frame([1, 2, 3, 4]), ["ema:3"])
    # span=3 -> alpha=0.5; adjust=False
    assert result["ema_3"] == [1.0, 1.5, 2.25, 3.125]


def test_rsi_on_a_rising_series_is_100() -> None:
    closes = [float(value) for value in range(1, 20)]
    result = compute_indicators(frame(closes), ["rsi:14"])
    values = result["rsi_14"]
    assert values[:14] == [None] * 14
    assert values[-1] == pytest.approx(100.0)


def test_rsi_on_a_falling_series_is_zero() -> None:
    closes = [float(value) for value in range(20, 1, -1)]
    result = compute_indicators(frame(closes), ["rsi:14"])
    assert result["rsi_14"][-1] == pytest.approx(0.0)


def test_rsi_on_a_flat_series_is_50() -> None:
    result = compute_indicators(frame([5.0] * 20), ["rsi:14"])
    assert result["rsi_14"][-1] == pytest.approx(50.0)


def test_atr_equals_the_true_range_for_a_constant_range() -> None:
    closes = [100.0] * 30
    highs = [102.0] * 30
    lows = [98.0] * 30
    result = compute_indicators(frame(closes, highs=highs, lows=lows), ["atr:14"])
    assert result["atr_14"][-1] == pytest.approx(4.0)


def test_bollinger_on_a_flat_series_collapses_to_the_price() -> None:
    result = compute_indicators(frame([10.0] * 25), ["bollinger:20:2"])
    band = result["bollinger_20_2"]
    assert band["middle"][-1] == pytest.approx(10.0)
    assert band["upper"][-1] == pytest.approx(10.0)
    assert band["lower"][-1] == pytest.approx(10.0)


def test_bollinger_width_uses_the_standard_deviation() -> None:
    closes = [float(value) for value in range(1, 21)]
    result = compute_indicators(frame(closes), ["bollinger:20:2"])
    band = result["bollinger_20_2"]
    middle = sum(closes) / len(closes)
    variance = sum((value - middle) ** 2 for value in closes) / len(closes)
    deviation = variance**0.5
    assert band["middle"][-1] == pytest.approx(middle, abs=1e-9)
    assert band["upper"][-1] == pytest.approx(middle + 2 * deviation, abs=1e-9)
    assert band["lower"][-1] == pytest.approx(middle - 2 * deviation, abs=1e-9)


def test_macd_is_the_difference_of_two_emas() -> None:
    closes = [float(value) for value in range(1, 40)]
    result = compute_indicators(frame(closes), ["macd:12:26:9"])
    macd = result["macd_12_26_9"]
    explicit = compute_indicators(frame(closes), ["ema:12", "ema:26"])
    for index in range(25, len(closes)):
        expected = explicit["ema_12"][index] - explicit["ema_26"][index]
        assert macd["macd"][index] == pytest.approx(expected, abs=1e-9)
        if macd["signal"][index] is not None:
            assert macd["histogram"][index] == pytest.approx(
                macd["macd"][index] - macd["signal"][index], abs=1e-9
            )


def test_multiple_indicators_are_returned_together() -> None:
    result = compute_indicators(
        frame([float(value) for value in range(1, 60)]), ["ema:20", "rsi:14"]
    )
    assert set(result) == {"ema_20", "rsi_14"}


def test_empty_frame_returns_nothing() -> None:
    assert compute_indicators(pl.DataFrame(), ["ema:20"]) == {}


def test_unknown_indicator_is_rejected() -> None:
    with pytest.raises(IndicatorError, match="unknown indicator"):
        parse_indicator("heikin_ashi:9")


def test_bad_parameters_are_rejected() -> None:
    with pytest.raises(IndicatorError, match="numeric"):
        parse_indicator("ema:abc")
    with pytest.raises(IndicatorError, match="between 1 and"):
        parse_indicator("ema:0")
    with pytest.raises(IndicatorError, match="parameter"):
        parse_indicator("ema:10:20")


def test_defaults_are_used_when_no_parameters_given() -> None:
    assert parse_indicator("rsi").name == "rsi_14"
    assert parse_indicator("bollinger").name == "bollinger_20_2"


def test_indicator_name_includes_parameters() -> None:
    assert parse_indicator("ema:50").name == "ema_50"
    assert parse_indicator("macd:12:26:9").name == "macd_12_26_9"


def test_float_parameters_are_accepted_for_float_defaults() -> None:
    assert parse_indicator("bollinger:20:2.5").params == (20, 2.5)
    assert parse_indicator("supertrend:10:3.0").params == (10, 3.0)
    assert parse_indicator("bollinger:20:2.5").name == "bollinger_20_2.5"


# -- FR-4 additions ---------------------------------------------------------


def test_wma_reference_values() -> None:
    result = compute_indicators(frame([1, 2, 3, 4]), ["wma:3"])
    # weights 1,2,3 over the last three values
    assert result["wma_3"] == [None, None, pytest.approx(14 / 6), pytest.approx(20 / 6)]


def test_stochastic_is_fifty_for_a_symmetric_range() -> None:
    closes = [100.0] * 20
    highs = [101.0] * 20
    lows = [99.0] * 20
    result = compute_indicators(frame(closes, highs=highs, lows=lows), ["stochastic:14:3"])
    assert result["stochastic_14_3"]["k"][-1] == pytest.approx(50.0)
    assert result["stochastic_14_3"]["d"][-1] == pytest.approx(50.0)


def test_stochastic_is_hundred_at_the_top_of_the_range() -> None:
    closes = [float(value) for value in range(20, 40)]
    highs = [value + 1 for value in closes]
    lows = [value - 1 for value in closes]
    result = compute_indicators(frame(closes, highs=highs, lows=lows), ["stochastic:14:3"])
    assert result["stochastic_14_3"]["k"][-1] == pytest.approx(100 * 14 / 15)
    # a fresh high with a flat prior range pushes %K up
    closes2 = [10.0] * 19 + [50.0]
    highs2 = [value + 1 for value in closes2]
    lows2 = [value - 1 for value in closes2]
    result2 = compute_indicators(frame(closes2, highs=highs2, lows=lows2), ["stochastic:14:3"])
    assert result2["stochastic_14_3"]["k"][-1] > 90.0


def test_adx_reports_a_strong_uptrend() -> None:
    closes = [100.0 + value for value in range(60)]
    highs = [value + 1 for value in closes]
    lows = [value - 1 for value in closes]
    result = compute_indicators(frame(closes, highs=highs, lows=lows), ["adx:14"])
    bands = result["adx_14"]
    assert bands["plus_di"][-1] > bands["minus_di"][-1]
    assert bands["adx"][-1] > 80.0


def test_obv_accumulates_signed_volume() -> None:
    closes = [float(value) for value in range(1, 11)]
    result = compute_indicators(frame(closes), ["obv"])
    # nine rising closes, one unit or volume each
    assert result["obv"][0] == 0.0
    assert result["obv"][-1] == pytest.approx(9.0)


def test_obv_is_none_without_volume() -> None:
    closes = [float(value) for value in range(1, 11)]
    data = frame(closes)
    data = data.with_columns(pl.lit(None, dtype=pl.Float64).alias("volume"))
    result = compute_indicators(data, ["obv"])
    assert result["obv"] == [None] * 10


def test_vwap_equals_price_for_a_constant_series() -> None:
    closes = [50.0] * 10
    highs = [51.0] * 10
    lows = [49.0] * 10
    data = frame(closes, highs=highs, lows=lows).with_columns(
        pl.Series("ts", [datetime(2026, 1, 1, hour, tzinfo=UTC) for hour in range(10)])
    )
    result = compute_indicators(data, ["vwap"])
    assert result["vwap"][-1] == pytest.approx(50.0)


def test_donchian_channel_tracks_the_range() -> None:
    closes = [float(value) for value in range(1, 31)]
    highs = [value + 1 for value in closes]
    lows = [value - 1 for value in closes]
    result = compute_indicators(frame(closes, highs=highs, lows=lows), ["donchian:20"])
    channel = result["donchian_20"]
    assert channel["upper"][-1] == pytest.approx(highs[-1])
    assert channel["lower"][-1] == pytest.approx(lows[-20])
    assert channel["middle"][-1] == pytest.approx((highs[-1] + lows[-20]) / 2)


def test_ichimoku_lines_are_shifted_forward() -> None:
    closes = [float(value) for value in range(1, 101)]
    highs = [value + 0.5 for value in closes]
    lows = [value - 0.5 for value in closes]
    result = compute_indicators(frame(closes, highs=highs, lows=lows), ["ichimoku:9:26:52"])
    lines = result["ichimoku_9_26_52"]
    assert set(lines) == {"tenkan", "kijun", "senkou_a", "senkou_b", "chikou"}
    # senkou_a needs tenkan+kijun (26 bars) and is then shifted by 26
    assert lines["senkou_a"][:51] == [None] * 51
    assert lines["senkou_a"][51] is not None
    assert lines["chikou"][-1] is None  # shifted backwards


def test_supertrend_follows_an_uptrend() -> None:
    closes = [100.0 + value for value in range(80)]
    highs = [value + 1 for value in closes]
    lows = [value - 1 for value in closes]
    result = compute_indicators(frame(closes, highs=highs, lows=lows), ["supertrend:10:3"])
    bands = result["supertrend_10_3"]
    assert bands["direction"][-1] == 1.0
    assert bands["supertrend"][-1] < closes[-1]


def test_all_fr4_indicators_can_be_computed_together() -> None:
    closes = [100.0 + value * 0.5 for value in range(120)]
    highs = [value + 1 for value in closes]
    lows = [value - 1 for value in closes]
    data = frame(closes, highs=highs, lows=lows)
    result = compute_indicators(
        data,
        [
            "sma:20",
            "ema:20",
            "wma:20",
            "rsi:14",
            "atr:14",
            "macd:12:26:9",
            "bollinger:20:2",
            "stochastic:14:3",
            "adx:14",
            "obv",
            "vwap",
            "donchian:20",
            "ichimoku:9:26:52",
            "supertrend:10:3",
        ],
    )
    assert len(result) == 14
