from __future__ import annotations

from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from app.data.parquet_store import ParquetStore
from app.models.market import Bar, ProviderCapabilities, SourceSpec, Timeframe
from tests.support import make_bars

START = datetime(2026, 1, 1, tzinfo=UTC)


def source(provider: str, priority: int, *, primary: bool = False) -> SourceSpec:
    return SourceSpec(
        provider=provider,
        provider_symbol=f"{provider.upper()}:TEST",
        priority=priority,
        is_primary=primary,
        history_from=None,
        capabilities=ProviderCapabilities(timeframes=(Timeframe.H1, Timeframe.D1)),
    )


def write(store: ParquetStore, provider: str, bars: list[Bar], *, delayed: bool = False) -> None:
    store.write_bronze(
        instrument_id=bars[0].instrument_id,
        timeframe=Timeframe.H1,
        provider=provider,
        provider_symbol=f"{provider.upper()}:TEST",
        bars=bars,
        volume_unit="base",
        is_delayed=delayed,
    )


def test_bronze_creates_a_new_file_per_write(store: ParquetStore) -> None:
    bars = make_bars(1, count=3)
    write(store, "one", bars)
    first = store.bronze_files(1, Timeframe.H1)
    write(store, "one", bars)
    second = store.bronze_files(1, Timeframe.H1)

    assert len(first) == 1
    assert len(second) == 2
    assert set(first) < set(second), "bronze must add a new part, never overwrite one"
    assert len(set(second) - set(first)) == 1


def test_bronze_is_partitioned_by_month(store: ParquetStore) -> None:
    january = make_bars(1, start=datetime(2026, 1, 30, tzinfo=UTC), count=48)
    february = make_bars(1, start=datetime(2026, 2, 1, tzinfo=UTC), count=24)
    write(store, "one", january + february)
    paths = store.bronze_files(1, Timeframe.H1)
    assert len(paths) == 2
    assert any("month=01" in path.as_posix() for path in paths)
    assert any("month=02" in path.as_posix() for path in paths)


def test_reading_bronze_deduplicates_by_source_and_timestamp(store: ParquetStore) -> None:
    bars = make_bars(1, count=5)
    write(store, "one", bars)
    # A re-download of the same window must not double rows on read.
    write(store, "one", bars)
    frame = store.read_bronze(1, Timeframe.H1)
    assert frame.height == 5
    assert frame.get_column("ts").n_unique() == 5


def test_silver_prefers_the_primary_source(store: ParquetStore) -> None:
    primary = make_bars(1, count=3, first_price=100.0)
    fallback = make_bars(1, count=3, first_price=100.0)
    write(store, "primary", primary)
    write(store, "fallback", fallback)

    build = store.rebuild_silver(
        1, Timeframe.H1, [source("primary", 10, primary=True), source("fallback", 20)]
    )

    assert build.rows == 3
    assert build.sources_used == ("primary",)
    assert build.fallback_rows == 0
    frame = store.read_silver(1, Timeframe.H1)
    assert set(frame.get_column("source").to_list()) == {"primary"}


def test_silver_fills_gaps_from_the_fallback_and_marks_them(store: ParquetStore) -> None:
    primary = make_bars(1, count=2, first_price=100.0)
    gap_bar = Bar(
        instrument_id=1,
        ts=primary[-1].ts + timedelta(hours=1),
        open=200.0,
        high=201.0,
        low=199.0,
        close=200.5,
        volume=10.0,
    )
    write(store, "primary", primary)
    write(store, "fallback", [*primary, gap_bar])

    build = store.rebuild_silver(
        1, Timeframe.H1, [source("primary", 10, primary=True), source("fallback", 20)]
    )

    assert build.rows == 3
    assert build.fallback_rows == 1
    frame = store.read_silver(1, Timeframe.H1)
    last = frame.row(-1, named=True)
    assert last["source"] == "fallback"
    assert last["filled_from_fallback"] is True
    assert last["close"] == pytest.approx(200.5)


def test_source_conflict_above_half_a_percent_is_counted(store: ParquetStore) -> None:
    primary = make_bars(1, count=3, first_price=100.0)
    diverging = [
        Bar(
            instrument_id=1,
            ts=bar.ts,
            open=bar.open * 1.02,
            high=bar.high * 1.02,
            low=bar.low * 1.02,
            close=bar.close * 1.02,
            volume=bar.volume,
        )
        for bar in primary
    ]
    write(store, "primary", primary)
    write(store, "fallback", diverging)

    build = store.rebuild_silver(
        1, Timeframe.H1, [source("primary", 10, primary=True), source("fallback", 20)]
    )

    assert build.conflicts == 3
    assert build.max_conflict_pct == pytest.approx(2.0, abs=0.05)
    # The primary still wins: the fallback never "refines" a price.
    frame = store.read_silver(1, Timeframe.H1)
    assert set(frame.get_column("source").to_list()) == {"primary"}


def test_silver_partition_is_replaced_not_appended(store: ParquetStore) -> None:
    bars = make_bars(1, count=10)
    write(store, "primary", bars)
    store.rebuild_silver(1, Timeframe.H1, [source("primary", 10, primary=True)])
    first_files = store.silver_files(1, Timeframe.H1)
    assert [path.name for path in first_files] == ["part-0.parquet"]

    more = make_bars(1, count=15)
    write(store, "primary", more)
    store.rebuild_silver(1, Timeframe.H1, [source("primary", 10, primary=True)])
    second_files = store.silver_files(1, Timeframe.H1)

    assert [path.name for path in second_files] == ["part-0.parquet"]
    assert store.read_silver(1, Timeframe.H1).height == 15


def test_no_temporary_files_are_left_behind(store: ParquetStore) -> None:
    write(store, "primary", make_bars(1, count=5))
    store.rebuild_silver(1, Timeframe.H1, [source("primary", 10, primary=True)])
    assert list(store.silver_root.rglob(".tmp-*")) == []
    assert list(store.bronze_root.rglob(".tmp-*")) == []


def test_empty_store_returns_empty_frames(store: ParquetStore) -> None:
    assert store.read_bronze(99, Timeframe.H1).is_empty()
    assert store.read_silver(99, Timeframe.H1).is_empty()
    build = store.rebuild_silver(99, Timeframe.H1, [source("primary", 10, primary=True)])
    assert build.rows == 0
    assert store.latest_source(99, Timeframe.H1) is None


def test_latest_source_reads_the_newest_partition(store: ParquetStore) -> None:
    write(store, "primary", make_bars(1, count=3))
    store.rebuild_silver(1, Timeframe.H1, [source("primary", 10, primary=True)])
    assert store.latest_source(1, Timeframe.H1) == "primary"


def test_write_silver_bars_records_its_source(store: ParquetStore) -> None:
    bars = make_bars(5, count=4)
    paths = store.write_silver_bars(
        instrument_id=5,
        timeframe=Timeframe.H1,
        bars=bars,
        source="agg:1m",
        is_delayed=True,
        volume_unit="base",
    )
    assert len(paths) == 1
    frame = store.read_silver(5, Timeframe.H1)
    assert set(frame.get_column("source").to_list()) == {"agg:1m"}
    assert bool(frame.get_column("is_delayed")[0]) is True


def test_silver_frame_keeps_the_spec_columns(store: ParquetStore) -> None:
    write(store, "primary", make_bars(1, count=3))
    store.rebuild_silver(1, Timeframe.H1, [source("primary", 10, primary=True)])
    frame = store.read_silver(1, Timeframe.H1)
    assert isinstance(frame, pl.DataFrame)
    assert set(frame.columns) >= {
        "instrument_id",
        "ts",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "is_closed",
        "source",
        "filled_from_fallback",
        "is_delayed",
        "volume_unit",
        "ingested_at",
    }
