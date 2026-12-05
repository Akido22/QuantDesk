from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.support import (
    TEST_ADMIN_EMAIL,
    TEST_ADMIN_PASSWORD,
    FakeProvider,
    login,
    make_bars,
    to_raw,
)


@pytest.fixture()
def market_client(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    bars = make_bars(1, start=end - timedelta(hours=120), count=120)
    raw = to_raw(bars)
    fakes = {
        "moex_iss": FakeProvider("moex_iss", raw),
        "yahoo": FakeProvider("yahoo", raw, delayed=True),
    }
    monkeypatch.setattr("app.data.providers.registry.build_providers", lambda _settings: fakes)
    with TestClient(create_app(settings)) as client:
        yield client


def sber_id(client: TestClient, headers: dict[str, str]) -> int:
    instruments = client.get("/api/v1/instruments", headers=headers).json()
    for instrument in instruments:
        if instrument["symbol"] == "MOEX:SBER":
            return int(instrument["id"])
    raise AssertionError("SBER is not seeded")


def test_providers_report_implemented_flags(
    market_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = market_client.get("/api/v1/providers", headers=auth_headers)
    assert response.status_code == 200
    providers = {item["id"]: item for item in response.json()}
    assert providers["moex_iss"]["implemented"] is True
    assert providers["moex_iss"]["delayed"] is False
    assert providers["yahoo"]["delayed"] is True
    assert providers["oanda"]["implemented"] is False
    assert providers["demo"]["implemented"] is False


def test_providers_require_auth(market_client: TestClient) -> None:
    assert market_client.get("/api/v1/providers").status_code == 401


def test_instruments_expose_sources_priority_and_depth(
    market_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = market_client.get("/api/v1/instruments", headers=auth_headers)
    assert response.status_code == 200
    instruments = {item["symbol"]: item for item in response.json()}
    assert set(instruments) == {"MOEX:SBER", "YF:AAPL", "YF:EURUSD=X", "BINANCE:BTCUSDT"}

    sber = instruments["MOEX:SBER"]
    assert [source["provider"] for source in sber["sources"]] == ["tbank", "moex_iss", "yahoo"]
    assert sber["sources"][0]["is_primary"] is True
    assert sber["sources"][0]["priority"] < sber["sources"][1]["priority"]
    assert sber["sources"][0]["history_from"] == "2020-01-01"
    assert sber["depth"]["bars"] == 0
    assert sber["missing_percent"] == 0.0
    assert sber["is_delayed"] is False

    forex = instruments["YF:EURUSD=X"]
    assert forex["sources"][0]["provider"] == "mt5"
    assert forex["sources"][1]["provider"] == "yahoo"


def test_instruments_require_auth(market_client: TestClient) -> None:
    assert market_client.get("/api/v1/instruments").status_code == 401


def test_sync_then_bars_with_indicators(
    market_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(market_client, auth_headers)

    sync = market_client.post(
        f"/api/v1/instruments/{instrument_id}/sync",
        headers=auth_headers,
        json={"timeframe": "1h", "days": 30},
    )
    assert sync.status_code == 200, sync.text
    body = sync.json()
    assert body["provider"] == "moex_iss"
    assert body["status"] == "ok"
    assert body["fallback"] is False
    assert body["rows_written"] == 120

    bars = market_client.get(
        f"/api/v1/instruments/{instrument_id}/bars",
        headers=auth_headers,
        params={"timeframe": "1h", "limit": 100, "indicators": "ema:20,rsi:14,bollinger:20:2"},
    )
    assert bars.status_code == 200, bars.text
    payload = bars.json()
    assert len(payload["bars"]) == 100
    assert payload["source"] == "moex_iss"
    assert payload["depth"]["bars"] == 120
    assert payload["is_delayed"] is False
    assert set(payload["indicators"]) == {"ema_20", "rsi_14", "bollinger_20_2"}
    assert len(payload["indicators"]["ema_20"]) == 100
    timestamps = [bar["ts"] for bar in payload["bars"]]
    assert timestamps == sorted(timestamps)
    # SPEC FR-1: all API times are UTC, never the server's local zone.
    assert all(datetime.fromisoformat(stamp).utcoffset() == timedelta(0) for stamp in timestamps)


def test_depth_is_visible_after_sync(
    market_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(market_client, auth_headers)
    market_client.post(
        f"/api/v1/instruments/{instrument_id}/sync",
        headers=auth_headers,
        json={"timeframe": "1h", "days": 30},
    )
    response = market_client.get(
        f"/api/v1/instruments/{instrument_id}", headers=auth_headers, params={"timeframe": "1h"}
    )
    assert response.status_code == 200
    instrument = response.json()
    assert instrument["depth"]["bars"] == 120
    assert instrument["depth"]["first_ts"] is not None
    assert instrument["depth"]["last_ts"] is not None
    assert instrument["last_ingest"]["status"] == "ok"


def test_unknown_instrument_is_404(market_client: TestClient, auth_headers: dict[str, str]) -> None:
    assert market_client.get("/api/v1/instruments/9999", headers=auth_headers).status_code == 404
    assert (
        market_client.get("/api/v1/instruments/9999/bars", headers=auth_headers).status_code == 404
    )
    assert (
        market_client.post(
            "/api/v1/instruments/9999/sync", headers=auth_headers, json={"timeframe": "1h"}
        ).status_code
        == 404
    )


def test_sync_requires_admin_token(market_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(market_client, auth_headers)
    anonymous = market_client.post(
        f"/api/v1/instruments/{instrument_id}/sync", json={"timeframe": "1h"}
    )
    assert anonymous.status_code == 401


def test_unsupported_timeframe_is_400(
    market_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(market_client, auth_headers)
    response = market_client.post(
        f"/api/v1/instruments/{instrument_id}/sync",
        headers=auth_headers,
        json={"timeframe": "4h"},
    )
    assert response.status_code == 400
    assert "4h" in response.json()["detail"]


def test_unknown_indicator_is_400(market_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(market_client, auth_headers)
    response = market_client.get(
        f"/api/v1/instruments/{instrument_id}/bars",
        headers=auth_headers,
        params={"indicators": "ichimoku:9"},
    )
    assert response.status_code == 400


def test_bars_are_empty_before_ingest(
    market_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(market_client, auth_headers)
    response = market_client.get(f"/api/v1/instruments/{instrument_id}/bars", headers=auth_headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["bars"] == []
    assert payload["depth"]["bars"] == 0


def test_openapi_documents_the_market_contract(market_client: TestClient) -> None:
    schema = market_client.get("/openapi.json").json()
    assert {
        "/api/v1/providers",
        "/api/v1/instruments",
        "/api/v1/instruments/{instrument_id}",
        "/api/v1/instruments/{instrument_id}/bars",
        "/api/v1/instruments/{instrument_id}/sync",
    } <= set(schema["paths"])


def test_second_sync_is_idempotent(market_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(market_client, auth_headers)
    for _ in range(2):
        response = market_client.post(
            f"/api/v1/instruments/{instrument_id}/sync",
            headers=auth_headers,
            json={"timeframe": "1h", "days": 30},
        )
        assert response.status_code == 200

    bars = market_client.get(
        f"/api/v1/instruments/{instrument_id}/bars",
        headers=auth_headers,
        params={"timeframe": "1h", "limit": 500},
    ).json()
    assert len(bars["bars"]) == 120
    assert bars["depth"]["bars"] == 120
    assert bars["depth"]["sources"] == 1


def test_login_credentials_are_still_the_env_admin(market_client: TestClient) -> None:
    headers = login(market_client, email=TEST_ADMIN_EMAIL, password=TEST_ADMIN_PASSWORD)
    assert headers["Authorization"].startswith("Bearer ")
