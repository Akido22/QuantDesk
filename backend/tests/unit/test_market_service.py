from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine

from app.core.config import Settings
from app.data.duckdb_query import BarQueryEngine
from app.data.parquet_store import ParquetStore
from app.data.providers.base import ProviderUnavailableError
from app.data.providers.registry import ProviderRegistry
from app.models.market import Bar, InstrumentRef, Timeframe
from app.repositories.ingest_runs import IngestRunRepository
from app.repositories.instruments import InstrumentRepository
from app.services.market_data import (
    IngestionFailedError,
    InstrumentNotFoundError,
    MarketDataService,
    TimeframeNotSupportedError,
    volume_unit_for,
)
from tests.support import FakeProvider, make_bars, to_raw

ServiceFactory = Callable[[dict[str, FakeProvider]], MarketDataService]


@pytest.fixture()
def service_factory(
    store: ParquetStore,
    bar_engine: BarQueryEngine,
    engine: Engine,
    settings: Settings,
) -> ServiceFactory:
    def factory(providers: dict[str, FakeProvider]) -> MarketDataService:
        registry = ProviderRegistry(settings, providers=providers)
        return MarketDataService(
            store=store,
            bar_engine=bar_engine,
            registry=registry,
            instruments=InstrumentRepository(engine),
            ingest_runs=IngestRunRepository(engine),
            default_days=30,
            max_bars=5000,
        )

    return factory


def sber_id(engine: Engine) -> int:
    instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
    assert instrument is not None
    return instrument.id


def recent_bars(instrument_id: int, *, count: int = 100) -> list[Bar]:
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=count)
    return make_bars(instrument_id, start=start, count=count)


def test_sync_writes_bronze_silver_and_an_ingest_run(
    service_factory: ServiceFactory, store: ParquetStore, engine: Engine, bar_engine: BarQueryEngine
) -> None:
    instrument_id = sber_id(engine)
    bars = recent_bars(instrument_id)
    service = service_factory({"moex_iss": FakeProvider("moex_iss", to_raw(bars))})

    result = service.sync(instrument_id, Timeframe.H1, days=30)

    assert result.status == "ok"
    assert result.provider == "moex_iss"
    assert result.fallback is False
    assert result.rows_written == len(bars)
    assert store.bronze_files(instrument_id, Timeframe.H1)
    assert store.silver_files(instrument_id, Timeframe.H1)
    assert bar_engine.depth(instrument_id, Timeframe.H1).bars == len(bars)

    latest = IngestRunRepository(engine).latest(instrument_id, "1h")
    assert latest is not None
    assert latest.status == "ok"
    assert latest.rows_written == len(bars)


def test_sync_falls_back_to_the_next_provider(
    service_factory: ServiceFactory, engine: Engine, store: ParquetStore
) -> None:
    instrument_id = sber_id(engine)
    bars = recent_bars(instrument_id)
    service = service_factory(
        {
            "moex_iss": FakeProvider(
                "moex_iss", [], error=ProviderUnavailableError("moex_iss", "network down")
            ),
            "yahoo": FakeProvider("yahoo", to_raw(bars), delayed=True),
        }
    )

    result = service.sync(instrument_id, Timeframe.H1, days=30)

    assert result.provider == "yahoo"
    assert result.fallback is True
    assert result.status == "fallback"

    statuses = {run.provider: run.status for run in IngestRunRepository(engine).recent(limit=10)}
    assert statuses == {"moex_iss": "error", "yahoo": "fallback"}

    frame = store.read_silver(instrument_id, Timeframe.H1)
    assert set(frame.get_column("source").to_list()) == {"yahoo"}
    assert bool(frame.get_column("is_delayed")[0]) is True


def test_sync_fails_when_the_whole_chain_fails(
    service_factory: ServiceFactory, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    service = service_factory(
        {
            "moex_iss": FakeProvider(
                "moex_iss", [], error=ProviderUnavailableError("moex_iss", "down")
            ),
            "yahoo": FakeProvider("yahoo", [], error=ProviderUnavailableError("yahoo", "down")),
        }
    )

    with pytest.raises(IngestionFailedError) as exc_info:
        service.sync(instrument_id, Timeframe.H1, days=30)

    assert set(exc_info.value.errors) == {"moex_iss", "yahoo"}
    statuses = [run.status for run in IngestRunRepository(engine).recent(limit=5)]
    assert statuses.count("error") == 2


def test_unsupported_timeframe_without_a_base_raises(
    service_factory: ServiceFactory, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    service = service_factory({"moex_iss": FakeProvider("moex_iss", [])})

    with pytest.raises(TimeframeNotSupportedError):
        service.sync(instrument_id, Timeframe.H4, days=30)


def test_derived_timeframe_is_aggregated_from_silver(
    service_factory: ServiceFactory, engine: Engine, store: ParquetStore, bar_engine: BarQueryEngine
) -> None:
    instrument_id = sber_id(engine)
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    aligned = end.replace(hour=(end.hour // 4) * 4)
    bars = make_bars(instrument_id, start=aligned - timedelta(hours=40), count=40)
    service = service_factory({"moex_iss": FakeProvider("moex_iss", to_raw(bars))})

    service.sync(instrument_id, Timeframe.H1, days=30)
    result = service.sync(instrument_id, Timeframe.H4, days=30)

    assert result.status == "aggregated"
    assert result.provider == "agg:1h"
    assert result.rows_written == 10
    assert bar_engine.depth(instrument_id, Timeframe.H4).bars == 10
    assert set(store.read_silver(instrument_id, Timeframe.H4).get_column("source").to_list()) == {
        "agg:1h"
    }


def test_bars_payload_contains_indicators_and_depth(
    service_factory: ServiceFactory, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    bars = recent_bars(instrument_id)
    service = service_factory({"moex_iss": FakeProvider("moex_iss", to_raw(bars))})
    service.sync(instrument_id, Timeframe.H1, days=30)

    payload = service.bars(instrument_id, Timeframe.H1, limit=100, indicators=["ema:20", "rsi:14"])

    assert payload.frame.height == 100
    assert payload.source == "moex_iss"
    assert payload.depth.bars == 100
    assert len(payload.indicators["ema_20"]) == 100
    assert len(payload.indicators["rsi_14"]) == 100


def test_overview_exposes_sources_and_timeframes(
    service_factory: ServiceFactory, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    service = service_factory(
        {"moex_iss": FakeProvider("moex_iss", []), "yahoo": FakeProvider("yahoo", [])}
    )

    overview = service.overview(instrument_id, Timeframe.H1)

    assert overview.instrument.symbol == "MOEX:SBER"
    assert [source.provider for source in overview.chain] == ["moex_iss", "yahoo"]
    assert {timeframe.value for timeframe in overview.timeframes} >= {"1h", "1d"}
    assert overview.depth.bars == 0
    assert overview.missing_percent == 0.0


def test_missing_percent_counts_intraday_holes(
    service_factory: ServiceFactory, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=30)
    bars = make_bars(instrument_id, start=start, count=30)
    broken = [bar for index, bar in enumerate(bars) if index not in (10, 11)]
    service = service_factory({"moex_iss": FakeProvider("moex_iss", to_raw(broken))})

    service.sync(instrument_id, Timeframe.H1, days=30)
    overview = service.overview(instrument_id, Timeframe.H1)

    assert overview.depth.bars == 28
    assert overview.missing_percent > 0.0


def test_unknown_instrument_raises(service_factory: ServiceFactory) -> None:
    service = service_factory({})
    with pytest.raises(InstrumentNotFoundError):
        service.overview(9999, Timeframe.H1)
    with pytest.raises(InstrumentNotFoundError):
        service.bars(9999, Timeframe.H1)


def test_list_instruments_matches_single_overview(
    service_factory: ServiceFactory, engine: Engine, store: ParquetStore
) -> None:
    """The batched list endpoint must agree with the per-instrument path."""
    repository = InstrumentRepository(engine)
    instruments = {item.symbol: item for item in repository.list_active()}
    sber = instruments["MOEX:SBER"]
    aapl = instruments["YF:AAPL"]
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)

    store.write_silver_bars(
        instrument_id=sber.id,
        timeframe=Timeframe.H1,
        bars=make_bars(sber.id, start=end - timedelta(hours=30), count=30),
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )
    store.write_silver_bars(
        instrument_id=aapl.id,
        timeframe=Timeframe.H1,
        bars=make_bars(aapl.id, start=end - timedelta(hours=10), count=10),
        source="test",
        is_delayed=True,
        volume_unit="base",
    )

    service = service_factory({})
    overviews = {item.instrument.symbol: item for item in service.list_instruments(Timeframe.H1)}

    assert overviews["MOEX:SBER"].depth.bars == 30
    assert overviews["YF:AAPL"].depth.bars == 10
    assert overviews["YF:AAPL"].is_delayed is True
    assert overviews["YF:AAPL"].volume_unit == "base"
    assert overviews["BINANCE:BTCUSDT"].depth.bars == 0

    single = service.overview(sber.id, Timeframe.H1)
    batched = overviews["MOEX:SBER"]
    assert single.depth.bars == batched.depth.bars
    assert single.depth.first_ts == batched.depth.first_ts
    assert single.missing_percent == batched.missing_percent
    assert single.source == batched.source == "test"


def test_volume_unit_mapping() -> None:
    forex = InstrumentRef(
        id=1,
        symbol="YF:EURUSD=X",
        asset_class="forex",
        base_ccy="EUR",
        quote_ccy="USD",
        tick_size=0.00001,
        lot_size=1.0,
        supports_live=False,
        is_active=True,
        sources=(),
    )
    stock = InstrumentRef(
        id=2,
        symbol="YF:AAPL",
        asset_class="us_stocks",
        base_ccy="USD",
        quote_ccy="USD",
        tick_size=0.01,
        lot_size=1.0,
        supports_live=False,
        is_active=True,
        sources=(),
    )
    assert volume_unit_for(forex, "yahoo") == "unavailable"
    assert volume_unit_for(stock, "yahoo") == "base"
    assert volume_unit_for(stock, "moex_iss") == "shares"
    assert volume_unit_for(stock, "binance") == "base"


def test_list_instruments_cache_is_invalidated(
    service_factory: ServiceFactory, engine: Engine, store: ParquetStore
) -> None:
    repository = InstrumentRepository(engine)
    sber = repository.get_by_symbol("MOEX:SBER")
    assert sber is not None
    service = service_factory({})
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)

    store.write_silver_bars(
        instrument_id=sber.id,
        timeframe=Timeframe.H1,
        bars=make_bars(sber.id, start=end - timedelta(hours=10), count=10),
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )
    first = {item.instrument.id: item for item in service.list_instruments(Timeframe.H1)}
    assert first[sber.id].depth.bars == 10

    # a direct write is not visible until the cache is invalidated
    store.write_silver_bars(
        instrument_id=sber.id,
        timeframe=Timeframe.H1,
        bars=make_bars(sber.id, start=end - timedelta(hours=20), count=20),
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )
    cached = {item.instrument.id: item for item in service.list_instruments(Timeframe.H1)}
    assert cached[sber.id].depth.bars == 10

    service.invalidate_cache()
    fresh = {item.instrument.id: item for item in service.list_instruments(Timeframe.H1)}
    assert fresh[sber.id].depth.bars == 20
