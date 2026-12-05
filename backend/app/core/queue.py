"""Shared huey queue (API enqueues, worker consumes).

One `SqliteHuey` instance per process, pointing at `<data>/huey.db`. Importing
this module is cheap; the file is created lazily by huey when a task is sent.
"""

from __future__ import annotations

from huey import SqliteHuey

from app.core.config import Settings

_queue: SqliteHuey | None = None


def get_queue() -> SqliteHuey:
    global _queue
    if _queue is None:
        settings = Settings()
        _queue = SqliteHuey(name="quantdesk", filename=str(settings.huey_db_path))
    return _queue


__all__ = ["get_queue"]
