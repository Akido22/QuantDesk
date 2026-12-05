"""Authenticated system status (REST fallback for the WS channel)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, StatusServiceDep
from app.api.schemas import StatusReport

router = APIRouter(tags=["system"])


@router.get(
    "/status",
    response_model=StatusReport,
    summary="Current system status",
    description="Same payload the WebSocket `/ws/status` channel broadcasts.",
    responses={401: {"description": "Missing, invalid or expired token"}},
)
def status_report(service: StatusServiceDep, _user: CurrentUser) -> StatusReport:
    return service.build()
