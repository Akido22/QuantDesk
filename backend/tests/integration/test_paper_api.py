from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from app.core.config import Settings
from app.data.db import create_db_engine
from app.data.migrations import apply_migrations
from app.data.parquet_store import ParquetStore
from app.main import create_app
from app.models.market import Bar, Timeframe
from app.repositories.instruments import InstrumentRepository


def seed(settings: Settings, engine: Engine) -> int:
    instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
    assert instrument is not None
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    bars = [
        Bar(
            instrument_id=instrument.id,
            ts=end - timedelta(hours=50 - index),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.0,
            volume=1000.0,
        )
        for index in range(50)
    ]
    ParquetStore(settings.data_dir).write_silver_bars(
        instrument_id=instrument.id,
        timeframe=Timeframe.H1,
        bars=bars,
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )
    return instrument.id


@pytest.fixture()
def paper_client(settings: Settings) -> Iterator[tuple[TestClient, int]]:
    settings.ensure_directories()
    engine = create_db_engine(settings.database_path)
    try:
        apply_migrations(engine)
        instrument_id = seed(settings, engine)
    finally:
        engine.dispose()
    with TestClient(create_app(settings)) as client:
        yield client, instrument_id


def test_account_requires_auth(paper_client: tuple[TestClient, int]) -> None:
    client, _ = paper_client
    assert client.get("/api/v1/paper/account").status_code == 401


def test_account_and_positions(
    paper_client: tuple[TestClient, int], auth_headers: dict[str, str]
) -> None:
    client, _ = paper_client
    account = client.get("/api/v1/paper/account", headers=auth_headers)
    assert account.status_code == 200, account.text
    body = account.json()
    assert body["mode"] == "paper"
    assert body["cash"] == pytest.approx(100_000.0)

    client, _ = paper_client
    positions = client.get("/api/v1/paper/positions", headers=auth_headers)
    assert positions.status_code == 200
    assert positions.json() == []


def test_place_order_and_history(
    paper_client: tuple[TestClient, int], auth_headers: dict[str, str]
) -> None:
    client, instrument_id = paper_client
    response = client.post(
        "/api/v1/paper/orders",
        headers=auth_headers,
        json={"instrument_id": instrument_id, "side": "buy", "qty": 10},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "filled"
    assert body["symbol"] == "MOEX:SBER"

    client, _ = paper_client
    positions = client.get("/api/v1/paper/positions", headers=auth_headers).json()
    assert positions[0]["qty"] == pytest.approx(10.0)

    orders = client.get("/api/v1/paper/orders", headers=auth_headers).json()
    assert orders[0]["id"] == body["id"]

    client, _ = paper_client
    account = client.get("/api/v1/paper/account", headers=auth_headers).json()
    assert account["cash"] < 100_000.0


def test_risk_limit_blocks_order(
    paper_client: tuple[TestClient, int], auth_headers: dict[str, str]
) -> None:
    client, instrument_id = paper_client
    update = client.put(
        "/api/v1/risk/limits",
        headers=auth_headers,
        json={"limits": [{"name": "max_order_notional", "value": 0, "action": "reject"}]},
    )
    assert update.status_code == 200, update.text

    blocked = client.post(
        "/api/v1/paper/orders",
        headers=auth_headers,
        json={"instrument_id": instrument_id, "side": "buy", "qty": 1},
    )
    assert blocked.status_code == 409, blocked.text
    payload = blocked.json()
    assert payload["order_id"] is not None
    assert payload["reasons"]

    orders = client.get("/api/v1/paper/orders", headers=auth_headers).json()
    assert orders[0]["status"] == "rejected"


def test_limits_are_readable(
    paper_client: tuple[TestClient, int], auth_headers: dict[str, str]
) -> None:
    client, _ = paper_client
    limits = client.get("/api/v1/risk/limits", headers=auth_headers)
    assert limits.status_code == 200
    names = {item["name"] for item in limits.json()}
    assert {"max_order_notional", "max_daily_loss", "max_leverage"} <= names


def test_unknown_limit_is_400(
    paper_client: tuple[TestClient, int], auth_headers: dict[str, str]
) -> None:
    client, _ = paper_client
    response = client.put(
        "/api/v1/risk/limits",
        headers=auth_headers,
        json={"limits": [{"name": "magic", "value": 1, "action": "reject"}]},
    )
    assert response.status_code == 400


def test_openapi_documents_paper(paper_client: tuple[TestClient, int]) -> None:
    client, _ = paper_client
    schema = client.get("/openapi.json").json()
    assert {
        "/api/v1/paper/account",
        "/api/v1/paper/positions",
        "/api/v1/paper/orders",
        "/api/v1/risk/limits",
    } <= set(schema["paths"])


def test_limit_order_lifecycle_via_api(
    paper_client: tuple[TestClient, int], auth_headers: dict[str, str]
) -> None:
    client, instrument_id = paper_client
    placed = client.post(
        "/api/v1/paper/orders",
        headers=auth_headers,
        json={
            "instrument_id": instrument_id,
            "side": "buy",
            "qty": 1,
            "order_type": "limit",
            "limit_price": 50.0,
        },
    )
    assert placed.status_code == 201, placed.text
    assert placed.json()["status"] == "pending"

    processed = client.post("/api/v1/paper/process", headers=auth_headers)
    assert processed.status_code == 200, processed.text
    assert processed.json() == {"filled": 0, "rejected": 0}

    account = client.get("/api/v1/paper/account", headers=auth_headers).json()
    assert account["cash"] == pytest.approx(100_000.0)
    assert client.get("/api/v1/paper/positions", headers=auth_headers).json() == []
