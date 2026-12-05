from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine

from app.data.duckdb_query import BarQueryEngine
from app.data.parquet_store import ParquetStore
from app.models.market import Bar, Timeframe
from app.repositories.instruments import InstrumentRepository
from app.repositories.signals import SignalRepository
from app.repositories.strategies import StrategyRepository
from app.services.notifications import LogChannel, Notifier, StubTelegramChannel
from app.services.screener import ScreenerService, UnknownStrategyError

START = datetime(2026, 1, 1, tzinfo=UTC)


def sber_id(engine: Engine) -> int:
    instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
    assert instrument is not None
    return instrument.id


def trigger_bars(instrument_id: int, *, count: int = 80, spike: float = 120.0) -> list[Bar]:
    bars = [
        Bar(
            instrument_id=instrument_id,
            ts=START + timedelta(hours=index),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.0,
            volume=1000.0,
        )
        for index in range(count)
    ]
    bars.append(
        Bar(
            instrument_id=instrument_id,
            ts=START + timedelta(hours=count),
            open=100.0,
            high=spike + 1,
            low=99.0,
            close=spike,
            volume=5000.0,
        )
    )
    return bars


def seed(
    store: ParquetStore,
    instrument_id: int,
    *,
    count: int = 80,
    spike: float = 120.0,
    timeframe: Timeframe = Timeframe.H1,
) -> None:
    store.write_silver_bars(
        instrument_id=instrument_id,
        timeframe=timeframe,
        bars=trigger_bars(instrument_id, count=count, spike=spike),
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )


def build_service(
    store: ParquetStore,
    bar_engine: BarQueryEngine,
    engine: Engine,
) -> tuple[ScreenerService, StubTelegramChannel]:
    stub = StubTelegramChannel("test mode")
    notifier = Notifier([stub, LogChannel()])
    service = ScreenerService(
        bar_engine=bar_engine,
        instruments=InstrumentRepository(engine),
        strategies=StrategyRepository(engine),
        signals=SignalRepository(engine),
        notifier=notifier,
        cooldown_hours=12,
        signal_ttl_hours=24,
        max_bars=750,
    )
    return service, stub


def test_screener_creates_a_signal_and_notifies(
    store: ParquetStore, bar_engine: BarQueryEngine, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    seed(store, instrument_id)
    service, stub = build_service(store, bar_engine, engine)

    outcome = service.run(Timeframe.H1, strategy_keys=["ema_cross"])

    assert outcome.signals_created == 1
    assert outcome.strategies_run == 1
    assert outcome.instruments_scanned == 1
    assert outcome.errors == 0
    assert outcome.notification_channel == "stub"
    # the stub does not deliver, so the counter stays zero
    assert outcome.notifications_sent == 0
    assert stub.last_message is not None
    assert "MOEX:SBER" in stub.last_message.text

    signal = outcome.signals[0]
    assert signal.strategy_key == "ema_cross"
    assert signal.symbol == "MOEX:SBER"
    assert signal.status == "new"
    assert signal.reasons
    assert signal.expires_at is not None

    stored = SignalRepository(engine).list(limit=10)
    assert [record.id for record in stored] == [signal.id]


def test_screener_is_idempotent_within_the_cooldown(
    store: ParquetStore, bar_engine: BarQueryEngine, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    seed(store, instrument_id)
    service, _stub = build_service(store, bar_engine, engine)
    now = datetime.now(UTC)

    first = service.run(Timeframe.H1, strategy_keys=["ema_cross"], now=now)
    second = service.run(Timeframe.H1, strategy_keys=["ema_cross"], now=now)

    assert first.signals_created == 1
    assert second.signals_created == 0
    assert second.signals_skipped == 1


def test_screener_runs_after_the_cooldown(
    store: ParquetStore, bar_engine: BarQueryEngine, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    seed(store, instrument_id)
    service, _stub = build_service(store, bar_engine, engine)
    now = datetime.now(UTC)

    service.run(Timeframe.H1, strategy_keys=["ema_cross"], now=now)
    later = service.run(Timeframe.H1, strategy_keys=["ema_cross"], now=now + timedelta(hours=13))

    assert later.signals_created == 1


def test_screener_rejects_unknown_strategies(
    store: ParquetStore, bar_engine: BarQueryEngine, engine: Engine
) -> None:
    seed(store, sber_id(engine))
    service, _stub = build_service(store, bar_engine, engine)
    with pytest.raises(UnknownStrategyError, match="astrology"):
        service.run(Timeframe.H1, strategy_keys=["astrology"])


def test_screener_scans_only_instruments_with_bars(
    store: ParquetStore, bar_engine: BarQueryEngine, engine: Engine
) -> None:
    repository = InstrumentRepository(engine)
    instruments = {item.symbol: item for item in repository.list_active()}
    seed(store, instruments["MOEX:SBER"].id)
    service, _stub = build_service(store, bar_engine, engine)

    outcome = service.run(Timeframe.H1, strategy_keys=["ema_cross"])

    assert len(instruments) >= 4
    assert outcome.instruments_scanned == 1


def test_screener_expires_stale_signals(
    store: ParquetStore, bar_engine: BarQueryEngine, engine: Engine
) -> None:
    instrument_id = sber_id(engine)
    seed(store, instrument_id)
    service, _stub = build_service(store, bar_engine, engine)
    now = datetime.now(UTC)

    service.run(Timeframe.H1, strategy_keys=["ema_cross"], now=now)
    signals = SignalRepository(engine)
    record = signals.list(limit=1)[0]
    # pretend the signal is old and expired
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE signals SET expires_at = ?, created_at = ? WHERE id = ?",
            (
                (now - timedelta(days=2)).isoformat(),
                (now - timedelta(days=3)).isoformat(),
                record.id,
            ),
        )

    service.run(Timeframe.H1, strategy_keys=["ema_cross"], now=now)

    refreshed = signals.get(record.id)
    assert refreshed is not None
    assert refreshed.status == "expired"


def test_screener_benchmark_200_instruments(
    store: ParquetStore, bar_engine: BarQueryEngine, engine: Engine
) -> None:
    """SPEC FR-4 AC: 100+ instruments per pass; this build runs 200 in < 10 s."""
    repository = InstrumentRepository(engine)
    for index in range(200):
        instrument_id = repository.upsert_instrument(
            symbol=f"TEST:{index:03d}",
            asset_class="us_stocks",
            base_ccy="USD",
            quote_ccy="USD",
        )
        bars = trigger_bars(instrument_id, count=499, spike=120.0 + index % 5)
        store.write_silver_bars(
            instrument_id=instrument_id,
            timeframe=Timeframe.H1,
            bars=bars,
            source="test",
            is_delayed=False,
            volume_unit="base",
        )

    service, _stub = build_service(store, bar_engine, engine)
    outcome = service.run(Timeframe.H1, strategy_keys=["ema_cross"])

    print(
        f"\nscreener: {outcome.instruments_scanned} instruments, "
        f"{outcome.signals_created} signals, {outcome.duration_ms} ms"
    )
    assert outcome.instruments_scanned >= 200
    assert outcome.errors == 0
    assert outcome.duration_ms < 10_000.0
