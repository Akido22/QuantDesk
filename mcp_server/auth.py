"""API-key + IP allowlist guard for the MCP HTTP transport."""

from __future__ import annotations

import json
import secrets

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class McpAuthMiddleware:
    def __init__(self, app: ASGIApp, *, api_key: str, allowed_ips: set[str]) -> None:
        self._app = app
        self._api_key = api_key
        self._allowed_ips = allowed_ips

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        supplied = headers.get(b"x-api-key", b"").decode("latin-1")
        client = scope.get("client")
        host = "" if client is None else str(client[0])
        if not self._api_key or not secrets.compare_digest(supplied, self._api_key):
            await _deny(send, 401, "invalid or missing X-API-Key")
            return
        if self._allowed_ips and host not in self._allowed_ips:
            await _deny(send, 403, f"IP {host} is not allowed")
            return
        await self._app(scope, receive, send)


async def _deny(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    message: Message = {
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json")],
    }
    await send(message)
    await send({"type": "http.response.body", "body": body})


__all__ = ["McpAuthMiddleware"]
