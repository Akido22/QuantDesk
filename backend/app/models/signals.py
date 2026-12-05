"""Signal domain model (SPEC FR-4).

A signal is a proposal, never an order: it carries the side, entry hint, stop,
take, confidence and the human-readable reasons that produced it. Delivery modes
(`alert` / `manual` / `auto`) live on the strategy row in M2.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.models.market import Timeframe
from sdk.signals import SignalSide, StrategySignal

__all__ = [
    "ScreenerOutcome",
    "SignalRecord",
    "SignalSide",
    "SignalStatus",
    "StrategyRecord",
    "StrategySignal",
]


class SignalStatus(StrEnum):
    NEW = "new"
    ACKNOWLEDGED = "acknowledged"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class SignalRecord:
    """A persisted signal joined with its strategy and instrument."""

    id: int
    strategy_id: int
    strategy_key: str
    strategy_name: str
    instrument_id: int
    symbol: str
    timeframe: Timeframe
    side: SignalSide
    entry: float | None
    stop: float | None
    take: float | None
    confidence: float
    reasons: tuple[str, ...]
    status: str
    created_at: str
    expires_at: str | None


@dataclass(frozen=True, slots=True)
class StrategyRecord:
    id: int
    name: str
    key: str
    params: dict[str, Any]
    mode: str
    status: str


@dataclass(frozen=True, slots=True)
class ScreenerOutcome:
    timeframe: Timeframe
    instruments_scanned: int
    strategies_run: int
    signals_created: int
    signals_skipped: int
    errors: int
    duration_ms: float
    notifications_sent: int
    notification_channel: str
    signals: tuple[SignalRecord, ...] = field(default_factory=tuple)
