"""Structured JSON logging with rotation (SPEC §7 «Наблюдаемость»).

No third-party logging dependency: the stdlib formatter is enough and keeps the
dependency surface small (see docs/adr/ADR-001-stack.md).

Secrets must never reach a log record (SPEC §12, backend/AGENTS.md): only the
message and an explicit whitelist of fields are serialised.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Final

from app.core.config import Settings

_HANDLER_MARKER: Final = "_quantdesk_handler"
_MAX_BYTES: Final = 10 * 1024 * 1024
_BACKUP_COUNT: Final = 5


class JsonFormatter(logging.Formatter):
    """One JSON object per line, UTC timestamps, no free-form `extra` leakage."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(
    settings: Settings, *, console: bool = True, filename: str = "app.log"
) -> None:
    """Install JSON handlers on the root logger. Safe to call more than once.

    Each process passes its own `filename`: two `RotatingFileHandler`s writing to
    one file would race on rotation.
    """
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARKER, False):
            root.removeHandler(handler)
            handler.close()

    formatter = JsonFormatter()

    file_handler = RotatingFileHandler(
        Path(settings.log_dir) / filename,
        maxBytes=_MAX_BYTES,
        backupCount=_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    setattr(file_handler, _HANDLER_MARKER, True)
    root.addHandler(file_handler)

    if console:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        setattr(stream_handler, _HANDLER_MARKER, True)
        root.addHandler(stream_handler)

    # uvicorn installs its own handlers; keep a single JSON stream in the app log.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
