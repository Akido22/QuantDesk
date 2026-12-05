"""Validation of provider bars (SPEC FR-1, FR-2).

Rules from the spec: monotonic time, no duplicates, no `price <= 0`, no
`high < low`, unfinished candles are kept but flagged `is_closed=False`, and a
missing volume is a legal state (`None`), never zero.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise

from app.models.market import RawBar, Timeframe

#: A bar stamped further in the future than this is a provider bug.
FUTURE_TOLERANCE = timedelta(days=1)
#: Relative tolerance when checking high/low against open/close.
PRICE_EPSILON = 1e-9


@dataclass(frozen=True, slots=True)
class ValidationReport:
    bars: list[RawBar]
    received: int
    dropped: int
    duplicates: int
    open_bars: int


def validate_bars(
    raw: list[RawBar],
    *,
    timeframe: Timeframe,
    now: datetime | None = None,
) -> ValidationReport:
    """Return clean, sorted, de-duplicated bars plus counters for the log."""
    reference = now or datetime.now(UTC)
    horizon = reference + FUTURE_TOLERANCE
    seen: dict[datetime, RawBar] = {}
    dropped = 0
    duplicates = 0

    for bar in raw:
        if bar.ts.tzinfo is None:
            dropped += 1
            continue
        ts = bar.ts.astimezone(UTC)
        if ts > horizon:
            dropped += 1
            continue
        if not _is_valid_bar(bar):
            dropped += 1
            continue
        cleaned = RawBar(
            ts=ts,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=_clean_volume(bar.volume),
            is_closed=bar.is_closed and ts + timedelta(seconds=timeframe.duration) <= reference,
        )
        if ts in seen:
            duplicates += 1
        seen[ts] = cleaned

    ordered = [seen[ts] for ts in sorted(seen)]
    return ValidationReport(
        bars=ordered,
        received=len(raw),
        dropped=dropped,
        duplicates=duplicates,
        open_bars=sum(1 for bar in ordered if not bar.is_closed),
    )


def _is_valid_bar(bar: RawBar) -> bool:
    values = (bar.open, bar.high, bar.low, bar.close)
    if any(not math.isfinite(value) for value in values):
        return False
    if any(value <= 0 for value in values):
        return False
    if bar.high < bar.low:
        return False
    if bar.high + PRICE_EPSILON < max(bar.open, bar.close):
        return False
    return bar.low - PRICE_EPSILON <= min(bar.open, bar.close)


def _clean_volume(volume: float | None) -> float | None:
    if volume is None:
        return None
    if not math.isfinite(volume) or volume < 0:
        return None
    return volume


def count_intraday_gaps(bars: list[RawBar], timeframe: Timeframe) -> int:
    """Count missing bars inside a UTC day (nights/weekends are not gaps)."""
    return count_time_gaps([bar.ts for bar in bars], timeframe)


def count_time_gaps(timestamps: list[datetime], timeframe: Timeframe) -> int:
    """`% пропущенных баров` from FR-2.

    A session hole shows up as a step larger than 1.5 x timeframe between two
    bars of the same UTC day. For daily and higher frames every missing weekday
    between two bars is counted, so a weekend is never reported as missing data.
    """
    if len(timestamps) < 2:
        return 0
    moments = [stamp.astimezone(UTC) for stamp in timestamps]
    if timeframe.is_intraday:
        threshold = timedelta(seconds=timeframe.duration * 3 // 2)
        gaps = 0
        for previous, current in pairwise(moments):
            delta = current - previous
            if delta > threshold and previous.date() == current.date():
                gaps += max(0, int(delta.total_seconds()) // timeframe.duration - 1)
        return gaps

    gaps = 0
    for previous, current in pairwise(moments):
        cursor = previous.date() + timedelta(days=1)
        while cursor < current.date():
            if cursor.weekday() < 5:
                gaps += 1
            cursor += timedelta(days=1)
    return gaps
