"""ASGI app factory and CLI entry point for the MCP server."""

from __future__ import annotations

from starlette.types import ASGIApp

from app.core.config import Settings
from mcp_server.api import QuantDeskApi
from mcp_server.auth import McpAuthMiddleware
from mcp_server.server import build_server


def create_mcp_app(settings: Settings, api: QuantDeskApi | None = None) -> ASGIApp:
    if settings.mcp_api_key is None or not settings.mcp_api_key.get_secret_value():
        raise RuntimeError("QUANTDESK_MCP_API_KEY is required")
    client = api or QuantDeskApi(
        base_url=settings.mcp_api_base_url,
        email=settings.admin_email,
        password=settings.admin_password.get_secret_value(),
    )
    server = build_server(client, host=settings.mcp_host, port=settings.mcp_port)
    inner = server.streamable_http_app()
    allowed = {ip.strip() for ip in settings.mcp_allowed_ips.split(",") if ip.strip()}
    return McpAuthMiddleware(
        inner, api_key=settings.mcp_api_key.get_secret_value(), allowed_ips=allowed
    )


def main() -> None:  # pragma: no cover - CLI entry point
    import uvicorn

    settings = Settings()
    app = create_mcp_app(settings)
    uvicorn.run(app, host=settings.mcp_host, port=settings.mcp_port)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    main()
