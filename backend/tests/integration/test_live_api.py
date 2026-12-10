from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def live_client(settings: Settings) -> Iterator[TestClient]:
    settings.live_trading_enabled = True
    with TestClient(create_app(settings)) as client:
        yield client


def test_live_status_requires_auth(live_client: TestClient) -> None:
    assert live_client.get("/api/v1/live/status").status_code == 401


def test_live_status_without_credentials(
    live_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = live_client.get("/api/v1/live/status", headers=auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["master_enabled"] is True
    assert body["broker_configured"] is False
    assert body["enabled"] is False


def test_preflight_without_credentials_is_403(
    live_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = live_client.post("/api/v1/live/preflight", headers=auth_headers)
    assert response.status_code == 403
    assert "credentials" in response.json()["detail"]


def test_live_reads_are_gated_by_broker(
    live_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = live_client.get("/api/v1/live/balance", headers=auth_headers)
    assert response.status_code == 403


def test_openapi_documents_live(live_client: TestClient) -> None:
    schema = live_client.get("/openapi.json").json()
    assert {
        "/api/v1/live/status",
        "/api/v1/live/preflight",
        "/api/v1/live/arm",
        "/api/v1/live/enable",
        "/api/v1/live/disable",
        "/api/v1/live/kill-switch",
        "/api/v1/live/orders",
    } <= set(schema["paths"])


def test_live_readiness_without_broker(
    live_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = live_client.get("/api/v1/live/readiness", headers=auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ready"] is False
    assert "broker_configured" in body["blockers"]
    assert any(check["id"] == "backup_recent" for check in body["checks"])
