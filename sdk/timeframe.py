"""Timeframe vocabulary shared by the app and the strategy SDK.

Lives in `sdk` because strategies and indicators are part of the public SDK and
must not import the backend (ADR-006). `app.models.market` re-exports it, so the
rest of the code keeps importing `Timeframe` from the domain model.
"""

from __future__ import annotations

from enum import StrEnum

_TIMEFRAME_SECONDS: dict[str, int] = {
    "1m": 60,
    "5m": 5 * 60,
    "15m": 15 * 60,
    "30m": 30 * 60,
    "1h": 60 * 60,
    "4h": 4 * 60 * 60,
    "1d": 24 * 60 * 60,
    "1w": 7 * 24 * 60 * 60,
}


class Timeframe(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"
    W1 = "1w"
    MN1 = "1M"

    @property
    def seconds(self) -> int:
        """Bucket size for every timeframe except calendar months."""
        seconds = _TIMEFRAME_SECONDS.get(self.value)
        if seconds is None:
            msg = f"{self.value} has no fixed duration (calendar month)"
            raise ValueError(msg)
        return seconds

    @property
    def duration(self) -> int:
        """Approximate duration for validation and gap counting (calendar month = 28d)."""
        if self is Timeframe.MN1:
            return 28 * 24 * 60 * 60
        return self.seconds

    @property
    def sort_key(self) -> int:
        """Ordering key that works for calendar months too."""
        return 1_000_000_000 if self is Timeframe.MN1 else self.seconds

    @property
    def is_intraday(self) -> bool:
        return self in (
            Timeframe.M1,
            Timeframe.M5,
            Timeframe.M15,
            Timeframe.M30,
            Timeframe.H1,
            Timeframe.H4,
        )

    @property
    def aggregation_base(self) -> Timeframe | None:
        """Timeframe this one is derived from, or None when requested directly.

        SPEC FR-2: intraday frames below 1h are built from 1m, 4h from 1h,
        1w/1M from 1d — never by re-requesting the provider.
        """
        match self:
            case Timeframe.M5 | Timeframe.M15 | Timeframe.M30:
                return Timeframe.M1
            case Timeframe.H4:
                return Timeframe.H1
            case Timeframe.W1 | Timeframe.MN1:
                return Timeframe.D1
            case _:
                return None
