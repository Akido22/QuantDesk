from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

from app.data.duckdb_query import BarQueryEngine
from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from tests.support import make_bars

START = datetime(2026, 6, 1, tzinfo=UTC)


def seed(store: ParquetStore, instrument_id: int, *, count: int = 500) -> None:
    store.write_silver_bars(
        instrument_id=instrument_id,
        timeframe=Timeframe.H1,
        bars=make_bars(instrument_id, start=START, count=count),
        source="test",
        is_delayed=False,
        volume_unit="base",
    )


def test_latest_bars_are_ascending_and_limited(
    store: ParquetStore, bar_engine: BarQueryEngine
) -> None:
    seed(store, 1, count=50)
    frame = bar_engine.latest_bars(1, Timeframe.H1, limit=10)

    assert frame.height == 10
    timestamps = frame.get_column("ts").to_list()
    assert timestamps == sorted(timestamps)
    assert timestamps[-1] == START + timedelta(hours=49)


def test_depth_reports_range_and_sources(store: ParquetStore, bar_engine: BarQueryEngine) -> None:
    seed(store, 1, count=30)
    depth = bar_engine.depth(1, Timeframe.H1)

    assert depth.bars == 30
    assert depth.first_ts == START
    assert depth.last_ts == START + timedelta(hours=29)
    assert depth.sources == 1


def test_unknown_instrument_returns_empty(store: ParquetStore, bar_engine: BarQueryEngine) -> None:
    assert bar_engine.latest_bars(404, Timeframe.H1).is_empty()
    depth = bar_engine.depth(404, Timeframe.H1)
    assert depth.bars == 0
    assert depth.first_ts is None
    assert bar_engine.recent_timestamps(404, Timeframe.H1) == []


def test_latest_bars_many_returns_500_per_instrument(
    store: ParquetStore, bar_engine: BarQueryEngine
) -> None:
    for instrument_id in range(1, 21):
        seed(store, instrument_id, count=600)

    frame = bar_engine.latest_bars_many(Timeframe.H1, limit=500)
    counts = frame.group_by("instrument_id").len().sort("instrument_id")
    assert counts.height == 20
    assert counts.get_column("len").to_list() == [500] * 20


def test_latest_bars_many_can_filter_instruments(
    store: ParquetStore, bar_engine: BarQueryEngine
) -> None:
    for instrument_id in (1, 2, 3):
        seed(store, instrument_id, count=10)
    frame = bar_engine.latest_bars_many(Timeframe.H1, limit=5, instrument_ids=[1, 3])
    assert set(frame.get_column("instrument_id").to_list()) == {1, 3}


def test_latest_bars_many_without_data_is_empty(bar_engine: BarQueryEngine) -> None:
    assert bar_engine.latest_bars_many(Timeframe.H4, limit=10).is_empty()


def test_query_latency_200_instruments_x_500_bars(
    store: ParquetStore, bar_engine: BarQueryEngine
) -> None:
    """SPEC §13 M1 DoD: last 500 bars for 200 instruments in under 300 ms."""
    started = time.perf_counter()
    for instrument_id in range(1, 201):
        seed(store, instrument_id, count=500)
    seed_seconds = time.perf_counter() - started
    print(f"\nseed: {seed_seconds:.2f}s for 100 000 bars")

    cold_started = time.perf_counter()
    frame = bar_engine.latest_bars_many(Timeframe.H1, limit=500)
    cold_ms = (time.perf_counter() - cold_started) * 1000
    assert frame.height == 200 * 500

    durations: list[float] = []
    for _ in range(3):
        run_started = time.perf_counter()
        warm_frame = bar_engine.latest_bars_many(Timeframe.H1, limit=500)
        durations.append((time.perf_counter() - run_started) * 1000)
        assert warm_frame.height == 200 * 500

    median_ms = sorted(durations)[len(durations) // 2]
    print(f"duckdb latency: cold={cold_ms:.1f}ms warm={durations} median={median_ms:.1f}ms")
    assert median_ms < 300.0
