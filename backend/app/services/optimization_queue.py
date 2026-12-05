"""Huey task: run one walk-forward optimization in the worker process.

The task builds its own engine/service so it does not depend on API state. It
survives an API restart because the job row and the queue message are on disk.
"""

from __future__ import annotations

import logging

from app.core.queue import get_queue

logger = logging.getLogger(__name__)

queue = get_queue()


@queue.task(retries=0)  # type: ignore[untyped-decorator]
def run_optimization_job(job_id: int) -> None:
    # Lazy imports keep the queue module light (worker startup, tests).
    from app.core.config import Settings
    from app.data.db import create_db_engine
    from app.data.migrations import apply_migrations
    from app.services.optimization_factory import build_optimization_service

    settings = Settings()
    settings.ensure_directories()
    engine = create_db_engine(settings.database_path)
    try:
        apply_migrations(engine)
        service = build_optimization_service(settings, engine)
        service.run(job_id)
    finally:
        engine.dispose()


__all__ = ["run_optimization_job"]
