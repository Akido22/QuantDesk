"""Provider selection: profile -> per-instrument override -> fallback chain (FR-1.1).

The database holds the per-instrument override (`instrument_sources`) and its
capability matrix; the asset-class profile from SPEC FR-1.1 is the seed that
created those rows. The runtime chain is therefore exactly what the UI shows.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.data.providers.registry import ProviderRegistry
from app.models.market import InstrumentRef, ProviderCapabilities, SourceSpec, Timeframe
from app.repositories.instruments import InstrumentRecord, SourceRecord


def parse_capabilities(source: SourceRecord) -> ProviderCapabilities:
    raw = source.capabilities
    timeframes: list[Timeframe] = []
    for value in raw.get("timeframes", []):
        try:
            timeframes.append(Timeframe(str(value)))
        except ValueError:
            continue
    history_from = raw.get("history_from")
    return ProviderCapabilities(
        timeframes=tuple(timeframes),
        realtime=bool(raw.get("realtime", False)),
        delayed=bool(raw.get("delayed", False)),
        trade=bool(raw.get("trade", False)),
        history_from={
            str(key): str(value)
            for key, value in history_from.items()
            if isinstance(history_from, dict)
        }
        if isinstance(history_from, dict)
        else {},
    )


def to_source_spec(source: SourceRecord) -> SourceSpec:
    return SourceSpec(
        provider=source.provider,
        provider_symbol=source.provider_symbol,
        priority=source.priority,
        is_primary=source.is_primary,
        history_from=source.history_from,
        capabilities=parse_capabilities(source),
    )


def to_instrument_ref(record: InstrumentRecord) -> InstrumentRef:
    return InstrumentRef(
        id=record.id,
        symbol=record.symbol,
        asset_class=record.asset_class,
        base_ccy=record.base_ccy,
        quote_ccy=record.quote_ccy,
        tick_size=record.tick_size,
        lot_size=record.lot_size,
        supports_live=record.supports_live,
        is_active=record.is_active,
        sources=tuple(to_source_spec(source) for source in record.sources),
    )


def resolve_chain(instrument: InstrumentRef, registry: ProviderRegistry) -> list[SourceSpec]:
    """Ordered sources that this process can actually call.

    Declared-but-not-implemented providers (`oanda`, `bybit`, `ccxt`) are skipped
    rather than failing the whole chain; the UI still lists them from the database.
    """
    ordered = sorted(
        instrument.sources, key=lambda source: (not source.is_primary, source.priority)
    )
    return [source for source in ordered if registry.is_implemented(source.provider)]


def timeframes_of(chain: Sequence[SourceSpec]) -> list[Timeframe]:
    seen: dict[str, Timeframe] = {}
    for source in chain:
        for timeframe in source.capabilities.timeframes:
            seen[timeframe.value] = timeframe
    return sorted(seen.values(), key=lambda item: item.sort_key)
