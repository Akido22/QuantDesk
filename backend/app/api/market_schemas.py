"""HTTP schemas for market data (SPEC FR-1..FR-3)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.market import Timeframe
from app.services.market_data import BarsPayload, InstrumentOverview, SyncResult
from app.services.provider_selection import timeframes_of


class CapabilitiesOut(BaseModel):
    timeframes: list[str]
    realtime: bool
    delayed: bool
    trade: bool
    history_from: dict[str, str] = Field(default_factory=dict)


class SourceOut(BaseModel):
    provider: str
    provider_symbol: str
    priority: int
    is_primary: bool
    history_from: str | None
    capabilities: CapabilitiesOut
    implemented: bool


class ProviderOut(BaseModel):
    id: str
    kind: str
    enabled: bool
    implemented: bool
    timeframes: list[str]
    realtime: bool
    delayed: bool
    trade: bool


class DepthOut(BaseModel):
    bars: int
    first_ts: datetime | None
    last_ts: datetime | None
    sources: int


class IngestOut(BaseModel):
    provider: str
    status: str
    rows_written: int
    started_at: str | None
    finished_at: str | None


class InstrumentOut(BaseModel):
    id: int
    symbol: str
    asset_class: str
    base_ccy: str
    quote_ccy: str
    supports_live: bool
    timeframes: list[str]
    sources: list[SourceOut]
    depth: DepthOut
    missing_percent: float
    source: str | None
    is_delayed: bool
    volume_unit: str | None
    last_ingest: IngestOut | None

    @classmethod
    def from_overview(cls, overview: InstrumentOverview, *, implemented: set[str]) -> InstrumentOut:
        instrument = overview.instrument
        sources = [
            SourceOut(
                provider=source.provider,
                provider_symbol=source.provider_symbol,
                priority=source.priority,
                is_primary=source.is_primary,
                history_from=source.history_from,
                capabilities=CapabilitiesOut(
                    timeframes=[item.value for item in source.capabilities.timeframes],
                    realtime=source.capabilities.realtime,
                    delayed=source.capabilities.delayed,
                    trade=source.capabilities.trade,
                    history_from=source.capabilities.history_from or {},
                ),
                implemented=source.provider in implemented,
            )
            for source in instrument.sources
        ]
        last_ingest = None
        if overview.last_ingest is not None:
            last_ingest = IngestOut(
                provider=overview.last_ingest.provider,
                status=overview.last_ingest.status,
                rows_written=overview.last_ingest.rows_written,
                started_at=overview.last_ingest.started_at,
                finished_at=overview.last_ingest.finished_at,
            )
        return cls(
            id=instrument.id,
            symbol=instrument.symbol,
            asset_class=instrument.asset_class,
            base_ccy=instrument.base_ccy,
            quote_ccy=instrument.quote_ccy,
            supports_live=instrument.supports_live,
            timeframes=[item.value for item in overview.timeframes],
            sources=sources,
            depth=DepthOut(
                bars=overview.depth.bars,
                first_ts=overview.depth.first_ts,
                last_ts=overview.depth.last_ts,
                sources=overview.depth.sources,
            ),
            missing_percent=overview.missing_percent,
            source=overview.source,
            is_delayed=overview.is_delayed,
            volume_unit=overview.volume_unit,
            last_ingest=last_ingest,
        )


class BarOut(BaseModel):
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    is_closed: bool


class BarsOut(BaseModel):
    instrument_id: int
    symbol: str
    timeframe: Timeframe
    source: str | None
    is_delayed: bool
    volume_unit: str | None
    depth: DepthOut
    missing_percent: float
    bars: list[BarOut]
    indicators: dict[str, Any]

    @classmethod
    def from_payload(cls, payload: BarsPayload) -> BarsOut:
        frame = payload.frame
        bars: list[BarOut] = []
        if not frame.is_empty():
            for row in frame.iter_rows(named=True):
                bars.append(
                    BarOut(
                        ts=row["ts"],
                        open=float(row["open"]),
                        high=float(row["high"]),
                        low=float(row["low"]),
                        close=float(row["close"]),
                        volume=None if row["volume"] is None else float(row["volume"]),
                        is_closed=bool(row["is_closed"]),
                    )
                )
        return cls(
            instrument_id=payload.instrument.id,
            symbol=payload.instrument.symbol,
            timeframe=payload.timeframe,
            source=payload.source,
            is_delayed=payload.is_delayed,
            volume_unit=payload.volume_unit,
            depth=DepthOut(
                bars=payload.depth.bars,
                first_ts=payload.depth.first_ts,
                last_ts=payload.depth.last_ts,
                sources=payload.depth.sources,
            ),
            missing_percent=payload.missing_percent,
            bars=bars,
            indicators=payload.indicators,
        )


class SyncRequest(BaseModel):
    timeframe: Timeframe = Timeframe.H1
    days: int | None = Field(default=None, ge=1, le=3650)
    limit: int | None = Field(default=None, ge=1, le=5000)


class SyncOut(BaseModel):
    instrument_id: int
    symbol: str
    timeframe: Timeframe
    provider: str
    status: str
    fallback: bool
    rows_written: int
    first_ts: datetime | None
    last_ts: datetime | None
    conflicts: int
    max_conflict_pct: float
    source: str

    @classmethod
    def from_result(cls, result: SyncResult) -> SyncOut:
        return cls(
            instrument_id=result.instrument.id,
            symbol=result.instrument.symbol,
            timeframe=result.timeframe,
            provider=result.provider,
            status=result.status,
            fallback=result.fallback,
            rows_written=result.rows_written,
            first_ts=result.first_ts,
            last_ts=result.last_ts,
            conflicts=result.conflicts,
            max_conflict_pct=result.max_conflict_pct,
            source=result.source,
        )


class StorageOut(BaseModel):
    bronze_bytes: int
    silver_bytes: int


__all__ = [
    "BarsOut",
    "CapabilitiesOut",
    "DepthOut",
    "InstrumentOut",
    "ProviderOut",
    "SourceOut",
    "StorageOut",
    "SyncOut",
    "SyncRequest",
    "timeframes_of",
]
