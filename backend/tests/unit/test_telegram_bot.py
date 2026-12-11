from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import Engine

from app.core.config import Settings
from app.models.market import Timeframe
from app.models.signals import ScreenerOutcome, SignalSide
from app.repositories.instruments import InstrumentRepository
from app.repositories.locks import LockRepository
from app.repositories.signals import SignalRepository
from app.repositories.strategies import StrategyRepository
from app.services import telegram_bot as telegram_bot_module
from app.services.notifications import Notifier
from app.services.telegram_bot import (
    HELP_TEXT,
    BotUpdate,
    HttpTelegramAPI,
    TelegramAPIError,
    TelegramAuthError,
    TelegramBot,
    TelegramCommands,
    TelegramConflictError,
    parse_allowed_chat_ids,
    parse_command,
)

ALLOWED_CHAT = 42
OTHER_CHAT = 99


def make_commands(settings: Settings, engine: Engine) -> TelegramCommands:
    return TelegramCommands(
        settings=settings,
        engine=engine,
        allowed_chat_ids=frozenset({ALLOWED_CHAT}),
    )


def insert_signal(
    engine: Engine,
    *,
    side: SignalSide = SignalSide.BUY,
) -> int:
    instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
    strategy = StrategyRepository(engine).get_by_key("ema_cross")
    assert instrument is not None
    assert strategy is not None
    return SignalRepository(engine).insert(
        strategy_id=strategy.id,
        instrument_id=instrument.id,
        timeframe=Timeframe.H1,
        side=side,
        entry=286.75,
        stop=282.15,
        take=295.95,
        confidence=0.72,
        reasons=("EMA20 crossed above EMA50",),
        expires_at=None,
    )


def test_parse_allowed_chat_ids_accepts_lists_and_group_ids() -> None:
    assert parse_allowed_chat_ids("42, -100123; 7\n8") == frozenset({42, -100123, 7, 8})
    assert parse_allowed_chat_ids(None) == frozenset()
    assert parse_allowed_chat_ids("  ") == frozenset()


def test_parse_allowed_chat_ids_rejects_non_numeric_values() -> None:
    with pytest.raises(ValueError, match="numeric"):
        parse_allowed_chat_ids("42, not-a-chat")


def test_parse_command_strips_bot_suffix_and_arguments() -> None:
    assert parse_command(" /status@QuantDeskBot ") == ("/status", "")
    assert parse_command("/scan extra") == ("/scan", "extra")
    assert parse_command("hello") == ("", "")


def test_unauthorized_chat_gets_no_reply(settings: Settings, engine: Engine) -> None:
    commands = make_commands(settings, engine)
    assert commands.handle(OTHER_CHAT, "/status") is None


def test_start_and_help_return_the_command_list(settings: Settings, engine: Engine) -> None:
    commands = make_commands(settings, engine)
    assert commands.handle(ALLOWED_CHAT, "/start") == HELP_TEXT
    assert commands.handle(ALLOWED_CHAT, "/help") == HELP_TEXT


def test_status_reports_version_mode_and_no_live_orders(settings: Settings, engine: Engine) -> None:
    commands = make_commands(settings, engine)
    reply = commands.handle(ALLOWED_CHAT, "/status")
    assert reply is not None
    assert "QuantDesk 0.3.6" in reply
    assert "торговый режим: paper" in reply
    assert "live-торговля: выключена" in reply
    assert "• worker:" in reply


def test_signals_lists_only_the_five_newest(settings: Settings, engine: Engine) -> None:
    first_id = insert_signal(engine)
    for _ in range(5):
        insert_signal(engine)
    commands = make_commands(settings, engine)

    reply = commands.handle(ALLOWED_CHAT, "/signals")

    assert reply is not None
    assert reply.startswith("Последние сигналы")
    assert reply.count("#") == 5
    assert f"#{first_id} " not in reply
    assert "BUY MOEX:SBER 1h" in reply


def test_signals_reports_an_empty_table(settings: Settings, engine: Engine) -> None:
    commands = make_commands(settings, engine)
    assert commands.handle(ALLOWED_CHAT, "/signals") == "Сохранённых сигналов нет."


def test_scan_uses_a_disabled_notifier(
    settings: Settings,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Notifier] = {}

    class FakeScreener:
        def run(self, timeframe: Timeframe, *, now: datetime | None = None) -> ScreenerOutcome:
            assert timeframe is Timeframe.H1
            return ScreenerOutcome(
                timeframe=timeframe,
                instruments_scanned=2,
                strategies_run=1,
                signals_created=1,
                signals_skipped=0,
                errors=0,
                duration_ms=12.5,
                notifications_sent=0,
                notification_channel="disabled",
            )

    def fake_factory(**kwargs: object) -> FakeScreener:
        notifier = kwargs.get("notifier")
        assert isinstance(notifier, Notifier)
        captured["notifier"] = notifier
        return FakeScreener()

    monkeypatch.setattr(telegram_bot_module, "ScreenerService", fake_factory)
    commands = make_commands(settings, engine)

    reply = commands.handle(ALLOWED_CHAT, "/scan")

    assert reply is not None
    assert "новых сигналов: 1" in reply
    assert "notifier disabled" in reply
    assert captured["notifier"].channel_names == ["disabled"]


def test_scan_refuses_when_the_screener_lock_is_held(
    settings: Settings,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_factory(**kwargs: object) -> object:
        raise AssertionError("screener must not start while the lock is held")

    monkeypatch.setattr(telegram_bot_module, "ScreenerService", unexpected_factory)
    LockRepository(engine).acquire("screener:auto", "worker:test", timedelta(minutes=5))
    commands = make_commands(settings, engine)

    reply = commands.handle(ALLOWED_CHAT, "/scan")

    assert reply is not None
    assert "уже выполняется" in reply


def test_scan_rate_limits_the_same_chat(
    settings: Settings,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeScreener:
        def run(self, timeframe: Timeframe, *, now: datetime | None = None) -> ScreenerOutcome:
            return ScreenerOutcome(
                timeframe=timeframe,
                instruments_scanned=1,
                strategies_run=1,
                signals_created=0,
                signals_skipped=0,
                errors=0,
                duration_ms=1.0,
                notifications_sent=0,
                notification_channel="disabled",
            )

    monkeypatch.setattr(telegram_bot_module, "ScreenerService", lambda **kwargs: FakeScreener())
    now = [1000.0]
    commands = TelegramCommands(
        settings=settings,
        engine=engine,
        allowed_chat_ids=frozenset({ALLOWED_CHAT}),
        clock=lambda: now[0],
    )

    assert commands.handle(ALLOWED_CHAT, "/scan") is not None
    second = commands.handle(ALLOWED_CHAT, "/scan")
    assert second is not None
    assert "Повторите через" in second


class FakeAPI:
    def __init__(
        self,
        *,
        stop_event: threading.Event,
        updates: list[BotUpdate] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._stop_event = stop_event
        self._updates = list(updates or [])
        self._error = error
        self._calls = 0
        self.sent: list[tuple[int, str]] = []
        self.closed = False

    def get_updates(self, *, offset: int, timeout_seconds: float) -> list[BotUpdate]:
        self._calls += 1
        if self._calls == 1 and self._error is not None:
            raise self._error
        if self._updates:
            batch = self._updates
            self._updates = []
            return batch
        self._stop_event.set()
        return []

    def send_message(self, *, chat_id: int, text: str) -> bool:
        self.sent.append((chat_id, text))
        return True

    def close(self) -> None:
        self.closed = True


def test_bot_loop_answers_an_update_and_stops(settings: Settings, engine: Engine) -> None:
    stop_event = threading.Event()
    api = FakeAPI(
        stop_event=stop_event,
        updates=[BotUpdate(update_id=11, chat_id=ALLOWED_CHAT, text="/help")],
    )
    commands = make_commands(settings, engine)
    bot = TelegramBot(api=api, commands=commands, poll_timeout_seconds=1.0)

    assert bot.run(stop_event) == 0
    assert api.sent == [(ALLOWED_CHAT, HELP_TEXT)]


def test_bot_loop_survives_a_long_poll_timeout(settings: Settings, engine: Engine) -> None:
    stop_event = threading.Event()
    api = FakeAPI(
        stop_event=stop_event,
        error=httpx.ReadTimeout("long poll deadline"),
    )
    commands = make_commands(settings, engine)
    bot = TelegramBot(api=api, commands=commands, poll_timeout_seconds=1.0)

    assert bot.run(stop_event) == 0
    assert api.sent == []


def test_bot_loop_backs_off_on_conflict(settings: Settings, engine: Engine) -> None:
    stop_event = threading.Event()
    api = FakeAPI(
        stop_event=stop_event,
        error=TelegramConflictError(409, "Conflict: terminated by other getUpdates"),
    )
    commands = make_commands(settings, engine)
    bot = TelegramBot(
        api=api,
        commands=commands,
        poll_timeout_seconds=1.0,
        conflict_backoff_seconds=0.0,
    )

    assert bot.run(stop_event) == 0


def test_bot_loop_stops_on_an_invalid_token(settings: Settings, engine: Engine) -> None:
    stop_event = threading.Event()
    api = FakeAPI(
        stop_event=stop_event,
        error=TelegramAuthError(401, "Unauthorized"),
    )
    commands = make_commands(settings, engine)
    bot = TelegramBot(api=api, commands=commands, poll_timeout_seconds=1.0)

    assert bot.run(stop_event) == 1


def test_http_api_parses_updates_and_skips_non_text_messages() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.read()))
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": [
                    {
                        "update_id": 5,
                        "message": {"chat": {"id": 42}, "text": "/status"},
                    },
                    {"update_id": 6, "edited_message": {"chat": {"id": 42}}},
                ],
            },
        )

    api = HttpTelegramAPI("123:secret-token", transport=httpx.MockTransport(handler))
    try:
        updates = api.get_updates(offset=4, timeout_seconds=10.0)
    finally:
        api.close()

    assert updates == [BotUpdate(update_id=5, chat_id=42, text="/status")]
    assert seen[0]["offset"] == 4
    assert seen[0]["timeout"] == 10


def test_http_api_maps_409_to_conflict_without_leaking_the_token() -> None:
    api = HttpTelegramAPI(
        "123:secret-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                409,
                json={"ok": False, "description": "Conflict: terminated by other getUpdates"},
            )
        ),
    )
    try:
        with pytest.raises(TelegramConflictError) as error:
            api.get_updates(offset=0, timeout_seconds=1.0)
    finally:
        api.close()

    assert "123:secret-token" not in str(error.value)


def test_http_api_maps_401_and_500_to_errors() -> None:
    api = HttpTelegramAPI(
        "123:secret-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(401, json={"ok": False, "description": "Unauthorized"})
        ),
    )
    try:
        with pytest.raises(TelegramAuthError):
            api.send_message(chat_id=42, text="hi")
    finally:
        api.close()

    generic = HttpTelegramAPI(
        "123:secret-token",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(500, json={"ok": False, "description": "boom"})
        ),
    )
    try:
        with pytest.raises(TelegramAPIError):
            generic.send_message(chat_id=42, text="hi")
    finally:
        generic.close()


def test_script_refuses_to_start_without_a_token(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import scripts.telegram_bot as bot_script

    monkeypatch.setattr(bot_script, "Settings", lambda: settings)
    assert bot_script.main([]) == 2
    assert "QUANTDESK_TELEGRAM_BOT_TOKEN" in capsys.readouterr().err


def test_script_refuses_to_start_without_an_allowed_chat(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import scripts.telegram_bot as bot_script

    configured = settings.model_copy(update={"telegram_bot_token": SecretStr("123456:fake-token")})
    monkeypatch.setattr(bot_script, "Settings", lambda: configured)
    assert bot_script.main([]) == 2
    assert "QUANTDESK_TELEGRAM_CHAT_ID" in capsys.readouterr().err
