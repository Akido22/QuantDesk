from __future__ import annotations

import asyncio
from typing import Any

from mcp_server.auth import McpAuthMiddleware
from mcp_server.server import build_server
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def get(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("GET", path, kwargs))
        return {"path": path}

    def post(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("POST", path, kwargs))
        return {"path": path}

    def put(self, path: str, **kwargs: Any) -> Any:
        self.calls.append(("PUT", path, kwargs))
        return {"path": path}

    def text(self, path: str, **kwargs: Any) -> str:
        self.calls.append(("TEXT", path, kwargs))
        return "csv"


def test_server_exposes_core_tools() -> None:
    server = build_server(FakeApi())
    tools = asyncio.run(server.list_tools())
    names = {tool.name for tool in tools}
    assert len(tools) >= 40
    assert {
        "list_strategies",
        "list_instruments",
        "get_bars",
        "run_screener",
        "run_backtest",
        "get_backtest_report",
        "place_paper_order",
        "live_status",
    } <= names


def test_paper_order_dry_run_and_confirmed() -> None:
    api = FakeApi()
    server = build_server(api)
    dry = asyncio.run(
        server.call_tool(
            "place_paper_order",
            {"instrument_id": 1, "side": "buy", "qty": 1, "dry_run": True},
        )
    )
    assert "dry_run" in str(dry)
    asyncio.run(
        server.call_tool(
            "place_paper_order",
            {"instrument_id": 1, "side": "buy", "qty": 1, "dry_run": False, "confirm": True},
        )
    )
    assert any(call[0] == "POST" and call[1] == "/api/v1/paper/orders" for call in api.calls)


def test_auth_middleware() -> None:
    async def endpoint(request: Any) -> PlainTextResponse:
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/", endpoint)])
    guarded = McpAuthMiddleware(app, api_key="secret", allowed_ips={"testclient"})
    client = TestClient(guarded)
    assert client.get("/").status_code == 401
    assert client.get("/", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/", headers={"X-API-Key": "secret"}).status_code == 200


def test_auth_middleware_rejects_foreign_ip() -> None:
    async def endpoint(request: Any) -> PlainTextResponse:
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/", endpoint)])
    guarded = McpAuthMiddleware(app, api_key="secret", allowed_ips={"10.0.0.1"})
    client = TestClient(guarded)
    response = client.get("/", headers={"X-API-Key": "secret"})
    assert response.status_code == 403


def test_fastmcp_requires_no_dry_run_bypass() -> None:
    api = FakeApi()
    server = build_server(api)
    asyncio.run(
        server.call_tool("place_paper_order", {"instrument_id": 1, "side": "buy", "qty": 1})
    )
    assert api.calls == []
