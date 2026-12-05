"""DuckDB latency benchmark for the M1 Definition of Done.

SPEC §13 (M1): "DuckDB-запрос последних 500 баров по 200 инструментам < 300 мс".

Generates synthetic silver partitions in a temporary directory (or `--data-dir`),
runs the `latest_bars_many` query cold and warm, and prints the timings. Exit
code 1 when the warm median misses the 300 ms budget, so it can gate a build.

    python -m scripts.bench_duckdb --instruments 200 --bars 500
"""

from __future__ import annotations

import argparse
import statistics
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.data.duckdb_query import BarQueryEngine
from app.data.parquet_store import ParquetStore
from app.models.market import Bar, Timeframe

BUDGET_MS = 300.0


def generate(store: ParquetStore, *, instruments: int, bars: int) -> int:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    for instrument_id in range(1, instruments + 1):
        rows: list[Bar] = []
        price = 100.0 + instrument_id
        for index in range(bars):
            price += 0.01
            rows.append(
                Bar(
                    instrument_id=instrument_id,
                    ts=start + timedelta(hours=index),
                    open=price,
                    high=price + 0.2,
                    low=price - 0.2,
                    close=price + 0.05,
                    volume=1000.0,
                )
            )
        store.write_silver_bars(
            instrument_id=instrument_id,
            timeframe=Timeframe.H1,
            bars=rows,
            source="bench",
            is_delayed=False,
            volume_unit="base",
        )
    return instruments * bars


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark the M1 DuckDB query.")
    parser.add_argument("--instruments", type=int, default=200)
    parser.add_argument("--bars", type=int, default=500)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--data-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    directory = args.data_dir or Path(tempfile.mkdtemp(prefix="quantdesk-bench-"))
    store = ParquetStore(directory)
    seeded = generate(store, instruments=args.instruments, bars=args.bars)
    print(f"seeded {seeded:,} bars in {directory}")

    engine = BarQueryEngine(store)
    try:
        cold_started = time.perf_counter()
        frame = engine.latest_bars_many(Timeframe.H1, limit=args.bars)
        cold_ms = (time.perf_counter() - cold_started) * 1000
        print(f"rows returned: {frame.height:,}")
        print(f"cold: {cold_ms:.1f} ms")

        durations: list[float] = []
        for _ in range(args.repeats):
            started = time.perf_counter()
            engine.latest_bars_many(Timeframe.H1, limit=args.bars)
            durations.append((time.perf_counter() - started) * 1000)
        median = statistics.median(durations)
        print(f"warm: {[round(value, 1) for value in durations]} median={median:.1f} ms")
    finally:
        engine.close()

    if median >= BUDGET_MS:
        print(f"FAIL: {median:.1f} ms >= {BUDGET_MS:.0f} ms budget")
        return 1
    print(f"OK: {median:.1f} ms < {BUDGET_MS:.0f} ms")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
