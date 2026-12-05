"""Synthetic demo bars for an offline install (SPEC §17: demo mode is mandatory).

Writes a deterministic random walk for every instrument that has no data yet,
through the real bronze -> silver pipeline with `source="demo"`. Real provider
data is never overwritten: the script skips an instrument as soon as any bronze
or silver exists for the 1h timeframe.

Usage:

    python -m scripts.seed_demo_data --days 180
"""

from __future__ import annotations

import argparse
import hashlib
import math
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.data.db import create_db_engine
from app.data.migrations import apply_migrations
from app.data.parquet_store import ParquetStore
from app.models.market import Bar, InstrumentRef, ProviderCapabilities, SourceSpec, Timeframe
from app.repositories.instruments import InstrumentRepository
from app.services.provider_selection import to_instrument_ref

BASE_PRICES: dict[str, float] = {
    "MOEX:SBER": 250.0,
    "YF:AAPL": 350.0,
    "YF:EURUSD=X": 1.09,
    "BINANCE:BTCUSDT": 60_000.0,
}
DEFAULT_BASE_PRICE = 100.0


def _seed_for(symbol: str) -> int:
    return int(hashlib.sha256(symbol.encode("utf-8")).hexdigest()[:8], 16)


def _in_session(moment: datetime, asset_class: str) -> bool:
    if asset_class == "crypto":
        return True
    if asset_class == "forex":
        return moment.weekday() < 5
    if asset_class in {"ru_stocks", "us_stocks"}:
        return moment.weekday() < 5 and 8 <= moment.hour < 18
    return True


def synthetic_hourly_bars(
    instrument: InstrumentRef, *, days: int = 180, now: datetime | None = None
) -> list[Bar]:
    reference = (now or datetime.now(UTC)).replace(minute=0, second=0, microsecond=0)
    start = reference - timedelta(days=days)
    rng = random.Random(_seed_for(instrument.symbol))
    price = BASE_PRICES.get(instrument.symbol, DEFAULT_BASE_PRICE)
    volatility = 0.004 if instrument.asset_class == "crypto" else 0.0015
    bars: list[Bar] = []
    moment = start
    while moment <= reference:
        if _in_session(moment, instrument.asset_class):
            drift = rng.gauss(0.0, volatility)
            open_price = price
            close_price = max(open_price * math.exp(drift), 0.0001)
            high = max(open_price, close_price) * (1.0 + abs(rng.gauss(0.0, volatility / 2)))
            low = min(open_price, close_price) * (1.0 - abs(rng.gauss(0.0, volatility / 2)))
            volume = None if instrument.asset_class == "forex" else float(rng.randint(500, 50_000))
            bars.append(
                Bar(
                    instrument_id=instrument.id,
                    ts=moment,
                    open=round(open_price, 5),
                    high=round(high, 5),
                    low=round(low, 5),
                    close=round(close_price, 5),
                    volume=volume,
                    is_closed=True,
                )
            )
            price = close_price
        moment += timedelta(hours=1)
    return bars


def demo_source() -> SourceSpec:
    return SourceSpec(
        provider="demo",
        provider_symbol="DEMO",
        priority=10,
        is_primary=True,
        history_from=None,
        capabilities=ProviderCapabilities(timeframes=(Timeframe.H1, Timeframe.D1), delayed=True),
    )


def seed(data_dir: Path, database_path: Path, *, days: int = 180) -> dict[str, int]:
    engine = create_db_engine(database_path)
    try:
        apply_migrations(engine)
        store = ParquetStore(data_dir)
        repository = InstrumentRepository(engine)
        summary: dict[str, int] = {}
        for record in repository.list_active():
            instrument = to_instrument_ref(record)
            if store.has_silver(instrument.id, Timeframe.H1) or store.bronze_files(
                instrument.id, Timeframe.H1
            ):
                summary[instrument.symbol] = 0
                continue
            bars = synthetic_hourly_bars(instrument, days=days)
            if not bars:
                summary[instrument.symbol] = 0
                continue
            store.write_bronze(
                instrument_id=instrument.id,
                timeframe=Timeframe.H1,
                provider="demo",
                provider_symbol="DEMO",
                bars=bars,
                volume_unit="unavailable" if instrument.asset_class == "forex" else "base",
                is_delayed=True,
            )
            store.rebuild_silver(instrument.id, Timeframe.H1, [demo_source()])
            summary[instrument.symbol] = len(bars)
        return summary
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed synthetic demo bars (no API keys needed).")
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--db", type=Path, default=Path("data/quantdesk.db"))
    args = parser.parse_args(argv)

    summary = seed(args.data_dir, args.db, days=args.days)
    if not summary:
        print("No instruments found: run the migrations first (start the app once).")
        return 1
    for symbol, rows in summary.items():
        state = f"{rows} bars" if rows else "skipped (data already present)"
        print(f"{symbol:18s} {state}")
    print("Demo seed finished.")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
