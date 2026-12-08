"""Job functions and their huey registration.

Jobs are plain functions so they can be tested without a broker; `register_jobs`
attaches them to the queue instance the consumer owns.

In M0 the only job is a no-op: the queue itself is what this stage proves.
Backtest and optimization jobs arrive in M3–M4.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime

import huey as huey_module
from huey import crontab

from app.core.clock import to_iso, utc_now

logger = logging.getLogger(__name__)


def echo_job(payload: str = "") -> str:
    """Placeholder CPU-bound job (the future backtest entry point)."""
    logger.info("job echoed", extra={"payload": payload})
    return payload


def maintenance_tick(now: datetime | None = None) -> str:
    """Placeholder periodic job: proves the scheduler runs. Returns an ISO timestamp."""
    timestamp = to_iso(now or utc_now())
    logger.info("maintenance tick", extra={"ts": timestamp})
    return timestamp


def register_jobs(queue: huey_module.Huey) -> None:
    """Register tasks on `queue`. Called once by the consumer."""
    # Importing registers the optimization task on the shared queue.
    from app.services import optimization_queue  # noqa: F401

    @queue.task(retries=2, retry_delay=5)
    def echo(payload: str = "") -> str:
        return echo_job(payload)

    @queue.periodic_task(crontab(minute="*/5"))
    def periodic_maintenance() -> str:
        return maintenance_tick()

    @queue.periodic_task(crontab(minute="*"))
    def process_paper_pending() -> None:
        from app.core.config import Settings
        from app.data.db import create_db_engine
        from app.data.migrations import apply_migrations
        from app.services.paper_factory import build_paper_service

        settings = Settings()
        engine = create_db_engine(settings.database_path)
        try:
            apply_migrations(engine)
            build_paper_service(settings, engine).process_pending_orders()
        finally:
            engine.dispose()

    from app.core.config import Settings as _Settings

    _refresh_minutes = _Settings().market_refresh_minutes
    _refresh_schedule = (
        crontab(minute="*") if _refresh_minutes == 1 else crontab(minute=f"*/{_refresh_minutes}")
    )

    @queue.periodic_task(_refresh_schedule)
    def refresh_market_data() -> dict[str, int]:
        """Refresh existing 15m/1h partitions; never creates new ones."""
        from datetime import UTC, datetime, timedelta

        from app.core.config import Settings
        from app.data.db import create_db_engine
        from app.data.duckdb_query import BarQueryEngine
        from app.data.migrations import apply_migrations
        from app.data.parquet_store import ParquetStore
        from app.data.providers.registry import ProviderRegistry
        from app.models.market import Timeframe
        from app.repositories.ingest_runs import IngestRunRepository
        from app.repositories.instruments import InstrumentRepository
        from app.repositories.locks import LockRepository
        from app.services.market_data import MarketDataService

        settings = Settings()
        if not settings.market_refresh_enabled:
            return {"synced": 0, "failed": 0}
        engine = create_db_engine(settings.database_path)
        locks = LockRepository(engine)
        owner = f"market-refresh:{os.getpid()}"
        try:
            if not locks.acquire("market:refresh", owner, timedelta(minutes=10)):
                logger.info("market refresh skipped: another cycle is running")
                return {"synced": 0, "failed": 0}
        except Exception:
            engine.dispose()
            raise
        registry = ProviderRegistry(settings)
        try:
            apply_migrations(engine)
            store = ParquetStore(settings.data_dir)
            bar_engine = BarQueryEngine(store)
            repository = InstrumentRepository(engine)
            service = MarketDataService(
                store=store,
                bar_engine=bar_engine,
                registry=registry,
                instruments=repository,
                ingest_runs=IngestRunRepository(engine),
                default_days=settings.market_refresh_days,
                max_bars=settings.max_bars_per_request,
            )
            synced = 0
            failed = 0
            for instrument in repository.list_active():
                for timeframe in (Timeframe.M15, Timeframe.H1):
                    depth = bar_engine.depth(instrument.id, timeframe)
                    if depth.bars == 0:
                        continue
                    try:
                        service.sync(
                            instrument.id,
                            timeframe,
                            days=settings.market_refresh_days,
                            now=datetime.now(UTC),
                        )
                        synced += 1
                    except Exception:
                        failed += 1
                        logger.exception(
                            "market refresh failed",
                            extra={"instrument": instrument.symbol, "timeframe": timeframe.value},
                        )
            logger.info("market refresh finished", extra={"synced": synced, "failed": failed})
            return {"synced": synced, "failed": failed}
        finally:
            locks.release("market:refresh", owner)
            registry.close()
            engine.dispose()

    _screener_minutes = _Settings().screener_auto_minutes
    _screener_schedule = (
        crontab(minute="*") if _screener_minutes == 1 else crontab(minute=f"*/{_screener_minutes}")
    )

    @queue.periodic_task(_screener_schedule)
    def run_screener_auto() -> dict[str, int]:
        """Run the built-in screener over all instruments and notify."""
        from datetime import UTC, datetime, timedelta

        from app.core.config import Settings
        from app.data.db import create_db_engine
        from app.data.duckdb_query import BarQueryEngine
        from app.data.migrations import apply_migrations
        from app.data.parquet_store import ParquetStore
        from app.models.market import Timeframe
        from app.repositories.instruments import InstrumentRepository
        from app.repositories.locks import LockRepository
        from app.repositories.signals import SignalRepository
        from app.repositories.strategies import StrategyRepository
        from app.services.notifications import build_notifier
        from app.services.screener import ScreenerService

        settings = Settings()
        if not settings.screener_auto_enabled:
            return {"signals": 0, "errors": 0}
        engine = create_db_engine(settings.database_path)
        locks = LockRepository(engine)
        owner = f"screener-auto:{os.getpid()}"
        try:
            if not locks.acquire("screener:auto", owner, timedelta(minutes=10)):
                logger.info("auto screener skipped: another cycle is running")
                return {"signals": 0, "errors": 0}
        except Exception:
            engine.dispose()
            raise
        notifier = build_notifier(settings)
        try:
            apply_migrations(engine)
            service = ScreenerService(
                bar_engine=BarQueryEngine(ParquetStore(settings.data_dir)),
                instruments=InstrumentRepository(engine),
                strategies=StrategyRepository(engine),
                signals=SignalRepository(engine),
                notifier=notifier,
                cooldown_hours=settings.screener_cooldown_hours,
                signal_ttl_hours=settings.screener_signal_ttl_hours,
                max_bars=settings.screener_max_bars,
            )
            outcome = service.run(Timeframe.H1, now=datetime.now(UTC))
            logger.info(
                "auto screener finished",
                extra={
                    "created": outcome.signals_created,
                    "skipped": outcome.signals_skipped,
                    "errors": outcome.errors,
                },
            )
            return {
                "signals": outcome.signals_created,
                "skipped": outcome.signals_skipped,
                "errors": outcome.errors,
            }
        finally:
            notifier.close()
            locks.release("screener:auto", owner)
            engine.dispose()
