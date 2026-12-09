from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.data.db import create_db_engine
from app.data.migrations import apply_migrations
from app.data.parquet_store import ParquetStore
from app.main import create_app
from app.models.market import Bar, Timeframe
from app.repositories.instruments import InstrumentRepository
from tests.support import login

START = datetime(2026, 1, 1, tzinfo=UTC)


def trigger_bars(instrument_id: int) -> list[Bar]:
    bars = [
        Bar(
            instrument_id=instrument_id,
            ts=START + timedelta(hours=index),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.0,
            volume=1000.0,
        )
        for index in range(80)
    ]
    bars.append(
        Bar(
            instrument_id=instrument_id,
            ts=START + timedelta(hours=80),
            open=100.0,
            high=121.0,
            low=99.0,
            close=120.0,
            volume=5000.0,
        )
    )
    return bars


@pytest.fixture()
def signals_client(settings: Settings) -> Iterator[TestClient]:
    settings.ensure_directories()
    engine = create_db_engine(settings.database_path)
    try:
        apply_migrations(engine)
        instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
        assert instrument is not None
        store = ParquetStore(settings.data_dir)
        store.write_silver_bars(
            instrument_id=instrument.id,
            timeframe=Timeframe.H1,
            bars=trigger_bars(instrument.id),
            source="test",
            is_delayed=False,
            volume_unit="shares",
        )
    finally:
        engine.dispose()

    with TestClient(create_app(settings)) as client:
        yield client


def test_strategies_are_listed(signals_client: TestClient, auth_headers: dict[str, str]) -> None:
    response = signals_client.get("/api/v1/strategies", headers=auth_headers)
    assert response.status_code == 200
    strategies = {item["key"]: item for item in response.json()}
    assert set(strategies) == {
        "ema_cross",
        "rsi_reversion",
        "bollinger_breakout",
        "donchian_breakout",
        "macd_trend",
        "ml",
    }
    assert strategies["ema_cross"]["params"]["fast"] == 20
    assert strategies["ema_cross"]["description"]


def test_strategies_require_auth(signals_client: TestClient) -> None:
    assert signals_client.get("/api/v1/strategies").status_code == 401


def test_screener_run_creates_a_signal(
    signals_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = signals_client.post(
        "/api/v1/screener/run",
        headers=auth_headers,
        json={"timeframe": "1h", "strategies": ["ema_cross"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["instruments_scanned"] == 1
    assert body["strategies_run"] == 1
    assert body["signals_created"] == 1
    assert body["notification_channel"] == "stub"
    assert body["notifications_sent"] == 0
    assert body["duration_ms"] > 0

    signal = body["signals"][0]
    assert signal["symbol"] == "MOEX:SBER"
    assert signal["strategy_key"] == "ema_cross"
    assert signal["side"] == "buy"
    assert signal["status"] == "new"
    assert signal["entry"] > signal["stop"]
    assert signal["take"] > signal["entry"]
    assert signal["reasons"]


def test_screener_requires_auth(signals_client: TestClient) -> None:
    response = signals_client.post("/api/v1/screener/run", json={"timeframe": "1h"})
    assert response.status_code == 401


def test_unknown_strategy_is_a_400(
    signals_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = signals_client.post(
        "/api/v1/screener/run",
        headers=auth_headers,
        json={"timeframe": "1h", "strategies": ["astrology"]},
    )
    assert response.status_code == 400
    assert "astrology" in response.json()["detail"]


def test_second_screener_run_is_deduplicated(
    signals_client: TestClient, auth_headers: dict[str, str]
) -> None:
    payload = {"timeframe": "1h", "strategies": ["ema_cross"]}
    first = signals_client.post("/api/v1/screener/run", headers=auth_headers, json=payload)
    second = signals_client.post("/api/v1/screener/run", headers=auth_headers, json=payload)

    assert first.json()["signals_created"] == 1
    assert second.json()["signals_created"] == 0
    assert second.json()["signals_skipped"] == 1


def test_signals_can_be_listed_and_filtered(
    signals_client: TestClient, auth_headers: dict[str, str]
) -> None:
    signals_client.post(
        "/api/v1/screener/run",
        headers=auth_headers,
        json={"timeframe": "1h", "strategies": ["ema_cross"]},
    )

    all_signals = signals_client.get("/api/v1/signals", headers=auth_headers)
    assert all_signals.status_code == 200
    records = all_signals.json()
    assert len(records) == 1
    record = records[0]

    by_status = signals_client.get(
        "/api/v1/signals", headers=auth_headers, params={"status": "new"}
    )
    assert len(by_status.json()) == 1

    by_strategy = signals_client.get(
        "/api/v1/signals", headers=auth_headers, params={"strategy_id": record["strategy_id"]}
    )
    assert len(by_strategy.json()) == 1

    by_instrument = signals_client.get(
        "/api/v1/signals",
        headers=auth_headers,
        params={"instrument_id": record["instrument_id"]},
    )
    assert len(by_instrument.json()) == 1

    empty = signals_client.get(
        "/api/v1/signals", headers=auth_headers, params={"status": "expired"}
    )
    assert empty.json() == []


def test_signal_can_be_acknowledged(
    signals_client: TestClient, auth_headers: dict[str, str]
) -> None:
    run = signals_client.post(
        "/api/v1/screener/run",
        headers=auth_headers,
        json={"timeframe": "1h", "strategies": ["ema_cross"]},
    ).json()
    signal_id = run["signals"][0]["id"]

    acknowledged = signals_client.post(
        f"/api/v1/signals/{signal_id}/acknowledge", headers=auth_headers
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["status"] == "acknowledged"

    again = signals_client.post(f"/api/v1/signals/{signal_id}/acknowledge", headers=auth_headers)
    assert again.status_code == 404


def test_notification_status_reports_the_stub(
    signals_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = signals_client.get("/api/v1/notifications/status", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["channel"] == "stub"
    assert body["channels"] == ["stub", "log"]
    assert body["telegram_enabled"] is False
    assert body["telegram_configured"] is False


def test_openapi_documents_the_signal_contract(signals_client: TestClient) -> None:
    schema = signals_client.get("/openapi.json").json()
    assert {
        "/api/v1/strategies",
        "/api/v1/screener/run",
        "/api/v1/signals",
        "/api/v1/signals/{signal_id}/acknowledge",
        "/api/v1/notifications/status",
    } <= set(schema["paths"])


def test_login_is_still_the_same_admin(signals_client: TestClient) -> None:
    headers = login(signals_client)
    assert headers["Authorization"].startswith("Bearer ")
