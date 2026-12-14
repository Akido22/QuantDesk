"""Interactive Telegram bot: `/status`, `/signals`, `/scan` (long polling).

This module is transport-only around the Telegram Bot API plus read-only calls
into the existing services. It never places orders and never touches live
trading: `/scan` persists screener signals exactly like a manual screener pass,
but with delivery disabled (`disabled_notifier`) so a bot command cannot trigger
another round of Telegram notifications.

Security policy (also documented in `docs/TELEGRAM.md`):

* the bot only answers chat IDs listed in `QUANTDESK_TELEGRAM_CHAT_ID`
  (comma/semicolon/whitespace separated); every other chat is ignored and logged;
* without a token or without an allowed chat the process refuses to start;
* bot token, request URLs and raw HTTP exception text are never logged.

The bot is a separate process started by `scripts/telegram_bot.py`; it does not
import or modify the API/worker path and cannot crash them.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Protocol, cast

import httpx
from sqlalchemy import Engine

from app.core.clock import utc_now
from app.core.config import Settings
from app.data.duckdb_query import BarQueryEngine
from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from app.repositories.instruments import InstrumentRepository
from app.repositories.locks import LockRepository
from app.repositories.signals import SignalRepository
from app.repositories.strategies import StrategyRepository
from app.services.notifications import Notifier, disabled_notifier
from app.services.screener import ScreenerService
from app.services.status import StatusService

logger = logging.getLogger(__name__)

TELEGRAM_API: Final = "https://api.telegram.org"
MAX_MESSAGE_LENGTH: Final = 3500
DEFAULT_POLL_TIMEOUT_SECONDS: Final = 10.0
DEFAULT_REQUEST_TIMEOUT_SECONDS: Final = 15.0
#: Another poller or an active webhook makes `getUpdates` answer 409.
CONFLICT_BACKOFF_SECONDS: Final = 30.0
MAX_ERROR_BACKOFF_SECONDS: Final = 60.0
#: `/scan` may create signals; keep the same lock the worker screener uses so a
#: manual pass cannot race the scheduled one.
SCREENER_LOCK: Final = "screener:auto"
SCREENER_LOCK_TTL: Final = timedelta(minutes=10)
#: Simple per-chat abuse guard: a scan is expensive (DuckDB over the universe).
SCAN_MIN_INTERVAL_SECONDS: Final = 30.0

HELP_TEXT: Final = (
    "Команды QuantDesk:\n"
    "/status — состояние сервиса, версия, worker и режим торговли\n"
    "/signals — последние 5 сохранённых сигналов\n"
    "/scan — один прогон скринера по H1 без Telegram-уведомлений\n"
    "/help — эта справка\n\n"
    "Бот отвечает только разрешённым chat_id. Live-торговля через бота недоступна."
)


class TelegramAPIError(RuntimeError):
    """The Bot API answered with an error envelope; never contains the token."""

    def __init__(self, status_code: int, description: str) -> None:
        super().__init__(f"telegram api error {status_code}: {description}")
        self.status_code = status_code
        self.description = description


class TelegramConflictError(TelegramAPIError):
    """409: another process/webhook is consuming updates."""


class TelegramAuthError(TelegramAPIError):
    """401/404: the token is invalid or the bot was deleted."""


@dataclass(frozen=True, slots=True)
class BotUpdate:
    update_id: int
    chat_id: int
    text: str


class TelegramApi(Protocol):
    def get_updates(self, *, offset: int, timeout_seconds: float) -> list[BotUpdate]: ...

    def send_message(self, *, chat_id: int, text: str) -> bool: ...

    def close(self) -> None: ...


def _description(payload: dict[str, Any]) -> str:
    raw = payload.get("description")
    return str(raw)[:200] if raw is not None else "request failed"


class HttpTelegramAPI:
    """Thin httpx client for `getUpdates` / `sendMessage`."""

    def __init__(
        self,
        bot_token: str,
        *,
        api_base: str = TELEGRAM_API,
        proxy: str | None = None,
        request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=f"{api_base.rstrip('/')}/bot{bot_token}",
            proxy=proxy,
            timeout=httpx.Timeout(
                request_timeout_seconds,
                connect=min(3.0, request_timeout_seconds),
                pool=min(3.0, request_timeout_seconds),
            ),
            transport=transport,
        )

    def get_updates(self, *, offset: int, timeout_seconds: float) -> list[BotUpdate]:
        poll_timeout = max(5.0, timeout_seconds + 5.0)
        response = self._client.post(
            "/getUpdates",
            json={
                "offset": offset,
                "timeout": max(1, int(timeout_seconds)),
                "allowed_updates": ["message"],
            },
            timeout=httpx.Timeout(connect=3.0, read=poll_timeout, write=5.0, pool=3.0),
        )
        payload = self._decode(response)
        self._raise_for_response(response, payload)
        result = payload.get("result")
        if not isinstance(result, list):
            return []

        updates: list[BotUpdate] = []
        for item in result:
            if not isinstance(item, dict):
                continue
            update_id = item.get("update_id")
            message = item.get("message")
            if not isinstance(update_id, int) or not isinstance(message, dict):
                continue
            chat = message.get("chat")
            text = message.get("text")
            if not isinstance(chat, dict) or not isinstance(text, str):
                continue
            chat_id = chat.get("id")
            if not isinstance(chat_id, int):
                continue
            updates.append(BotUpdate(update_id=update_id, chat_id=chat_id, text=text))
        return updates

    def send_message(self, *, chat_id: int, text: str) -> bool:
        response = self._client.post(
            "/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text[:MAX_MESSAGE_LENGTH],
                "disable_web_page_preview": True,
            },
        )
        payload = self._decode(response)
        self._raise_for_response(response, payload)
        return True

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _decode(response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError:
            raise TelegramAPIError(response.status_code, "invalid JSON response") from None
        if not isinstance(payload, dict):
            raise TelegramAPIError(response.status_code, "unexpected JSON response")
        return cast(dict[str, Any], payload)

    @staticmethod
    def _raise_for_response(response: httpx.Response, payload: dict[str, Any]) -> None:
        if response.status_code == 409:
            raise TelegramConflictError(response.status_code, _description(payload))
        if response.status_code in {401, 404}:
            raise TelegramAuthError(response.status_code, _description(payload))
        if response.status_code >= 400 or payload.get("ok") is False:
            raise TelegramAPIError(response.status_code, _description(payload))


def parse_allowed_chat_ids(raw: str | None) -> frozenset[int]:
    """Parse `QUANTDESK_TELEGRAM_CHAT_ID`; comma-separated IDs are allowed.

    Group chats have negative IDs, so a leading `-` is valid.
    """
    if raw is None or not raw.strip():
        return frozenset()
    identifiers: set[int] = set()
    for token in re.split(r"[,;\s]+", raw.strip()):
        if not token:
            continue
        try:
            identifiers.add(int(token))
        except ValueError as exc:
            raise ValueError(
                "QUANTDESK_TELEGRAM_CHAT_ID must contain numeric chat IDs only"
            ) from exc
    return frozenset(identifiers)


def parse_command(text: str) -> tuple[str, str]:
    """Split `/status@MyBot extra` into `('/status', 'extra')`."""
    stripped = text.strip()
    if not stripped.startswith("/"):
        return "", ""
    head, _separator, remainder = stripped.partition(" ")
    command = head.split("@", 1)[0].casefold()
    if command in {"", "/"}:
        return "", ""
    return command, remainder.strip()


class TelegramCommands:
    """Authenticated command dispatcher; one instance per bot process."""

    def __init__(
        self,
        *,
        settings: Settings,
        engine: Engine,
        allowed_chat_ids: frozenset[int],
        started_at: datetime | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not allowed_chat_ids:
            msg = "at least one allowed Telegram chat id is required"
            raise ValueError(msg)
        self._settings = settings
        self._engine = engine
        self._allowed_chat_ids = allowed_chat_ids
        self._started_at = started_at or utc_now()
        self._clock = clock
        self._last_scan_at: dict[int, float] = {}

    @property
    def allowed_chat_ids(self) -> frozenset[int]:
        return self._allowed_chat_ids

    def handle(self, chat_id: int, text: str) -> str | None:
        """Return the reply text, or `None` when the message must be ignored."""
        if chat_id not in self._allowed_chat_ids:
            # Do not answer: an unknown chat must not learn that the bot exists.
            logger.warning(
                "telegram command rejected from unauthorized chat",
                extra={"chat_id": chat_id},
            )
            return None

        command, _argument = parse_command(text)
        if not command:
            return None
        try:
            if command in {"/start", "/help"}:
                return HELP_TEXT
            if command == "/status":
                return self._status_text()
            if command == "/signals":
                return self._signals_text()
            if command == "/scan":
                return self._scan_text(chat_id)
            return f"Неизвестная команда {command}.\n\n{HELP_TEXT}"
        except Exception:
            logger.exception(
                "telegram command failed",
                extra={"command": command, "chat_id": chat_id},
            )
            return "Команда не выполнена: внутренняя ошибка. Подробности — в logs/telegram-bot.log."

    # -- command handlers ---------------------------------------------------

    def _status_text(self) -> str:
        report = StatusService(
            settings=self._settings,
            locks=LockRepository(self._engine),
            started_at=self._started_at,
        ).build()
        lines = [
            f"QuantDesk {report.version} ({report.env})",
            f"состояние: {report.status}, готовность: {'да' if report.ready else 'нет'}",
            f"схема: {report.schema_version or 'n/a'}"
            f", миграций в ожидании: {report.pending_migrations}",
        ]
        for component in report.components:
            detail = f" — {component.detail}" if component.detail else ""
            lines.append(f"• {component.name}: {component.status}{detail}")
        lines.append(f"торговый режим: {report.trading_mode}")
        live_state = "разрешена" if report.live_trading_enabled else "выключена"
        lines.append(f"live-торговля: {live_state} (бот не выставляет ордера)")
        return "\n".join(lines)

    def _signals_text(self) -> str:
        records = SignalRepository(self._engine).list(limit=5)
        if not records:
            return "Сохранённых сигналов нет."
        lines = ["Последние сигналы (до 5, новые сверху):"]
        for record in records:
            lines.append(
                f"#{record.id} {record.side.value.upper()} {record.symbol}"
                f" {record.timeframe.value} · {record.created_at} · {record.strategy_key}"
            )
        return "\n".join(lines)

    def _scan_text(self, chat_id: int) -> str:
        now = self._clock()
        last_scan = self._last_scan_at.get(chat_id)
        if last_scan is not None and now - last_scan < SCAN_MIN_INTERVAL_SECONDS:
            remaining = max(1, int(SCAN_MIN_INTERVAL_SECONDS - (now - last_scan)))
            return f"Сканирование уже запускалось недавно. Повторите через {remaining} с."

        locks = LockRepository(self._engine)
        owner = f"telegram-scan:{os.getpid()}"
        if not locks.acquire(SCREENER_LOCK, owner, SCREENER_LOCK_TTL):
            return "Сканирование уже выполняется (worker или другой процесс). Попробуйте позже."

        bar_engine: BarQueryEngine | None = None
        notifier: Notifier | None = None
        try:
            bar_engine = BarQueryEngine(ParquetStore(self._settings.data_dir))
            # Delivery must not fire: the operator triggered this pass explicitly.
            notifier = disabled_notifier()
            outcome = ScreenerService(
                bar_engine=bar_engine,
                instruments=InstrumentRepository(self._engine),
                strategies=StrategyRepository(self._engine),
                signals=SignalRepository(self._engine),
                notifier=notifier,
                cooldown_hours=self._settings.screener_cooldown_hours,
                signal_ttl_hours=self._settings.screener_signal_ttl_hours,
                max_bars=self._settings.screener_max_bars,
            ).run(Timeframe.H1, now=datetime.now(UTC))
        finally:
            if notifier is not None:
                notifier.close()
            if bar_engine is not None:
                bar_engine.close()
            locks.release(SCREENER_LOCK, owner)

        self._last_scan_at[chat_id] = self._clock()
        return (
            f"Скан H1 завершён за {outcome.duration_ms:.0f} мс\n"
            f"инструментов: {outcome.instruments_scanned}\n"
            f"стратегий: {outcome.strategies_run}\n"
            f"новых сигналов: {outcome.signals_created}\n"
            f"пропущено по cooldown: {outcome.signals_skipped}\n"
            f"ошибок: {outcome.errors}\n"
            "Уведомления в Telegram не отправлялись (notifier disabled)."
        )


class TelegramBot:
    """Long-polling loop. Any Telegram/network failure is logged, never raised."""

    def __init__(
        self,
        *,
        api: TelegramApi,
        commands: TelegramCommands,
        poll_timeout_seconds: float = DEFAULT_POLL_TIMEOUT_SECONDS,
        conflict_backoff_seconds: float = CONFLICT_BACKOFF_SECONDS,
    ) -> None:
        self._api = api
        self._commands = commands
        self._poll_timeout_seconds = max(1.0, poll_timeout_seconds)
        self._conflict_backoff_seconds = conflict_backoff_seconds

    def run(self, stop_event: threading.Event) -> int:
        """Poll until `stop_event` is set; returns a process exit code."""
        offset = 0
        backoff = 1.0
        logger.info(
            "telegram bot started",
            extra={
                "allowed_chats": len(self._commands.allowed_chat_ids),
                "poll_timeout_seconds": self._poll_timeout_seconds,
            },
        )
        while not stop_event.is_set():
            try:
                updates = self._api.get_updates(
                    offset=offset,
                    timeout_seconds=self._poll_timeout_seconds,
                )
            except TelegramConflictError:
                logger.warning(
                    "telegram getUpdates conflict (409): a webhook or another bot"
                    " instance is polling; retrying in %.0fs",
                    self._conflict_backoff_seconds,
                )
                stop_event.wait(self._conflict_backoff_seconds)
                continue
            except TelegramAuthError:
                logger.error("telegram rejected the bot token; stopping the poller")
                return 1
            except TelegramAPIError as exc:
                logger.warning(
                    "telegram getUpdates rejected",
                    extra={"status": exc.status_code},
                )
                stop_event.wait(backoff)
                backoff = min(backoff * 2.0, MAX_ERROR_BACKOFF_SECONDS)
                continue
            except httpx.TimeoutException:
                # Long-poll deadline: normal when no updates arrive.
                continue
            except httpx.HTTPError as exc:
                logger.warning(
                    "telegram poll failed",
                    extra={"error": type(exc).__name__},
                )
                stop_event.wait(backoff)
                backoff = min(backoff * 2.0, MAX_ERROR_BACKOFF_SECONDS)
                continue

            backoff = 1.0
            for update in updates:
                if stop_event.is_set():
                    break
                offset = max(offset, update.update_id + 1)
                reply = self._commands.handle(update.chat_id, update.text)
                if reply is None:
                    continue
                try:
                    self._api.send_message(chat_id=update.chat_id, text=reply)
                except TelegramAPIError as exc:
                    logger.warning(
                        "telegram reply rejected",
                        extra={"status": exc.status_code, "chat_id": update.chat_id},
                    )
                except httpx.HTTPError as exc:
                    logger.warning(
                        "telegram reply failed",
                        extra={"error": type(exc).__name__, "chat_id": update.chat_id},
                    )
        logger.info("telegram bot stopped")
        return 0
