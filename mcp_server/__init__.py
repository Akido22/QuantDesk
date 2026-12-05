"""MCP server for QuantDesk (SPEC FR-13, M7).

Run with:

    python -m mcp_server

Transport: Streamable HTTP at `http://127.0.0.1:8010/mcp`.
Auth: `X-API-Key` + IP whitelist (default loopback). Tools call the local REST API,
so the MCP layer cannot bypass the risk engine or persistence.
"""

from __future__ import annotations

from mcp_server.server import build_server

__all__ = ["build_server"]
