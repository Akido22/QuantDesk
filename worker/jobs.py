"""Job functions and their huey registration.

Jobs are plain functions so they can be tested without a broker; `register_jobs`
attaches them to the queue instance the consumer owns.

In M0 the only job is a no-op: the queue itself is what this stage proves.
Backtest and optimization jobs arrive in M3–M4.
"""

from __future__ import annotations

import logging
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
