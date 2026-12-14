"""Standalone interactive Telegram bot (long polling), see `docs/TELEGRAM.md`.

Start it from the repository root:

    .venv\\Scripts\\python.exe scripts\\telegram_bot.py

The bot is an auxiliary process: it reads the same SQLite/Parquet data as the API
and worker but never places orders and cannot bring the API/worker down. Ctrl+C
(or SIGTERM) stops it after the current long poll returns.
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from pathlib import Path
from types import FrameType

# `app` lives under backend/ and `sdk` at the repo root; the script may be
# launched from any CWD, so make both importable before touching app modules.
ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "backend", ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from app.core.config import Settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.data.db import create_db_engine  # noqa: E402
from app.data.migrations import apply_migrations  # noqa: E402
from app.services.telegram_bot import (  # noqa: E402
    DEFAULT_POLL_TIMEOUT_SECONDS,
    DEFAULT_REQUEST_TIMEOUT_SECONDS,
    HttpTelegramAPI,
    TelegramBot,
    TelegramCommands,
    parse_allowed_chat_ids,
)

logger = logging.getLogger(__name__)


def _install_stop_handler(stop_event: threading.Event) -> None:
    def _handle_stop(_signum: int, _frame: FrameType | None) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_stop)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="QuantDesk interactive Telegram bot (long polling, read-only).",
    )
    parser.add_argument(
        "--poll-timeout",
        type=float,
        default=DEFAULT_POLL_TIMEOUT_SECONDS,
        help="Telegram getUpdates long-poll timeout in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--request-timeout",
        type=float,
        default=DEFAULT_REQUEST_TIMEOUT_SECONDS,
        help="HTTP timeout for sendMessage/getUpdates (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    try:
        settings = Settings()
    except Exception:
        print(
            "Не удалось прочитать настройки: проверьте .env и переменные QUANTDESK_*.",
            file=sys.stderr,
        )
        return 2

    configure_logging(settings, filename="telegram-bot.log")

    token = (
        settings.telegram_bot_token.get_secret_value()
        if settings.telegram_bot_token is not None
        else ""
    )
    if not token:
        print(
            "QUANTDESK_TELEGRAM_BOT_TOKEN не задан — бот не запущен."
            " Задайте токен в .env (в git его хранить нельзя).",
            file=sys.stderr,
        )
        return 2

    try:
        allowed_chat_ids = parse_allowed_chat_ids(settings.telegram_chat_id)
    except ValueError:
        print(
            "QUANTDESK_TELEGRAM_CHAT_ID содержит нечисловое значение — бот не запущен.",
            file=sys.stderr,
        )
        return 2
    if not allowed_chat_ids:
        print(
            "QUANTDESK_TELEGRAM_CHAT_ID не задан — некому отвечать, бот не запущен."
            " Укажите один или несколько chat ID через запятую.",
            file=sys.stderr,
        )
        return 2

    settings.ensure_directories()
    engine = create_db_engine(settings.database_path)
    api: HttpTelegramAPI | None = None
    try:
        apply_migrations(engine)
        api = HttpTelegramAPI(
            token,
            api_base=settings.telegram_api_base,
            proxy=(
                settings.telegram_proxy.get_secret_value()
                if settings.telegram_proxy is not None
                else None
            ),
            request_timeout_seconds=args.request_timeout,
        )
        commands = TelegramCommands(
            settings=settings,
            engine=engine,
            allowed_chat_ids=allowed_chat_ids,
        )
        bot = TelegramBot(
            api=api,
            commands=commands,
            poll_timeout_seconds=args.poll_timeout,
        )
        stop_event = threading.Event()
        _install_stop_handler(stop_event)
        print(
            f"Telegram-бот запущен: {len(allowed_chat_ids)} разрешённых chat ID,"
            " команды /status /signals /scan. Ctrl+C — остановка."
        )
        try:
            return bot.run(stop_event)
        except KeyboardInterrupt:
            logger.info("telegram bot interrupted")
            return 0
    finally:
        if api is not None:
            api.close()
        engine.dispose()


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
