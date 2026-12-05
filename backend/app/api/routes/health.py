"""Liveness and readiness probes (SPEC §7, §13 M0)."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from app.api.deps import SettingsDep, StatusServiceDep
from app.api.schemas import HealthzResponse, StatusReport

router = APIRouter(tags=["system"])


@router.get(
    "/healthz",
    response_model=HealthzResponse,
    summary="Liveness probe",
    description="Process is up. Does not touch the database or the worker.",
)
def healthz(settings: SettingsDep) -> HealthzResponse:
    return HealthzResponse(status="ok", version=settings.version, env=settings.env)


@router.get(
    "/readyz",
    response_model=StatusReport,
    summary="Readiness probe",
    description=(
        "200 when SQLite is reachable and every migration is applied. "
        "503 otherwise. A missing worker heartbeat is reported as `degraded` "
        "but keeps the API ready: the API still serves reads and the UI login."
    ),
    responses={503: {"model": StatusReport, "description": "database or schema is not ready"}},
)
def readyz(service: StatusServiceDep, response: Response) -> StatusReport:
    report = service.build()
    if not report.ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
