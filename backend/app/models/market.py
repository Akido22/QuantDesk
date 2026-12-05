"""Market data domain model (SPEC FR-2).

All timestamps are timezone-aware UTC, both in storage and in the API; the
browser converts to the display timezone. Money-like values do not appear here:
prices are `float` by design (SPEC §9.8 keeps prices REAL and money in minor
units, and market data lives in Parquet where REAL is the storage contract).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sdk.timeframe import Timeframe as Timeframe


@dataclass(frozen=True, slots=True)
class RawBar:
    """A bar exactly as a provider returned it, before validation."""

    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    is_closed: bool


@dataclass(frozen=True, slots=True)
class Bar:
    """A validated bar of one instrument."""

    instrument_id: int
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None
    is_closed: bool = True


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """The capability matrix for a provider x instrument pair (FR-1.1)."""

    timeframes: tuple[Timeframe, ...]
    realtime: bool = False
    delayed: bool = False
    trade: bool = False
    history_from: dict[str, str] | None = None


@dataclass(frozen=True, slots=True)
class SourceSpec:
    provider: str
    provider_symbol: str
    priority: int
    is_primary: bool
    history_from: str | None
    capabilities: ProviderCapabilities


@dataclass(frozen=True, slots=True)
class InstrumentRef:
    id: int
    symbol: str
    asset_class: str
    base_ccy: str
    quote_ccy: str
    tick_size: float | None
    lot_size: float | None
    supports_live: bool
    is_active: bool
    sources: tuple[SourceSpec, ...]


ASSET_CLASS_DEFAULT_CHAIN: dict[str, tuple[str, ...]] = {
    # SPEC FR-1.1, level 1: default provider profile per asset class.
    "forex": ("mt5", "oanda", "yahoo"),
    "crypto": ("binance", "bybit", "ccxt"),
    "ru_stocks": ("moex_iss", "yahoo"),
    "us_stocks": ("yahoo", "polygon"),
    "index": ("yahoo", "mt5"),
    "cfd": ("mt5",),
    "metal": ("mt5",),
}
