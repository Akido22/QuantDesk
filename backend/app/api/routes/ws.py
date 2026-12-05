"""WebSocket status channel: `/ws/status` with authenticated first message.

The JWT is **not** passed in the query string: query strings end up in access
logs, and log files must never contain credentials (SPEC §12, §19.2). Instead
the client sends one auth frame right after the handshake:

    {"type": "auth", "token": "<jwt>"}

Unauthenticated connections are closed with code 4401.
"""

from __future__ import annotations

import asyncio
import json
from typing import cast

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.security import TokenError, decode_access_token
from app.repositories.users import UserRepository
from app.services.hub import ConnectionManager, status_message
from app.services.status import StatusService

router = APIRouter()

WS_CLOSE_UNAUTHORIZED = 4401
AUTH_TIMEOUT_SECONDS = 5.0


def extract_token(raw: str) -> str | None:
    """Read the token from the auth frame; return None for any malformed input."""
    try:
        payload: object = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    message = cast(dict[str, object], payload)
    if message.get("type") != "auth":
        return None
    token = message.get("token")
    if not isinstance(token, str) or not token:
        return None
    return token


async def _close_unauthorized(websocket: WebSocket, reason: str) -> None:
    try:
        await websocket.close(code=WS_CLOSE_UNAUTHORIZED, reason=reason)
    except RuntimeError:
        # Already closed by the client; nothing left to do.
        return


@router.websocket("/ws/status")
async def status_channel(websocket: WebSocket) -> None:
    settings = cast(Settings, websocket.app.state.settings)
    status_service = cast(StatusService, websocket.app.state.status_service)
    hub = cast(ConnectionManager, websocket.app.state.hub)
    engine = cast(Engine, websocket.app.state.engine)

    await websocket.accept()
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_TIMEOUT_SECONDS)
    except (TimeoutError, WebSocketDisconnect):
        await _close_unauthorized(websocket, "authentication timeout")
        return

    token = extract_token(raw)
    if token is None:
        await _close_unauthorized(websocket, "missing token")
        return
    try:
        claims = decode_access_token(token, settings=settings)
    except TokenError as exc:
        await _close_unauthorized(websocket, str(exc))
        return

    subject = claims.get("sub")
    user_id = int(subject) if isinstance(subject, (str, int)) and str(subject).isdigit() else None
    user = (
        await run_in_threadpool(UserRepository(engine).get_by_id, user_id)
        if user_id is not None
        else None
    )
    if user is None or not user.is_active:
        await _close_unauthorized(websocket, "unknown user")
        return

    await hub.register(websocket)
    try:
        report = await run_in_threadpool(status_service.build)
        await websocket.send_json(status_message(report))
        while True:
            # The client sends nothing else; this awaits the disconnect frame.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(websocket)
