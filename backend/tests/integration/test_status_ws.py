from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings
from app.core.security import create_access_token
from tests.support import login


def expect_close(websocket: object, code: int = 4401) -> None:
    with pytest.raises(WebSocketDisconnect) as exc_info:
        websocket.receive_json()  # type: ignore[attr-defined]
    assert exc_info.value.code == code


def test_channel_rejects_malformed_auth_frame(client: TestClient) -> None:
    with client.websocket_connect("/ws/status") as websocket:
        websocket.send_text("not-json")
        expect_close(websocket)


def test_channel_rejects_a_missing_token(client: TestClient) -> None:
    with client.websocket_connect("/ws/status") as websocket:
        websocket.send_json({"type": "auth"})
        expect_close(websocket)


def test_channel_rejects_an_invalid_token(client: TestClient) -> None:
    with client.websocket_connect("/ws/status") as websocket:
        websocket.send_json({"type": "auth", "token": "not-a-jwt"})
        expect_close(websocket)


def test_channel_rejects_an_unknown_user(client: TestClient, app: FastAPI) -> None:
    settings = app.state.settings
    assert isinstance(settings, Settings)
    token = create_access_token(settings=settings, subject="999", role="admin")
    with client.websocket_connect("/ws/status") as websocket:
        websocket.send_json({"type": "auth", "token": token})
        expect_close(websocket)


def test_channel_rejects_an_expired_token(client: TestClient, app: FastAPI) -> None:
    settings = app.state.settings
    assert isinstance(settings, Settings)
    token = create_access_token(settings=settings, subject="1", role="admin", ttl_minutes=-1)
    with client.websocket_connect("/ws/status") as websocket:
        websocket.send_json({"type": "auth", "token": token})
        expect_close(websocket)


def test_channel_sends_a_snapshot_after_auth(client: TestClient) -> None:
    token = login(client)["Authorization"].removeprefix("Bearer ")

    with client.websocket_connect("/ws/status") as websocket:
        websocket.send_json({"type": "auth", "token": token})
        message = websocket.receive_json()

    assert message["type"] == "status"
    assert message["ts"].endswith("+00:00")
    data = message["data"]
    assert data["version"] == "0.1.0"
    assert data["live_trading_enabled"] is False
    assert {component["name"] for component in data["components"]} == {"database", "worker"}


def test_query_string_token_is_not_accepted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token in the URL is never read: it would leak into the access log."""
    token = login(client)["Authorization"].removeprefix("Bearer ")
    monkeypatch.setattr("app.api.routes.ws.AUTH_TIMEOUT_SECONDS", 0.2)
    with client.websocket_connect(f"/ws/status?token={token}") as websocket:
        expect_close(websocket)
