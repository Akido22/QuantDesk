"""Market data service: ingest, silver rebuild, overviews, chart payloads.

Orchestration only — storage lives in `app.data`, SQL in `app.repositories`.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl

from app.core.clock import to_iso
from app.data.aggregation import AggregationError, aggregate_bars
from app.data.duckdb_query import BarQueryEngine, HistoryDepth
from app.data.parquet_store import ParquetStore, SilverBuild
from app.data.providers.base import ProviderError
from app.data.providers.registry import ProviderRegistry
from app.data.validation import count_time_gaps, validate_bars
from app.models.market import Bar, InstrumentRef, SourceSpec, Timeframe
from app.repositories.ingest_runs import IngestRunRecord, IngestRunRepository
from app.repositories.instruments import InstrumentRepository
from app.services.provider_selection import (
    resolve_chain,
    timeframes_of,
    to_instrument_ref,
)
from sdk.indicators import compute_indicators

logger = logging.getLogger(__name__)


class InstrumentNotFoundError(LookupError):
    def __init__(self, instrument_id: int) -> None:
        super().__init__(f"instrument {instrument_id} not round")
        self.instrument_id = instrument_id


class TimeframeNotSupportedError(ValueError):
    def __init__(
        self, instrument_id: int, timeframe: Timeframe, timeframes: list[Timeframe]
    ) -> None:
        available = ", ".join(item.value for item in timeframes) or "none"
        super().__init__(
            f"{timeframe.value} is not available for instrument {instrument_id} "
            f"(available: {available})"
        )
        self.instrument_id = instrument_id
        self.timeframe = timeframe


class IngestionFailedError(RuntimeError):
    def __init__(self, instrument_id: int, timeframe: Timeframe, errors: dict[str, str]) -> None:
        detail = "; ".join(f"{provider}: {message}" for provider, message in errors.items())
        super().__init__(
            f"ingest or {timeframe.value} for instrument {instrument_id} failed ({detail})"
        )
        self.instrument_id = instrument_id
        self.timeframe = timeframe
        self.errors = errors


@dataclass(frozen=True, slots=True)
class IngestSummary:
    provider: str
    status: str
    rows_written: int
    started_at: str | None
    finished_at: str | None


@dataclass(frozen=True, slots=True)
class InstrumentOverview:
    instrument: InstrumentRef
    chain: tuple[SourceSpec, ...]
    timeframes: tuple[Timeframe, ...]
    depth: HistoryDepth
    missing_percent: float
    source: str | None
    is_delayed: bool
    volume_unit: str | None
    last_ingest: IngestSummary | None


@dataclass(frozen=True, slots=True)
class BarsPayload:
    instrument: InstrumentRef
    timeframe: Timeframe
    frame: pl.DataFrame
    indicators: dict[str, Any]
    depth: HistoryDepth
    missing_percent: float
    source: str | None
    is_delayed: bool
    volume_unit: str | None


@dataclass(frozen=True, slots=True)
class SyncResult:
    instrument: InstrumentRef
    timeframe: Timeframe
    provider: str
    fallback: bool
    rows_written: int
    first_ts: datetime | None
    last_ts: datetime | None
    conflicts: int
    max_conflict_pct: float
    source: str
    status: str


class MarketDataService:
    """Read/write facade over silver + the provider chain.

    `list_instruments` is cached for a few seconds: the UI polls it and the
    batched query still costs ~0.3 s on a 129-instrument universe. The cache is
    invalidated on every successful sync, so a refresh is always visible.
    """

    def __init__(
        self,
        *,
        store: ParquetStore,
        bar_engine: BarQueryEngine,
        registry: ProviderRegistry,
        instruments: InstrumentRepository,
        ingest_runs: IngestRunRepository,
        default_days: int = 180,
        max_bars: int = 20000,
        overview_ttl_seconds: float = 5.0,
    ) -> None:
        self._store = store
        self._bars = bar_engine
        self._registry = registry
        self._instruments = instruments
        self._ingest_runs = ingest_runs
        self._default_days = default_days
        self._max_bars = max_bars
        self._overview_ttl = overview_ttl_seconds
        self._overview_cache: dict[Timeframe, tuple[float, list[InstrumentOverview]]] = {}

    # -- read side ----------------------------------------------------------

    def invalidate_cache(self) -> None:
        self._overview_cache.clear()

    def list_instruments(self, timeframe: Timeframe) -> list[InstrumentOverview]:
        """One screen for the whole universe: 4 queries regardless of its size.

        M1 built this from `depth` + `latest_bars` + `latest_run` per instrument,
        which cost ~2.4 s for 129 instruments; the batched version is flat.
        """
        cached = self._overview_cache.get(timeframe)
        now = time.monotonic()
        if cached is not None and now - cached[0] < self._overview_ttl:
            return cached[1]
        records = self._instruments.list_active()
        if not records:
            return []
        depths = self._depth_map(timeframe)
        metas = self._meta_map(timeframe)
        stamps = self._timestamp_map(timeframe)
        ingests = self._ingest_runs.latest_many(timeframe.value)

        result: list[InstrumentOverview] = []
        for record in records:
            instrument = to_instrument_ref(record)
            chain = resolve_chain(instrument, self._registry)
            depth = depths.get(instrument.id, _EMPTY_DEPTH)
            source, is_delayed, volume_unit = metas.get(instrument.id, (None, False, None))
            result.append(
                InstrumentOverview(
                    instrument=instrument,
                    chain=tuple(chain),
                    timeframes=tuple(timeframes_of(chain)),
                    depth=depth,
                    missing_percent=self._missing_from_stamps(
                        stamps.get(instrument.id, []), timeframe
                    ),
                    source=source,
                    is_delayed=is_delayed,
                    volume_unit=volume_unit,
                    last_ingest=_summary(ingests.get(instrument.id)),
                )
            )
        self._overview_cache[timeframe] = (time.monotonic(), result)
        return result

    def _depth_map(self, timeframe: Timeframe) -> dict[int, HistoryDepth]:
        result: dict[int, HistoryDepth] = {}
        for row in self._bars.depth_many(timeframe).iter_rows(named=True):
            result[int(row["instrument_id"])] = HistoryDepth(
                bars=int(row["bars"]),
                first_ts=_as_utc(row["first_ts"]),
                last_ts=_as_utc(row["last_ts"]),
                sources=int(row["sources"]),
            )
        return result

    def _meta_map(self, timeframe: Timeframe) -> dict[int, tuple[str | None, bool, str | None]]:
        result: dict[int, tuple[str | None, bool, str | None]] = {}
        for row in self._bars.latest_meta_many(timeframe).iter_rows(named=True):
            result[int(row["instrument_id"])] = (
                None if row["source"] is None else str(row["source"]),
                bool(row["is_delayed"]),
                None if row["volume_unit"] is None else str(row["volume_unit"]),
            )
        return result

    def _timestamp_map(self, timeframe: Timeframe) -> dict[int, list[datetime]]:
        result: dict[int, list[datetime]] = {}
        for row in self._bars.recent_timestamps_many(timeframe).iter_rows(named=True):
            moment = _as_utc(row["ts"])
            if moment is not None:
                result.setdefault(int(row["instrument_id"]), []).append(moment)
        return result

    def overview(self, instrument_id: int, timeframe: Timeframe) -> InstrumentOverview:
        record = self._instruments.get(instrument_id)
        if record is None:
            raise InstrumentNotFoundError(instrument_id)
        return self._overview(to_instrument_ref(record), timeframe)

    def _overview(self, instrument: InstrumentRef, timeframe: Timeframe) -> InstrumentOverview:
        chain = resolve_chain(instrument, self._registry)
        depth = self._bars.depth(instrument.id, timeframe)
        missing = self._missing_percent(instrument.id, timeframe)
        latest = self._bars.latest_bars(instrument.id, timeframe, limit=1)
        source: str | None = None
        is_delayed = False
        volume_unit: str | None = None
        if not latest.is_empty():
            source = str(latest.get_column("source")[-1])
            is_delayed = bool(latest.get_column("is_delayed")[-1])
            volume_unit = str(latest.get_column("volume_unit")[-1])
        return InstrumentOverview(
            instrument=instrument,
            chain=tuple(chain),
            timeframes=tuple(timeframes_of(chain)),
            depth=depth,
            missing_percent=missing,
            source=source,
            is_delayed=is_delayed,
            volume_unit=volume_unit,
            last_ingest=_summary(self._ingest_runs.latest(instrument.id, timeframe.value)),
        )

    def bars(
        self,
        instrument_id: int,
        timeframe: Timeframe,
        *,
        limit: int = 500,
        indicators: list[str] | None = None,
    ) -> BarsPayload:
        record = self._instruments.get(instrument_id)
        if record is None:
            raise InstrumentNotFoundError(instrument_id)
        instrument = to_instrument_ref(record)
        capped = max(1, min(limit, self._max_bars))
        frame = self._bars.latest_bars(instrument_id, timeframe, limit=capped)
        computed = compute_indicators(frame, indicators or [])
        source: str | None = None
        is_delayed = False
        volume_unit: str | None = None
        if not frame.is_empty():
            source = str(frame.get_column("source")[-1])
            is_delayed = bool(frame.get_column("is_delayed")[-1])
            volume_unit = str(frame.get_column("volume_unit")[-1])
        return BarsPayload(
            instrument=instrument,
            timeframe=timeframe,
            frame=frame,
            indicators=computed,
            depth=self._bars.depth(instrument_id, timeframe),
            missing_percent=self._missing_percent(instrument_id, timeframe),
            source=source,
            is_delayed=is_delayed,
            volume_unit=volume_unit,
        )

    def storage_summary(self) -> dict[str, int]:
        return self._bars.storage_bytes()

    # -- write side ---------------------------------------------------------

    def sync(
        self,
        instrument_id: int,
        timeframe: Timeframe,
        *,
        days: int | None = None,
        now: datetime | None = None,
    ) -> SyncResult:
        record = self._instruments.get(instrument_id)
        if record is None:
            raise InstrumentNotFoundError(instrument_id)
        instrument = to_instrument_ref(record)
        chain = resolve_chain(instrument, self._registry)
        if not chain:
            raise TimeframeNotSupportedError(instrument_id, timeframe, [])

        supported = [source for source in chain if timeframe in source.capabilities.timeframes]
        if not supported:
            derived = self._derive(instrument, timeframe)
            if derived is not None:
                return derived
            raise TimeframeNotSupportedError(instrument_id, timeframe, timeframes_of(chain))

        reference = now or datetime.now(UTC)
        window = days if days is not None else self._default_days
        start = reference - timedelta(days=window)
        errors: dict[str, str] = {}

        for index, source in enumerate(supported):
            provider = self._registry.get(source.provider)
            if provider is None:  # pragma: no cover - resolve_chain already filtered
                continue
            run_id = self._ingest_runs.start(
                instrument_id=instrument.id,
                provider=source.provider,
                timeframe=timeframe.value,
                from_ts=to_iso(start),
                to_ts=to_iso(reference),
            )
            try:
                raw = provider.get_bars(
                    source.provider_symbol, timeframe, start, reference, limit=self._max_bars
                )
            except ProviderError as exc:
                logger.warning(
                    "provider failed during ingest",
                    extra={"provider": source.provider, "instrument": instrument.symbol},
                )
                self._ingest_runs.finish(run_id, status="error", rows_written=0)
                errors[source.provider] = str(exc)
                continue

            report = validate_bars(raw, timeframe=timeframe, now=reference)
            if not report.bars:
                self._ingest_runs.finish(run_id, status="empty", rows_written=0)
                errors[source.provider] = "no bars in range"
                continue

            bars = [
                Bar(
                    instrument_id=instrument.id,
                    ts=bar.ts,
                    open=bar.open,
                    high=bar.high,
                    low=bar.low,
                    close=bar.close,
                    volume=bar.volume,
                    is_closed=bar.is_closed,
                )
                for bar in report.bars
            ]
            volume_unit = volume_unit_for(instrument, source.provider)
            self._store.write_bronze(
                instrument_id=instrument.id,
                timeframe=timeframe,
                provider=source.provider,
                provider_symbol=source.provider_symbol,
                bars=bars,
                volume_unit=volume_unit,
                is_delayed=source.capabilities.delayed,
            )
            build = self._store.rebuild_silver(
                instrument.id,
                timeframe,
                chain,
                start=min(bar.ts for bar in bars),
                end=max(bar.ts for bar in bars),
            )
            status = "ok" if index == 0 else "fallback"
            self._ingest_runs.finish(run_id, status=status, rows_written=len(bars))
            logger.info(
                "ingest finished",
                extra={
                    "instrument": instrument.symbol,
                    "provider": source.provider,
                    "timeframe": timeframe.value,
                    "rows": len(bars),
                },
            )
            self.invalidate_cache()
            return _to_sync_result(
                instrument=instrument,
                timeframe=timeframe,
                provider=source.provider,
                fallback=index > 0,
                bars=len(bars),
                build=build,
                status=status,
                first_ts=bars[0].ts,
                last_ts=bars[-1].ts,
            )

        raise IngestionFailedError(instrument.id, timeframe, errors)

    def _derive(self, instrument: InstrumentRef, timeframe: Timeframe) -> SyncResult | None:
        """Aggregate a derived frame from silver, without touching the network."""
        base = timeframe.aggregation_base
        if base is None or not self._store.has_silver(instrument.id, base):
            return None
        frame = self._store.read_silver(instrument.id, base)
        if frame.is_empty():
            return None
        bars = [
            Bar(
                instrument_id=instrument.id,
                ts=row[0],
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=None if row[5] is None else float(row[5]),
                is_closed=bool(row[6]),
            )
            for row in frame.select(
                ["ts", "open", "high", "low", "close", "volume", "is_closed"]
            ).iter_rows()
        ]
        try:
            aggregated = aggregate_bars(bars, source=base, target=timeframe)
        except AggregationError:
            return None
        if not aggregated:
            return None

        is_delayed = bool(frame.get_column("is_delayed")[-1])
        volume_unit = str(frame.get_column("volume_unit")[-1])
        source_name = f"agg:{base.value}"
        self._store.write_silver_bars(
            instrument_id=instrument.id,
            timeframe=timeframe,
            bars=aggregated,
            source=source_name,
            is_delayed=is_delayed,
            volume_unit=volume_unit,
        )
        run_id = self._ingest_runs.start(
            instrument_id=instrument.id,
            provider=source_name,
            timeframe=timeframe.value,
            from_ts=to_iso(aggregated[0].ts),
            to_ts=to_iso(aggregated[-1].ts),
        )
        self._ingest_runs.finish(run_id, status="aggregated", rows_written=len(aggregated))
        self.invalidate_cache()
        return SyncResult(
            instrument=instrument,
            timeframe=timeframe,
            provider=source_name,
            fallback=False,
            rows_written=len(aggregated),
            first_ts=aggregated[0].ts,
            last_ts=aggregated[-1].ts,
            conflicts=0,
            max_conflict_pct=0.0,
            source=source_name,
            status="aggregated",
        )

    # -- helpers ------------------------------------------------------------

    def _missing_percent(self, instrument_id: int, timeframe: Timeframe) -> float:
        return self._missing_from_stamps(
            self._bars.recent_timestamps(instrument_id, timeframe), timeframe
        )

    @staticmethod
    def _missing_from_stamps(timestamps: list[datetime], timeframe: Timeframe) -> float:
        gaps = count_time_gaps(timestamps, timeframe)
        expected = len(timestamps) + gaps
        return 0.0 if expected == 0 else round(gaps / expected * 100.0, 2)


def _as_utc(value: object) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


_EMPTY_DEPTH = HistoryDepth(bars=0, first_ts=None, last_ts=None, sources=0)


def volume_unit_for(instrument: InstrumentRef, provider: str) -> str:
    if provider == "moex_iss":
        return "shares"
    if provider == "binance":
        return "base"
    if provider == "mt5":
        return "lots"
    if provider == "yahoo":
        return "unavailable" if instrument.asset_class == "forex" else "base"
    return "unknown"


def _summary(record: IngestRunRecord | None) -> IngestSummary | None:
    if record is None:
        return None
    return IngestSummary(
        provider=record.provider,
        status=record.status,
        rows_written=record.rows_written,
        started_at=record.started_at,
        finished_at=record.finished_at,
    )


def _to_sync_result(
    *,
    instrument: InstrumentRef,
    timeframe: Timeframe,
    provider: str,
    fallback: bool,
    bars: int,
    build: SilverBuild,
    status: str,
    first_ts: datetime,
    last_ts: datetime,
) -> SyncResult:
    return SyncResult(
        instrument=instrument,
        timeframe=timeframe,
        provider=provider,
        fallback=fallback,
        rows_written=bars,
        first_ts=first_ts,
        last_ts=last_ts,
        conflicts=build.conflicts,
        max_conflict_pct=build.max_conflict_pct,
        source=provider,
        status=status,
    )
