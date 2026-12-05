from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from mcp_server.api import McpApiError, QuantDeskApi


def make_api(handler: Callable[[httpx.Request], httpx.Response]) -> QuantDeskApi:
    client = httpx.MockTransport(handler)
    return QuantDeskApi(base_url="http://api", email="a@b", password="pw", transport=client)


def test_login_then_authorized_get() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(200, json={"access_token": "tok"})
        assert request.headers["Authorization"] == "Bearer tok"
        return httpx.Response(200, json=[{"key": "ema_cross"}])

    api = make_api(handler)
    assert api.get("/api/v1/strategies") == [{"key": "ema_cross"}]
    assert json.loads(requests[0].content) == {"email": "a@b", "password": "pw"}


def test_relogin_on_401() -> None:
    logins = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal logins
        if request.url.path == "/api/v1/auth/login":
            logins += 1
            return httpx.Response(200, json={"access_token": f"t{logins}"})
        if request.headers["Authorization"] == "Bearer t1":
            return httpx.Response(401, json={"detail": "expired"})
        return httpx.Response(200, json={"ok": True})

    api = make_api(handler)
    assert api.get("/api/v1/paper/account") == {"ok": True}
    assert logins == 2


def test_api_error_includes_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(200, json={"access_token": "tok"})
        return httpx.Response(400, json={"detail": "bad"})

    api = make_api(handler)
    with pytest.raises(McpApiError, match="HTTP 400"):
        api.post("/api/v1/backtests", json={})


def test_login_failure_raises() -> None:
    api = make_api(lambda request: httpx.Response(401, json={"detail": "no"}))
    with pytest.raises(McpApiError, match="login failed"):
        api.get("/api/v1/strategies")
