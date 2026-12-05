from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.data.aggregation import AggregationError, aggregate_bars
from app.models.market import Bar, Timeframe

START = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def make_bar(
    minute: int,
    *,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float | None = 10.0,
    timeframe: Timeframe = Timeframe.M1,
) -> Bar:
    return Bar(
        instrument_id=7,
        ts=START + timedelta(seconds=timeframe.seconds * minute),
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=volume,
        is_closed=True,
    )


def test_five_one_minute_bars_become_one() -> None:
    bars = [
        make_bar(0, open_=100, high=102, low=99, close=101, volume=1.0),
        make_bar(1, open_=101, high=105, low=100, close=104, volume=2.0),
        make_bar(2, open_=104, high=104.5, low=98, close=99, volume=3.0),
        make_bar(3, open_=99, high=100, low=97, close=98, volume=4.0),
        make_bar(4, open_=98, high=99, low=96, close=97, volume=5.0),
    ]
    aggregated = aggregate_bars(bars, source=Timeframe.M1, target=Timeframe.M5)

    assert len(aggregated) == 1
    candle = aggregated[0]
    assert candle.ts == START
    assert candle.open == 100
    assert candle.high == 105
    assert candle.low == 96
    assert candle.close == 97
    assert candle.volume == 15.0
    assert candle.instrument_id == 7


def test_buckets_are_aligned_to_the_target_frame() -> None:
    bars = [
        make_bar(index, open_=index, high=index + 1, low=index - 1, close=index)
        for index in range(10)
    ]
    aggregated = aggregate_bars(bars, source=Timeframe.M1, target=Timeframe.M5)
    assert [candle.ts for candle in aggregated] == [START, START + timedelta(minutes=5)]
    assert [candle.open for candle in aggregated] == [0, 5]
    assert [candle.close for candle in aggregated] == [4, 9]


def test_missing_volume_stays_missing() -> None:
    bars = [
        make_bar(0, open_=1, high=2, low=0, close=1, volume=None),
        make_bar(1, open_=1, high=2, low=0, close=1, volume=5.0),
    ]
    aggregated = aggregate_bars(bars, source=Timeframe.M1, target=Timeframe.M5)
    assert aggregated[0].volume is None


def test_partial_buckets_are_kept() -> None:
    bars = [make_bar(index, open_=1, high=2, low=0, close=1) for index in range(7)]
    aggregated = aggregate_bars(bars, source=Timeframe.M1, target=Timeframe.M5)
    assert len(aggregated) == 2
    assert len([bar for bar in bars if bar.ts < START + timedelta(minutes=5)]) == 5


def test_last_bar_closed_state_is_propagated() -> None:
    bars = [
        make_bar(0, open_=1, high=2, low=0, close=1),
        Bar(
            instrument_id=7,
            ts=START + timedelta(minutes=1),
            open=1,
            high=2,
            low=0,
            close=1,
            volume=1.0,
            is_closed=False,
        ),
    ]
    aggregated = aggregate_bars(bars, source=Timeframe.M1, target=Timeframe.H1)
    assert aggregated[0].is_closed is False


def test_hour_to_four_hours() -> None:
    bars = [
        Bar(
            instrument_id=1,
            ts=START + timedelta(hours=hour),
            open=100 + hour,
            high=101 + hour,
            low=99 + hour,
            close=100.5 + hour,
            volume=1000.0,
        )
        for hour in range(8)
    ]
    aggregated = aggregate_bars(bars, source=Timeframe.H1, target=Timeframe.H4)
    assert len(aggregated) == 2
    assert [candle.open for candle in aggregated] == [100, 104]
    assert [candle.high for candle in aggregated] == [104, 108]
    assert [candle.volume for candle in aggregated] == [4000.0, 4000.0]


def test_incompatible_pair_raises() -> None:
    with pytest.raises(AggregationError):
        aggregate_bars([], source=Timeframe.H1, target=Timeframe.M5)


def test_empty_input_returns_empty_list() -> None:
    assert aggregate_bars([], source=Timeframe.M1, target=Timeframe.M5) == []
