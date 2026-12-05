"""Instruments and their provider mappings (SPEC §10, FR-1.1)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy.engine import RowMapping

from app.repositories.base import BaseRepository

_INSTRUMENT_COLUMNS = (
    "id, symbol, asset_class, base_ccy, quote_ccy, tick_size, lot_size, supports_live, is_active"
)
_SOURCE_COLUMNS = (
    "instrument_id, provider, provider_symbol, priority, is_primary, history_from, capabilities"
)


@dataclass(frozen=True, slots=True)
class SourceRecord:
    provider: str
    provider_symbol: str
    priority: int
    is_primary: bool
    history_from: str | None
    capabilities: dict[str, Any]


@dataclass(frozen=True, slots=True)
class InstrumentRecord:
    id: int
    symbol: str
    asset_class: str
    base_ccy: str
    quote_ccy: str
    tick_size: float | None
    lot_size: float | None
    supports_live: bool
    is_active: bool
    sources: tuple[SourceRecord, ...]


class InstrumentRepository(BaseRepository):
    def list_active(self) -> list[InstrumentRecord]:
        with self.engine.connect() as connection:
            instruments = (
                connection.exec_driver_sql(
                    f"SELECT {_INSTRUMENT_COLUMNS} FROM instruments"
                    " WHERE is_active = 1 ORDER BY symbol"
                )
                .mappings()
                .all()
            )
            sources = (
                connection.exec_driver_sql(
                    f"SELECT {_SOURCE_COLUMNS} FROM instrument_sources"
                    " ORDER BY instrument_id, priority"
                )
                .mappings()
                .all()
            )
        grouped: dict[int, list[SourceRecord]] = {}
        for row in sources:
            grouped.setdefault(int(row["instrument_id"]), []).append(_to_source(row))
        return [_to_instrument(row, grouped.get(int(row["id"]), [])) for row in instruments]

    def get(self, instrument_id: int) -> InstrumentRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    f"SELECT {_INSTRUMENT_COLUMNS} FROM instruments WHERE id = ?",
                    (instrument_id,),
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                return None
            sources = (
                connection.exec_driver_sql(
                    f"SELECT {_SOURCE_COLUMNS} FROM instrument_sources"
                    " WHERE instrument_id = ? ORDER BY priority",
                    (instrument_id,),
                )
                .mappings()
                .all()
            )
        return _to_instrument(row, [_to_source(source) for source in sources])

    def get_by_symbol(self, symbol: str) -> InstrumentRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    f"SELECT {_INSTRUMENT_COLUMNS} FROM instruments WHERE symbol = ?",
                    (symbol,),
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            return None
        return self.get(int(row["id"]))

    # -- writes (universe discovery) ----------------------------------------

    def upsert_instrument(
        self,
        *,
        symbol: str,
        asset_class: str,
        base_ccy: str,
        quote_ccy: str,
        tick_size: float | None = None,
        lot_size: float | None = None,
        contract_size: float = 1.0,
        timezone: str = "UTC",
        trading_hours: str | None = None,
    ) -> int:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO instruments"
                " (tenant_id, symbol, asset_class, base_ccy, quote_ccy, tick_size, lot_size,"
                "  contract_size, trading_hours, timezone, supports_live, is_active)"
                " VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1)"
                " ON CONFLICT(tenant_id, symbol) DO UPDATE SET"
                "  asset_class = excluded.asset_class,"
                "  base_ccy = excluded.base_ccy,"
                "  quote_ccy = excluded.quote_ccy,"
                "  tick_size = excluded.tick_size,"
                "  lot_size = excluded.lot_size,"
                "  contract_size = excluded.contract_size,"
                "  trading_hours = excluded.trading_hours,"
                "  timezone = excluded.timezone,"
                "  is_active = 1",
                (
                    symbol,
                    asset_class,
                    base_ccy,
                    quote_ccy,
                    tick_size,
                    lot_size,
                    contract_size,
                    trading_hours,
                    timezone,
                ),
            )
            instrument_id: object = connection.exec_driver_sql(
                "SELECT id FROM instruments WHERE tenant_id = 1 AND symbol = ?", (symbol,)
            ).scalar_one()
        return int(cast(int, instrument_id))

    def upsert_source(
        self,
        *,
        instrument_id: int,
        provider: str,
        provider_symbol: str,
        priority: int,
        is_primary: bool,
        history_from: str | None,
        capabilities: dict[str, Any],
    ) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO instrument_sources"
                " (instrument_id, provider, provider_symbol, priority, is_primary,"
                "  history_from, capabilities)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(instrument_id, provider) DO UPDATE SET"
                "  provider_symbol = excluded.provider_symbol,"
                "  priority = excluded.priority,"
                "  is_primary = excluded.is_primary,"
                "  history_from = excluded.history_from,"
                "  capabilities = excluded.capabilities",
                (
                    instrument_id,
                    provider,
                    provider_symbol,
                    priority,
                    int(is_primary),
                    history_from,
                    json.dumps(capabilities, ensure_ascii=False),
                ),
            )


def _to_instrument(row: RowMapping, sources: list[SourceRecord]) -> InstrumentRecord:
    tick_size = row["tick_size"]
    lot_size = row["lot_size"]
    return InstrumentRecord(
        id=int(row["id"]),
        symbol=str(row["symbol"]),
        asset_class=str(row["asset_class"]),
        base_ccy=str(row["base_ccy"]),
        quote_ccy=str(row["quote_ccy"]),
        tick_size=float(tick_size) if tick_size is not None else None,
        lot_size=float(lot_size) if lot_size is not None else None,
        supports_live=bool(row["supports_live"]),
        is_active=bool(row["is_active"]),
        sources=tuple(sources),
    )


def _to_source(row: RowMapping) -> SourceRecord:
    raw_capabilities = row["capabilities"]
    capabilities: dict[str, Any] = {}
    if isinstance(raw_capabilities, str) and raw_capabilities:
        try:
            parsed = json.loads(raw_capabilities)
        except json.JSONDecodeError:
            parsed = {}
        if isinstance(parsed, dict):
            capabilities = cast(dict[str, Any], parsed)
    history_from = row["history_from"]
    return SourceRecord(
        provider=str(row["provider"]),
        provider_symbol=str(row["provider_symbol"]),
        priority=int(row["priority"]),
        is_primary=bool(row["is_primary"]),
        history_from=str(history_from) if history_from is not None else None,
        capabilities=capabilities,
    )
