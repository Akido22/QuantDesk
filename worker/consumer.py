"""Worker entry point: `python -m worker.consumer`.

Starts the huey consumer (thread worker — no fork on Windows) and a heartbeat
thread. Applies pending migrations first, so the worker also works when started
before the API.
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from types import FrameType

from huey.consumer import Consumer

from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.queue import get_queue
from app.data.db import create_db_engine
from app.data.migrations import apply_migrations
from app.repositories.locks import LockRepository
from worker.heartbeat import HeartbeatSender
from worker.jobs import register_jobs

logger = logging.getLogger(__name__)


def main() -> int:
    settings = Settings()
    configure_logging(settings, filename="worker.log")
    settings.ensure_directories()

    engine = create_db_engine(settings.database_path)
    apply_migrations(engine)

    lock_repository = LockRepository(engine)
    heartbeat = HeartbeatSender(
        lock_repository,
        owner=f"worker:{os.getpid()}",
        ttl_seconds=settings.worker_heartbeat_ttl_seconds,
    )
    stop_event = threading.Event()
    heartbeat_thread = threading.Thread(
        target=heartbeat.run_forever,
        args=(stop_event,),
        name="worker-heartbeat",
        daemon=True,
    )
    heartbeat_thread.start()

    queue = get_queue()
    register_jobs(queue)

    try:
        Consumer(queue, workers=1, worker_type="thread").run()
    except KeyboardInterrupt:
        logger.info("worker interrupted")
    finally:
        stop_event.set()
        heartbeat_thread.join(timeout=2)
        heartbeat.release()
        engine.dispose()
        logger.info("worker stopped")
    return 0


def _handle_sigterm(signum: int, frame: FrameType | None) -> None:
    del signum, frame
    raise KeyboardInterrupt


if __name__ == "__main__":  # pragma: no cover - process entry point
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sigterm)
    sys.exit(main())
