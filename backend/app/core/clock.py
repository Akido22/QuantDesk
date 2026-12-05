"""UTC clock helpers. All stored and API times are UTC (SPEC §6, FR-1)."""

from __future__ import annotations

from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)


def to_iso(moment: datetime) -> str:
    """Serialise to ISO-8601 with an explicit UTC offset."""
    if moment.tzinfo is None:
        msg = "naive datetime: QuantDesk stores aware UTC timestamps only"
        raise ValueError(msg)
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def utc_now_iso() -> str:
    return to_iso(utc_now())


def parse_iso(value: str) -> datetime:
    """Parse a stored timestamp; naive input is rejected, not guessed."""
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        msg = f"timestamp without timezone: {value!r}"
        raise ValueError(msg)
    return moment.astimezone(UTC)
