from __future__ import annotations

import logging

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.models.market import Timeframe
from app.models.signals import SignalRecord, SignalSide
from app.services.notifications import (
    CircuitBreaker,
    LogChannel,
    NotificationMessage,
    Notifier,
    NullChannel,
    StubTelegramChannel,
    TelegramChannel,
    build_notifier,
    disabled_notifier,
    format_signal_message,
    primary_chat_id,
)


def make_signal(**overrides: object) -> SignalRecord:
    values: dict[str, object] = {
        "id": 7,
        "strategy_id": 1,
        "strategy_key": "ema_cross",
        "strategy_name": "EMA cross",
        "instrument_id": 3,
        "symbol": "MOEX:SBER",
        "timeframe": Timeframe.H1,
        "side": SignalSide.BUY,
        "entry": 286.75,
        "stop": 282.15,
        "take": 295.95,
        "confidence": 0.72,
        "reasons": ("EMA20 crossed above EMA50", "ATR14=2.30"),
        "status": "new",
        "created_at": "2026-12-01T10:00:00+00:00",
        "expires_at": "2026-12-02T10:00:00+00:00",
    }
    values.update(overrides)
    return SignalRecord(**values)  # type: ignore[arg-type]


def test_signal_message_contains_the_actionable_fields() -> None:
    text = format_signal_message(make_signal())
    assert "BUY MOEX:SBER 1h" in text
    assert "EMA cross" in text
    assert "entry 286.75" in text
    assert "stop 282.15" in text
    assert "take 295.95" in text
    assert "confidence 0.72" in text
    assert "EMA20 crossed above EMA50" in text


def test_signal_message_truncates_to_three_reasons() -> None:
    text = format_signal_message(make_signal(reasons=("one", "two", "three", "four", "five")))
    assert "four" not in text


def test_stub_channel_records_the_message() -> None:
    stub = StubTelegramChannel("test")
    assert stub.send(NotificationMessage(kind="signal", text="hello")) is False
    assert stub.last_message is not None
    assert stub.last_message.text == "hello"


def test_log_channel_always_succeeds() -> None:
    assert LogChannel().send(NotificationMessage(kind="signal", text="x")) is True


def test_notifier_reports_the_primary_channel(settings: Settings) -> None:
    notifier = build_notifier(settings)
    try:
        delivered, channel = notifier.notify(NotificationMessage(kind="signal", text="x"))
    finally:
        notifier.close()
    assert delivered is False
    assert channel == "stub"
    assert notifier.channel_names == ["stub", "log"]


def test_notifier_uses_telegram_when_configured() -> None:
    settings = Settings(
        _env_file=None,
        secret_key=SecretStr("test-secret-key-that-is-long-enough-32-plus"),
        admin_email="admin@quantdesk.test",
        admin_password=SecretStr("test-admin-password"),
        telegram_enabled=True,
        telegram_bot_token=SecretStr("123456:fake-token"),
        telegram_chat_id="42",
    )
    notifier = build_notifier(settings)
    try:
        assert notifier.primary_channel == "telegram"
        assert notifier.channel_names == ["telegram", "log"]
    finally:
        notifier.close()


def test_telegram_enabled_without_credentials_stays_a_stub() -> None:
    settings = Settings(
        _env_file=None,
        secret_key=SecretStr("test-secret-key-that-is-long-enough-32-plus"),
        admin_email="admin@quantdesk.test",
        admin_password=SecretStr("test-admin-password"),
        telegram_enabled=True,
    )
    notifier = build_notifier(settings)
    try:
        assert notifier.primary_channel == "stub"
    finally:
        notifier.close()


def test_telegram_channel_posts_to_the_bot_api() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"ok": True})

    channel = TelegramChannel(
        bot_token="123:abc",
        chat_id="42",
        transport=httpx.MockTransport(handler),
    )
    try:
        assert channel.send(NotificationMessage(kind="signal", text="hi")) is True
    finally:
        channel.close()

    assert len(captured) == 1
    assert "/bot123:abc/sendMessage" in str(captured[0].url)
    payload = captured[0].read().decode("utf-8")
    assert '"chat_id":"42"' in payload or '"chat_id": "42"' in payload
    assert "hi" in payload


def test_telegram_channel_reports_rejection() -> None:
    channel = TelegramChannel(
        bot_token="1:x",
        chat_id="42",
        transport=httpx.MockTransport(lambda request: httpx.Response(400, json={"ok": False})),
    )
    try:
        assert channel.send(NotificationMessage(kind="signal", text="hi")) is False
    finally:
        channel.close()


def test_telegram_channel_survives_network_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network")

    channel = TelegramChannel(bot_token="1:x", chat_id="42", transport=httpx.MockTransport(handler))
    try:
        assert channel.send(NotificationMessage(kind="signal", text="hi")) is False
    finally:
        channel.close()


def test_notifier_without_channels(settings: Settings) -> None:
    notifier = Notifier([])
    assert notifier.primary_channel == "none"
    assert notifier.notify(NotificationMessage(kind="signal", text="x")) == (False, "none")


def test_disabled_notifier_never_delivers() -> None:
    notifier = disabled_notifier()
    try:
        assert notifier.channel_names == ["disabled"]
        assert notifier.notify(NotificationMessage(kind="signal", text="x")) == (False, "disabled")
    finally:
        notifier.close()


def test_primary_chat_id_takes_the_first_entry_of_a_list() -> None:
    assert primary_chat_id("42, -100123; 7") == "42"
    assert primary_chat_id("  -100123  ") == "-100123"
    assert primary_chat_id("") == ""


def test_null_channel_is_a_no_op() -> None:
    assert NullChannel().send(NotificationMessage(kind="signal", text="x")) is False


def test_telegram_channel_retries_a_timeout_then_gives_up() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        raise httpx.ReadTimeout("timed out", request=request)

    channel = TelegramChannel(
        bot_token="1:x",
        chat_id="42",
        timeout_seconds=0.01,
        max_attempts=2,
        transport=httpx.MockTransport(handler),
    )
    try:
        assert channel.send(NotificationMessage(kind="signal", text="hi")) is False
    finally:
        channel.close()
    assert len(requests) == 2


def test_telegram_channel_retries_a_transient_status_until_success() -> None:
    statuses = iter([503, 200])
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(next(statuses), json={"ok": True})

    channel = TelegramChannel(
        bot_token="1:x",
        chat_id="42",
        max_attempts=2,
        transport=httpx.MockTransport(handler),
    )
    try:
        assert channel.send(NotificationMessage(kind="signal", text="hi")) is True
    finally:
        channel.close()
    assert len(requests) == 2


def test_telegram_channel_does_not_retry_a_permanent_rejection() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(400, json={"ok": False})

    channel = TelegramChannel(
        bot_token="1:x",
        chat_id="42",
        max_attempts=3,
        transport=httpx.MockTransport(handler),
    )
    try:
        assert channel.send(NotificationMessage(kind="signal", text="hi")) is False
    finally:
        channel.close()
    assert len(requests) == 1


def test_telegram_circuit_breaker_skips_sends_after_repeated_failures() -> None:
    now = [100.0]
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        raise httpx.ConnectError("no network", request=request)

    channel = TelegramChannel(
        bot_token="1:x",
        chat_id="42",
        max_attempts=2,
        circuit_failure_threshold=2,
        circuit_cooldown_seconds=30.0,
        transport=httpx.MockTransport(handler),
        clock=lambda: now[0],
    )
    try:
        assert channel.send(NotificationMessage(kind="signal", text="one")) is False
        assert channel.send(NotificationMessage(kind="signal", text="two")) is False
        assert channel.is_circuit_open is True
        # Open circuit: no HTTP call, no timeout penalty.
        assert channel.send(NotificationMessage(kind="signal", text="three")) is False
        assert len(requests) == 4
    finally:
        channel.close()


def test_telegram_circuit_breaker_recovers_after_cooldown() -> None:
    now = [100.0]
    failing = [True]
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if failing[0]:
            raise httpx.ConnectError("no network", request=request)
        return httpx.Response(200, json={"ok": True})

    channel = TelegramChannel(
        bot_token="1:x",
        chat_id="42",
        max_attempts=1,
        circuit_failure_threshold=1,
        circuit_cooldown_seconds=30.0,
        transport=httpx.MockTransport(handler),
        clock=lambda: now[0],
    )
    try:
        assert channel.send(NotificationMessage(kind="signal", text="one")) is False
        assert channel.is_circuit_open is True
        now[0] += 31.0
        failing[0] = False
        assert channel.send(NotificationMessage(kind="signal", text="two")) is True
        assert len(requests) == 2
    finally:
        channel.close()


def test_circuit_breaker_logs_the_open_transition_once(caplog: pytest.LogCaptureFixture) -> None:
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=30.0, clock=lambda: 0.0)
    with caplog.at_level(logging.WARNING):
        breaker.record_failure()
        breaker.record_failure()
        breaker.record_failure()
    messages = [
        record.getMessage() for record in caplog.records if "circuit opened" in record.getMessage()
    ]
    assert len(messages) == 1
