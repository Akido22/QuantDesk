"""Notification channels for signals (SPEC FR-12).

M2 ships one real channel (Telegram, behind `QUANTDESK_TELEGRAM_ENABLED`) and one
stub. The stub is deliberate: the stage DoD asks for a Telegram delivery path,
but credentials are the operator's, so without them the notifier logs the exact
payload it would have sent and reports channel `stub` in the API response.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import Settings
from app.models.signals import SignalRecord

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 3500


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


class TelegramChannel:
    name = "telegram"

    def __init__(
        self,
        *,
        bot_token: str,
        chat_id: str,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._chat_id = chat_id
        self._client = httpx.Client(
            base_url=f"{TELEGRAM_API}/bot{bot_token}",
            timeout=timeout_seconds,
            transport=transport,
        )

    def send(self, message: NotificationMessage) -> bool:
        try:
            response = self._client.post(
                "/sendMessage",
                json={
                    "chat_id": self._chat_id,
                    "text": message.text[:MAX_MESSAGE_LENGTH],
                    "disable_web_page_preview": True,
                },
            )
        except httpx.HTTPError as exc:
            logger.warning("telegram send failed", extra={"error": type(exc).__name__})
            return False
        if response.status_code >= 400:
            logger.warning("telegram rejected the message", extra={"status": response.status_code})
            return False
        return True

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


def build_notifier(settings: Settings) -> Notifier:
    primary: NotificationChannel
    if (
        settings.telegram_enabled
        and settings.telegram_bot_token is not None
        and settings.telegram_chat_id
    ):
        primary = TelegramChannel(
            bot_token=settings.telegram_bot_token.get_secret_value(),
            chat_id=settings.telegram_chat_id,
        )
    else:
        reason = (
            "QUANTDESK_TELEGRAM_ENABLED=false"
            if not settings.telegram_enabled
            else "QUANTDESK_TELEGRAM_BOT_TOKEN / QUANTDESK_TELEGRAM_CHAT_ID are not set"
        )
        primary = StubTelegramChannel(reason)
    return Notifier([primary, LogChannel()])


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
