from __future__ import annotations

import pytest

from app.models.market import Timeframe


def test_enum_values_match_the_spec() -> None:
    assert [timeframe.value for timeframe in Timeframe] == [
        "1m",
        "5m",
        "15m",
        "30m",
        "1h",
        "4h",
        "1d",
        "1w",
        "1M",
    ]


def test_fixed_durations() -> None:
    assert Timeframe.M1.seconds == 60
    assert Timeframe.M15.seconds == 900
    assert Timeframe.H4.seconds == 14_400
    assert Timeframe.D1.seconds == 86_400
    assert Timeframe.W1.seconds == 604_800


def test_calendar_month_has_no_fixed_seconds() -> None:
    with pytest.raises(ValueError, match="calendar month"):
        _ = Timeframe.MN1.seconds


def test_calendar_month_still_has_a_duration_and_sort_key() -> None:
    assert Timeframe.MN1.duration == 28 * 24 * 60 * 60
    assert Timeframe.MN1.sort_key > Timeframe.W1.sort_key
    frames = sorted(
        {Timeframe.MN1, Timeframe.M1, Timeframe.H4, Timeframe.D1}, key=lambda item: item.sort_key
    )
    assert frames == [Timeframe.M1, Timeframe.H4, Timeframe.D1, Timeframe.MN1]


@pytest.mark.parametrize(
    ("frame", "base"),
    [
        (Timeframe.M5, Timeframe.M1),
        (Timeframe.M15, Timeframe.M1),
        (Timeframe.M30, Timeframe.M1),
        (Timeframe.H4, Timeframe.H1),
        (Timeframe.W1, Timeframe.D1),
        (Timeframe.MN1, Timeframe.D1),
        (Timeframe.M1, None),
        (Timeframe.H1, None),
        (Timeframe.D1, None),
    ],
)
def test_aggregation_base(frame: Timeframe, base: Timeframe | None) -> None:
    assert frame.aggregation_base is base


def test_intraday_flag() -> None:
    assert Timeframe.M5.is_intraday
    assert Timeframe.H4.is_intraday
    assert not Timeframe.D1.is_intraday
    assert not Timeframe.W1.is_intraday
