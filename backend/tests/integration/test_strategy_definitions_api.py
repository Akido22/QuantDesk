from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.data.parquet_store import ParquetStore
from app.main import create_app
from app.models.market import Bar, Timeframe
from tests.support import make_bars

RULES = [
    {"kind": "ema", "params": [10], "condition": "price_above"},
    {"kind": "rsi", "params": [14], "condition": "above", "value": 50},
]


@pytest.fixture()
def strategy_client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as client:
        yield client


def sber_id(client: TestClient, headers: dict[str, str]) -> int:
    instruments = client.get("/api/v1/instruments", headers=headers).json()
    return int(next(item["id"] for item in instruments if item["symbol"] == "MOEX:SBER"))


def create_body(instrument_id: int, **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "name": "EMA + RSI",
        "instrument_id": instrument_id,
        "provider": None,
        "timeframe": "1h",
        "mode": "signal",
        "min_matches": 2,
        "require_no_conflict": True,
        "direction": "both",
        "rules": RULES,
    }
    body.update(overrides)
    return body


def test_create_list_update_delete(
    strategy_client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    instrument_id = sber_id(strategy_client, auth_headers)
    created = strategy_client.post(
        "/api/v1/strategies/definitions",
        headers=auth_headers,
        json=create_body(instrument_id),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["instrument_symbol"] == "MOEX:SBER"
    assert body["rules"][0]["kind"] == "ema"
    definition_id = body["id"]

    listed = strategy_client.get("/api/v1/strategies/definitions", headers=auth_headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [definition_id]

    patched = strategy_client.patch(
        f"/api/v1/strategies/definitions/{definition_id}",
        headers=auth_headers,
        json={"name": "EMA + RSI v2", "min_matches": 2},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "EMA + RSI v2"

    deleted = strategy_client.delete(
        f"/api/v1/strategies/definitions/{definition_id}", headers=auth_headers
    )
    assert deleted.status_code == 204
    missing = strategy_client.get(
        f"/api/v1/strategies/definitions/{definition_id}", headers=auth_headers
    )
    assert missing.status_code == 404


def test_scan_returns_a_buy_on_trending_bars(
    strategy_client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    instrument_id = sber_id(strategy_client, auth_headers)
    store = ParquetStore(settings.data_dir)
    bars = make_bars(instrument_id, start=datetime(2026, 1, 1, tzinfo=UTC))
    last = bars[-1]
    bars.append(
        Bar(
            instrument_id=instrument_id,
            ts=last.ts + timedelta(hours=1),
            open=last.close,
            high=last.close,
            low=1.0,
            close=1.0,
            volume=1.0,
            is_closed=False,
        )
    )
    store.write_silver_bars(
        instrument_id=instrument_id,
        timeframe=Timeframe.H1,
        bars=bars,
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )
    created = strategy_client.post(
        "/api/v1/strategies/definitions",
        headers=auth_headers,
        json=create_body(instrument_id),
    )
    assert created.status_code == 201
    scan = strategy_client.post(
        f"/api/v1/strategies/definitions/{created.json()['id']}/scan",
        headers=auth_headers,
    )
    assert scan.status_code == 200, scan.text
    payload = scan.json()
    assert payload["side"] == "buy"
    assert payload["matches"] == 2
    assert payload["entry"] > payload["stop"]
    assert payload["source"] == "test"


def test_validation_rejects_one_rule_and_bad_min_matches(
    strategy_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(strategy_client, auth_headers)
    one_rule = strategy_client.post(
        "/api/v1/strategies/definitions",
        headers=auth_headers,
        json=create_body(instrument_id, rules=RULES[:1]),
    )
    assert one_rule.status_code == 422

    too_many = strategy_client.post(
        "/api/v1/strategies/definitions",
        headers=auth_headers,
        json=create_body(instrument_id, min_matches=3),
    )
    assert too_many.status_code == 400
    assert "min_matches" in too_many.json()["detail"]


def test_duplicate_name_is_rejected(
    strategy_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(strategy_client, auth_headers)
    first = strategy_client.post(
        "/api/v1/strategies/definitions",
        headers=auth_headers,
        json=create_body(instrument_id),
    )
    assert first.status_code == 201
    duplicate = strategy_client.post(
        "/api/v1/strategies/definitions",
        headers=auth_headers,
        json=create_body(instrument_id),
    )
    assert duplicate.status_code == 400
    assert "already exists" in duplicate.json()["detail"]


def test_indicator_catalog_contains_alligator(
    strategy_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = strategy_client.get("/api/v1/indicators", headers=auth_headers)
    assert response.status_code == 200
    catalog = {item["kind"]: item for item in response.json()}
    assert {"macd", "alligator", "rsi"} <= set(catalog)
    assert catalog["alligator"]["conditions"] == ["bullish", "bearish"]


def test_execute_paper_requires_confirm_and_records_history(
    strategy_client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    instrument_id = sber_id(strategy_client, auth_headers)
    store = ParquetStore(settings.data_dir)
    store.write_silver_bars(
        instrument_id=instrument_id,
        timeframe=Timeframe.H1,
        bars=make_bars(instrument_id, start=datetime(2026, 1, 1, tzinfo=UTC)),
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )
    created = strategy_client.post(
        "/api/v1/strategies/definitions",
        headers=auth_headers,
        json=create_body(instrument_id, mode="paper"),
    )
    assert created.status_code == 201, created.text
    definition_id = created.json()["id"]

    no_confirm = strategy_client.post(
        f"/api/v1/strategies/definitions/{definition_id}/execute",
        headers=auth_headers,
        json={"qty": 1, "confirm": False},
    )
    assert no_confirm.status_code == 400
    assert "confirm" in no_confirm.json()["detail"]

    executed = strategy_client.post(
        f"/api/v1/strategies/definitions/{definition_id}/execute",
        headers=auth_headers,
        json={"qty": 1, "confirm": True},
    )
    assert executed.status_code == 200, executed.text
    body = executed.json()
    assert body["status"] == "paper"
    assert body["order_ref"] is not None

    history = strategy_client.get(
        f"/api/v1/strategies/definitions/{definition_id}/signals",
        headers=auth_headers,
    )
    assert history.status_code == 200
    assert [item["status"] for item in history.json()] == ["paper"]
