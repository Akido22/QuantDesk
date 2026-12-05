from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.logging import JsonFormatter, configure_logging


@pytest.fixture()
def root_logger_guard() -> Iterator[None]:
    root = logging.getLogger()
    saved = list(root.handlers)
    saved_level = root.level
    try:
        yield
    finally:
        for handler in list(root.handlers):
            if handler not in saved:
                root.removeHandler(handler)
                handler.close()
        root.setLevel(saved_level)


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        secret_key=SecretStr("test-secret-key-that-is-long-enough-32-plus"),
        admin_email="admin@quantdesk.test",
        admin_password=SecretStr("test-admin-password"),
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
    )


def test_json_formatter_has_required_fields() -> None:
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    payload = json.loads(JsonFormatter().format(record))
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["msg"] == "hello world"
    assert payload["ts"].endswith("+00:00")


def test_formatter_does_not_leak_extra_fields() -> None:
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="login",
        args=(),
        exc_info=None,
    )
    record.password = "super-secret"
    payload = json.loads(JsonFormatter().format(record))
    assert "password" not in payload
    assert "super-secret" not in json.dumps(payload)


def test_configure_logging_writes_json_lines(settings: Settings, root_logger_guard: None) -> None:
    configure_logging(settings, console=False)
    logging.getLogger("app.test").info("first")
    logging.getLogger("app.test").info("second")

    log_path = settings.log_dir / "app.log"
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert [json.loads(line)["msg"] for line in lines] == ["first", "second"]


def test_configure_logging_does_not_duplicate_handlers(
    settings: Settings, root_logger_guard: None
) -> None:
    configure_logging(settings, console=True)
    configure_logging(settings, console=True)

    quantdesk_handlers = [
        handler
        for handler in logging.getLogger().handlers
        if hasattr(handler, "_quantdesk_handler")
    ]
    assert len(quantdesk_handlers) == 2  # file + console, not four

    logging.getLogger("app.test").info("once")
    lines = (settings.log_dir / "app.log").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1


def test_configure_logging_creates_log_dir(settings: Settings, root_logger_guard: None) -> None:
    assert not settings.log_dir.exists()
    configure_logging(settings, console=False)
    assert settings.log_dir.is_dir()
