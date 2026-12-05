"""Download 1h history for every registered instrument (stage M2).

Used once per universe refresh; the screener only reads what this script wrote.
Resumable: instruments that already have bars are skipped unless `--force`.

    python -m scripts.ingest_universe --days 60 --pause 0.2
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass

from app.core.config import Settings
from app.data.db import create_db_engine
from app.data.duckdb_query import BarQueryEngine
from app.data.migrations import apply_migrations
from app.data.parquet_store import ParquetStore
from app.data.providers.registry import ProviderRegistry
from app.models.market import Timeframe
from app.repositories.ingest_runs import IngestRunRepository
from app.repositories.instruments import InstrumentRepository
from app.services.market_data import MarketDataService


@dataclass
class IngestStats:
    ok: int = 0
    fallback: int = 0
    skipped: int = 0
    failed: int = 0
    bars: int = 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest 1h history for the whole universe.")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--timeframe", default="1h")
    parser.add_argument("--pause", type=float, default=0.2)
    parser.add_argument("--limit", type=int, default=0, help="Only the first N instruments")
    parser.add_argument("--force", action="store_true", help="Re-download even if data exists")
    parser.add_argument("--symbols", nargs="*", default=None)
    args = parser.parse_args(argv)

    settings = Settings()
    settings.ensure_directories()
    timeframe = Timeframe(args.timeframe)

    engine = create_db_engine(settings.database_path)
    apply_migrations(engine)
    store = ParquetStore(settings.data_dir)
    bar_engine = BarQueryEngine(store)
    registry = ProviderRegistry(settings)
    repository = InstrumentRepository(engine)
    service = MarketDataService(
        store=store,
        bar_engine=bar_engine,
        registry=registry,
        instruments=repository,
        ingest_runs=IngestRunRepository(engine),
        default_days=args.days,
        max_bars=settings.max_bars_per_request,
    )

    instruments = [
        instrument
        for instrument in repository.list_active()
        if args.symbols is None or instrument.symbol in set(args.symbols)
    ]
    if args.limit > 0:
        instruments = instruments[: args.limit]

    stats = IngestStats()
    started = time.perf_counter()
    total = len(instruments)
    print(f"ingesting {timeframe.value} for {total} instruments, {args.days} days")

    try:
        for index, instrument in enumerate(instruments, start=1):
            if not args.force and bar_engine.depth(instrument.id, timeframe).bars > 0:
                stats.skipped += 1
                print(f"[{index:3d}/{total}] {instrument.symbol:20s} skip (data present)")
                continue
            try:
                result = service.sync(instrument.id, timeframe, days=args.days)
            except Exception as exc:
                stats.failed += 1
                print(
                    f"[{index:3d}/{total}] {instrument.symbol:20s}"
                    f" FAILED {type(exc).__name__}: {exc}"
                )
                time.sleep(args.pause)
                continue
            stats.ok += 1
            stats.bars += result.rows_written
            if result.fallback:
                stats.fallback += 1
            marker = "fallback" if result.fallback else "ok"
            print(
                f"[{index:3d}/{total}] {instrument.symbol:20s} {marker:8s}"
                f" {result.provider:9s} {result.rows_written:5d} bars"
            )
            time.sleep(args.pause)
    finally:
        registry.close()
        bar_engine.close()
        engine.dispose()

    elapsed = time.perf_counter() - started
    print(
        f"\ndone in {elapsed:.1f}s: ok={stats.ok} fallback={stats.fallback} "
        f"skipped={stats.skipped} failed={stats.failed} bars={stats.bars}"
    )
    return 0 if stats.failed == 0 else 1


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
