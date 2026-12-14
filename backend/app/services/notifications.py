"""Notification channels for signals (SPEC FR-12).

M2 ships one real channel (Telegram, behind `QUANTDESK_TELEGRAM_ENABLED`) and one
stub. The stub is deliberate: the stage DoD asks for a Telegram delivery path,
but credentials are the operator's, so without them the notifier logs the exact
payload it would have sent and reports channel `stub` in the API response.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import Settings
from app.models.signals import SignalRecord

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 3500

#: One send attempt must fail fast: a stalled Telegram call used to hold the
#: screener (and therefore the whole batch of signals) for the default 10 s per
#: attempt. The connect phase gets an even tighter budget.
DEFAULT_TELEGRAM_TIMEOUT_SECONDS = 3.0
#: Bounded retry: two attempts per signal, not an unbounded retry loop.
DEFAULT_TELEGRAM_MAX_ATTEMPTS = 2
#: Process-local breaker: after this many failed *sends* skip delivery for
#: `DEFAULT_CIRCUIT_COOLDOWN_SECONDS` instead of stalling every signal in a batch.
DEFAULT_CIRCUIT_FAILURE_THRESHOLD = 3
DEFAULT_CIRCUIT_COOLDOWN_SECONDS = 60.0
#: Telegram/edge statuses worth another immediate attempt; 4xx are permanent.
TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True, slots=True)
class NotificationMessage:
    kind: str
    text: str


class NotificationChannel(Protocol):
    name: str

    def send(self, message: NotificationMessage) -> bool: ...

    def close(self) -> None: ...


class LogChannel:
    """Always-on local channel: the signal is visible in `logs/app.log`."""

    name = "log"

    def send(self, message: NotificationMessage) -> bool:
        logger.info("notification", extra={"kind": message.kind})
        return True

    def close(self) -> None:
        return None


class StubTelegramChannel:
    """Records what would be sent; used when Telegram is not configured."""

    name = "stub"

    def __init__(self, reason: str) -> None:
        self.reason = reason
        self.last_message: NotificationMessage | None = None

    def send(self, message: NotificationMessage) -> bool:
        self.last_message = message
        logger.info(
            "telegram stub: message not sent",
            extra={"reason": self.reason, "chars": len(message.text)},
        )
        return False

    def close(self) -> None:
        return None


class CircuitBreaker:
    """Process-local consecutive-failure breaker for one delivery channel.

    A batch of signals shares one notifier, so without a breaker every signal
    would pay the full timeout/retry budget while Telegram is unreachable. After
    `failure_threshold` consecutive failed sends the breaker opens and `allow()`
    returns False for `cooldown_seconds`. When the cooldown elapses one probe is
    allowed (failure count is kept at `failure_threshold - 1`, so a second
    failure re-opens immediately).
    """

    def __init__(
        self,
        *,
        failure_threshold: int = DEFAULT_CIRCUIT_FAILURE_THRESHOLD,
        cooldown_seconds: float = DEFAULT_CIRCUIT_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            msg = "failure_threshold must be >= 1"
            raise ValueError(msg)
        if cooldown_seconds < 0:
            msg = "cooldown_seconds must be >= 0"
            raise ValueError(msg)
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._consecutive_failures = 0
        self._open_until: float | None = None

    @property
    def is_open(self) -> bool:
        return self._open_until is not None and self._clock() < self._open_until

    def allow(self) -> bool:
        if self._open_until is None:
            return True
        if self._clock() < self._open_until:
            return False
        # Cooldown elapsed: half-open. One attempt gets through; if it fails,
        # the retained failure count re-opens the breaker immediately.
        self._open_until = None
        self._consecutive_failures = max(0, self._failure_threshold - 1)
        return True

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._open_until = None

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures < self._failure_threshold:
            return
        was_open = self.is_open
        self._open_until = self._clock() + self._cooldown_seconds
        if not was_open:
            logger.warning(
                "telegram circuit opened: skipping sends for %.0fs after %d consecutive failures",
                self._cooldown_seconds,
                self._consecutive_failures,
            )


class NullChannel:
    """Explicitly disabled delivery: used by the Telegram `/scan` command.

    The screener still persists signals, but a bot-initiated pass must never fan
    out its own Telegram notifications (that would notify the operator about a
    scan they just triggered and could recurse into another scan).
    """

    name = "disabled"

    def send(self, message: NotificationMessage) -> bool:
        return False

    def close(self) -> None:
        return None


class TelegramChannel:
    name = "telegram"

    def __init__(
        self,
        *,
        bot_token: str,
        chat_id: str,
        api_base: str = TELEGRAM_API,
        proxy: str | None = None,
        timeout_seconds: float = DEFAULT_TELEGRAM_TIMEOUT_SECONDS,
        max_attempts: int = DEFAULT_TELEGRAM_MAX_ATTEMPTS,
        circuit_failure_threshold: int = DEFAULT_CIRCUIT_FAILURE_THRESHOLD,
        circuit_cooldown_seconds: float = DEFAULT_CIRCUIT_COOLDOWN_SECONDS,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._chat_id = chat_id
        # `httpx.Timeout` applies per network phase; a tight connect budget keeps
        # an unroutable api.telegram.org from stalling the caller.
        self._client = httpx.Client(
            base_url=f"{api_base.rstrip('/')}/bot{bot_token}",
            proxy=proxy,
            timeout=httpx.Timeout(
                timeout_seconds,
                connect=min(1.5, timeout_seconds),
                pool=min(1.5, timeout_seconds),
            ),
            transport=transport,
        )
        self._max_attempts = max(1, max_attempts)
        self._breaker = CircuitBreaker(
            failure_threshold=circuit_failure_threshold,
            cooldown_seconds=circuit_cooldown_seconds,
            clock=clock,
        )

    @property
    def is_circuit_open(self) -> bool:
        return self._breaker.is_open

    def send(self, message: NotificationMessage) -> bool:
        if not self._breaker.allow():
            logger.debug("telegram send skipped: circuit breaker is open")
            return False

        payload = {
            "chat_id": self._chat_id,
            "text": message.text[:MAX_MESSAGE_LENGTH],
            "disable_web_page_preview": True,
        }
        for attempt in range(1, self._max_attempts + 1):
            try:
                response = self._client.post("/sendMessage", json=payload)
            except httpx.HTTPError as exc:
                # Never log the exception text: the URL contains the bot token.
                logger.warning(
                    "telegram send failed",
                    extra={"error": type(exc).__name__, "attempt": attempt},
                )
                continue
            if response.status_code < 400:
                self._breaker.record_success()
                return True
            retryable = response.status_code in TRANSIENT_STATUS_CODES
            logger.warning(
                "telegram rejected the message",
                extra={
                    "status": response.status_code,
                    "attempt": attempt,
                    "retryable": retryable,
                },
            )
            if not retryable:
                break
        self._breaker.record_failure()
        return False

    def close(self) -> None:
        self._client.close()


class Notifier:
    def __init__(self, channels: list[NotificationChannel]) -> None:
        self._channels = channels

    @property
    def primary_channel(self) -> str:
        return self._channels[0].name if self._channels else "none"

    @property
    def channel_names(self) -> list[str]:
        return [channel.name for channel in self._channels]

    def notify(self, message: NotificationMessage) -> tuple[bool, str]:
        """Send to every channel; report the primary channel result and its name.

        The log channel is always last and always succeeds, so the returned
        boolean describes the *delivery* channel (Telegram or the stub), not the
        local log line.
        """
        if not self._channels:
            return False, "none"
        primary_delivered = self._channels[0].send(message)
        for channel in self._channels[1:]:
            channel.send(message)
        return primary_delivered, self._channels[0].name

    def close(self) -> None:
        for channel in self._channels:
            channel.close()


def primary_chat_id(raw: str) -> str:
    """First chat ID from the comma/semicolon/whitespace separated chat list.

    `QUANTDESK_TELEGRAM_CHAT_ID` doubles as the bot allow-list, so it may contain
    several IDs; signal notifications go to the first one.
    """
    for token in re.split(r"[,;\s]+", raw.strip()):
        if token:
            return token
    return raw.strip()


def build_notifier(settings: Settings) -> Notifier:
    primary: NotificationChannel
    if (
        settings.telegram_enabled
        and settings.telegram_bot_token is not None
        and settings.telegram_chat_id
    ):
        primary = TelegramChannel(
            bot_token=settings.telegram_bot_token.get_secret_value(),
            chat_id=primary_chat_id(settings.telegram_chat_id),
            api_base=settings.telegram_api_base,
            proxy=(
                settings.telegram_proxy.get_secret_value()
                if settings.telegram_proxy is not None
                else None
            ),
        )
    else:
        reason = (
            "QUANTDESK_TELEGRAM_ENABLED=false"
            if not settings.telegram_enabled
            else "QUANTDESK_TELEGRAM_BOT_TOKEN / QUANTDESK_TELEGRAM_CHAT_ID are not set"
        )
        primary = StubTelegramChannel(reason)
    return Notifier([primary, LogChannel()])


def disabled_notifier() -> Notifier:
    """Return a notifier that records nothing: delivery is explicitly off."""
    return Notifier([NullChannel()])


def format_signal_message(signal: SignalRecord) -> str:
    side = signal.side.value.upper()
    entry = f"{signal.entry:.6g}" if signal.entry is not None else "n/a"
    stop = f"{signal.stop:.6g}" if signal.stop is not None else "n/a"
    take = f"{signal.take:.6g}" if signal.take is not None else "n/a"
    reasons = "; ".join(signal.reasons[:3])
    return (
        f"{side} {signal.symbol} {signal.timeframe.value}\n"
        f"strategy: {signal.strategy_name}\n"
        f"entry {entry} · stop {stop} · take {take}\n"
        f"confidence {signal.confidence:.2f}\n"
        f"why: {reasons}"
    )
