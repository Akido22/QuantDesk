from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl

from sdk.indicator_catalog import indicator_catalog, indicator_meta
from sdk.indicators import compute_indicators


def _frame(count: int = 120) -> pl.DataFrame:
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


def test_catalog_has_macd_and_alligator_with_conditions() -> None:
    kinds = {item.kind for item in indicator_catalog()}
    assert {"macd", "alligator", "rsi", "ema"} <= kinds
    alligator = indicator_meta("alligator")
    assert alligator is not None
    assert alligator.conditions == ("bullish", "bearish")
    assert [param.default for param in alligator.params] == [13, 8, 5]


def test_alligator_is_shifted_and_warmup_is_none() -> None:
    frame = _frame()
    result = compute_indicators(frame, ["alligator:3:2:1"])["alligator_3_2_1"]
    assert set(result) == {"jaw", "teeth", "lips"}
    jaw, teeth, lips = result["jaw"], result["teeth"], result["lips"]
    assert jaw[8] is None
    assert jaw[8 + 3 - 1] is not None
    assert teeth[5 + 2 - 1] is not None
    assert lips[3 + 1 - 1] is not None
    # Monotonic prices: the fastest line is above the slowest once warmed up.
    assert lips[-1] > teeth[-1] > jaw[-1]
