from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core.clock import parse_iso, to_iso, utc_now, utc_now_iso


def test_utc_now_is_aware() -> None:
    assert utc_now().tzinfo is not None


def test_to_iso_uses_utc_and_seconds() -> None:
    moment = datetime(2026, 3, 1, 12, 30, 15, 999999, tzinfo=UTC)
    assert to_iso(moment) == "2026-03-01T12:30:15+00:00"


def test_to_iso_converts_other_timezones_to_utc() -> None:
    local = timezone(timedelta(hours=7))
    moment = datetime(2026, 3, 1, 19, 30, tzinfo=local)
    assert to_iso(moment) == "2026-03-01T12:30:00+00:00"


def test_to_iso_rejects_naive_datetimes() -> None:
    naive = datetime(2026, 3, 1, 12, 0)  # noqa: DTZ001 - naive is the point of the test
    with pytest.raises(ValueError, match="naive"):
        to_iso(naive)


def test_parse_iso_roundtrip() -> None:
    text = utc_now_iso()
    assert to_iso(parse_iso(text)) == text


def test_parse_iso_rejects_naive() -> None:
    with pytest.raises(ValueError, match="timezone"):
        parse_iso("2026-03-01T12:00:00")
