"""HTTP schemas for strategies, signals and the screener (SPEC FR-4, FR-12)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.market import Timeframe
from app.models.signals import ScreenerOutcome, SignalRecord


class StrategyOut(BaseModel):
    id: int
    key: str
    name: str
    description: str
    timeframe: Timeframe
    params: dict[str, float | int]
    mode: str
    status: str


class SignalOut(BaseModel):
    id: int
    strategy_id: int
    strategy_key: str
    strategy_name: str
    instrument_id: int
    symbol: str
    timeframe: Timeframe
    side: str
    entry: float | None
    stop: float | None
    take: float | None
    confidence: float
    reasons: list[str]
    status: str
    created_at: datetime
    expires_at: datetime | None

    @classmethod
    def from_record(cls, record: SignalRecord) -> SignalOut:
        return cls(
            id=record.id,
            strategy_id=record.strategy_id,
            strategy_key=record.strategy_key,
            strategy_name=record.strategy_name,
            instrument_id=record.instrument_id,
            symbol=record.symbol,
            timeframe=record.timeframe,
            side=record.side.value,
            entry=record.entry,
            stop=record.stop,
            take=record.take,
            confidence=record.confidence,
            reasons=list(record.reasons),
            status=record.status,
            created_at=datetime.fromisoformat(record.created_at),
            expires_at=None
            if record.expires_at is None
            else datetime.fromisoformat(record.expires_at),
        )


class ScreenerRequest(BaseModel):
    timeframe: Timeframe = Timeframe.H1
    strategies: list[str] | None = Field(
        default=None, description="Strategy keys; omitted means every active strategy"
    )
    instrument_ids: list[int] | None = Field(
        default=None, description="Restrict the pass to these instruments"
    )


class ScreenerOut(BaseModel):
    timeframe: Timeframe
    instruments_scanned: int
    strategies_run: int
    signals_created: int
    signals_skipped: int
    errors: int
    duration_ms: float
    notifications_sent: int
    notification_channel: str
    signals: list[SignalOut]

    @classmethod
    def from_outcome(cls, outcome: ScreenerOutcome) -> ScreenerOut:
        return cls(
            timeframe=outcome.timeframe,
            instruments_scanned=outcome.instruments_scanned,
            strategies_run=outcome.strategies_run,
            signals_created=outcome.signals_created,
            signals_skipped=outcome.signals_skipped,
            errors=outcome.errors,
            duration_ms=outcome.duration_ms,
            notifications_sent=outcome.notifications_sent,
            notification_channel=outcome.notification_channel,
            signals=[SignalOut.from_record(record) for record in outcome.signals],
        )


class NotificationStatusOut(BaseModel):
    channel: str
    channels: list[str]
    telegram_enabled: bool
    telegram_configured: bool


__all__ = [
    "NotificationStatusOut",
    "ScreenerOut",
    "ScreenerRequest",
    "SignalOut",
    "StrategyOut",
]
