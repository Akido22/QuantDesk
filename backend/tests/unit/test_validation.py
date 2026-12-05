from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.data.validation import count_intraday_gaps, count_time_gaps, validate_bars
from app.models.market import RawBar, Timeframe

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def bar(
    ts: datetime,
    *,
    open_: float = 100.0,
    high: float = 101.0,
    low: float = 99.0,
    close: float = 100.5,
    volume: float | None = 10.0,
) -> RawBar:
    return RawBar(ts=ts, open=open_, high=high, low=low, close=close, volume=volume, is_closed=True)


def test_clean_bars_are_sorted_and_kept() -> None:
    first = bar(NOW - timedelta(hours=2))
    second = bar(NOW - timedelta(hours=1))
    report = validate_bars([second, first], timeframe=Timeframe.H1, now=NOW)
    assert [item.ts for item in report.bars] == [first.ts, second.ts]
    assert report.dropped == 0
    assert report.duplicates == 0


def test_duplicate_timestamp_keeps_the_last_value() -> None:
    moment = NOW - timedelta(hours=1)
    first = bar(moment, open_=1.0, high=2.0, low=0.5, close=1.0)
    second = bar(moment, open_=2.0, high=3.0, low=1.5, close=2.0)
    report = validate_bars([first, second], timeframe=Timeframe.H1, now=NOW)
    assert len(report.bars) == 1
    assert report.bars[0].close == 2.0
    assert report.duplicates == 1


@pytest.mark.parametrize(
    "broken",
    [
        bar(NOW - timedelta(hours=1), open_=0.0),
        bar(NOW - timedelta(hours=1), close=-5.0),
        bar(NOW - timedelta(hours=1), high=90.0, low=95.0),
        bar(NOW - timedelta(hours=1), high=100.2, close=101.0),
    ],
)
def test_invalid_bars_are_dropped(broken: RawBar) -> None:
    report = validate_bars([broken], timeframe=Timeframe.H1, now=NOW)
    assert report.bars == []
    assert report.dropped == 1


def test_future_bars_are_dropped() -> None:
    report = validate_bars([bar(NOW + timedelta(days=2))], timeframe=Timeframe.H1, now=NOW)
    assert report.bars == []
    assert report.dropped == 1


def test_naive_timestamps_are_dropped() -> None:
    naive = RawBar(
        ts=datetime(2026, 1, 1, 0, 0),  # noqa: DTZ001 - the point of the test
        open=1.0,
        high=2.0,
        low=0.5,
        close=1.5,
        volume=1.0,
        is_closed=True,
    )
    report = validate_bars([naive], timeframe=Timeframe.H1, now=NOW)
    assert report.bars == []


def test_negative_or_non_finite_volume_becomes_none() -> None:
    report = validate_bars(
        [
            bar(NOW - timedelta(hours=2), volume=-5.0),
            bar(NOW - timedelta(hours=1), volume=None),
        ],
        timeframe=Timeframe.H1,
        now=NOW,
    )
    assert [item.volume for item in report.bars] == [None, None]


def test_unfinished_bar_is_flagged() -> None:
    current = bar(NOW - timedelta(minutes=10))
    report = validate_bars([current], timeframe=Timeframe.H1, now=NOW)
    assert report.bars[0].is_closed is False
    assert report.open_bars == 1


def test_gaps_inside_a_day_are_counted() -> None:
    start = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    timestamps = [start, start + timedelta(hours=1), start + timedelta(hours=4)]
    assert count_time_gaps(timestamps, Timeframe.H1) == 2


def test_night_gap_is_not_missing_data() -> None:
    day_one = datetime(2026, 6, 1, 18, 0, tzinfo=UTC)
    day_two = datetime(2026, 6, 2, 9, 0, tzinfo=UTC)
    assert count_time_gaps([day_one, day_two], Timeframe.H1) == 0


def test_weekend_is_not_missing_daily_data() -> None:
    friday = datetime(2026, 5, 29, 0, 0, tzinfo=UTC)
    monday = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
    assert count_time_gaps([friday, monday], Timeframe.D1) == 0


def test_weekday_hole_is_counted_for_daily_bars() -> None:
    monday = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
    thursday = datetime(2026, 6, 4, 0, 0, tzinfo=UTC)
    # Tuesday and Wednesday are missing.
    assert count_time_gaps([monday, thursday], Timeframe.D1) == 2


def test_count_intraday_gaps_wrapper() -> None:
    start = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    bars = [bar(start), bar(start + timedelta(hours=3))]
    assert count_intraday_gaps(bars, Timeframe.H1) == 2


def test_gap_counting_is_timezone_safe() -> None:
    """Timestamps may arrive in any offset; sessions are compared in UTC.

    These two bars look like a 5-hour hole on the same *local* (+07) day, but in
    UTC they are two different days, so nothing is missing.
    """
    tz7 = timezone(timedelta(hours=7))
    a = datetime(2026, 6, 1, 20, 0, tzinfo=UTC)  # 03:00 next day at UTC+7
    b = datetime(2026, 6, 2, 2, 0, tzinfo=UTC)  # 09:00 next day at UTC+7
    assert a.date() != b.date()
    assert count_time_gaps([a.astimezone(tz7), b.astimezone(tz7)], Timeframe.H1) == 0

    # Inside one UTC day the hole is counted, whatever offset the input had.
    c = datetime(2026, 6, 2, 10, 0, tzinfo=UTC)
    d = datetime(2026, 6, 2, 13, 0, tzinfo=UTC)
    assert count_time_gaps([c.astimezone(tz7), d.astimezone(tz7)], Timeframe.H1) == 2
