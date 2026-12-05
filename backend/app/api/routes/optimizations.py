"""Walk-forward optimization API (SPEC FR-6)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from app.api.deps import CurrentAdmin, CurrentUser, OptimizationServiceDep
from app.api.optimization_schemas import (
    CancelResult,
    OptimizationCreated,
    OptimizationJobOut,
    OptimizationRequest,
)

router = APIRouter(tags=["optimizations"])


@router.post(
    "/optimizations",
    status_code=202,
    response_model=OptimizationCreated,
    summary="Start a walk-forward optimization job",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Admin role required"},
        400: {"description": "Invalid walk-forward configuration"},
    },
)
def create_optimization(
    body: OptimizationRequest,
    service: OptimizationServiceDep,
    _admin: CurrentAdmin,
) -> OptimizationCreated:
    job_id = service.create(body.to_params())
    service.start(job_id)
    return OptimizationCreated(job_id=job_id, status="queued")


@router.get(
    "/optimizations",
    response_model=list[OptimizationJobOut],
    summary="Optimization history, newest first",
    responses={401: {"description": "Missing token"}},
)
def list_optimizations(
    service: OptimizationServiceDep,
    _user: CurrentUser,
    limit: int = Query(default=50, ge=1, le=500),
) -> list[OptimizationJobOut]:
    return [OptimizationJobOut.model_validate(item) for item in service.list_jobs(limit)]


@router.get(
    "/optimizations/{job_id}",
    response_model=OptimizationJobOut,
    summary="Job status and progress",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown job"}},
)
def get_optimization(
    job_id: int,
    service: OptimizationServiceDep,
    _user: CurrentUser,
) -> OptimizationJobOut:
    return OptimizationJobOut.model_validate(service.status(job_id))


@router.get(
    "/optimizations/{job_id}/report",
    response_model=dict[str, Any],
    summary="Walk-forward report: windows, IS/OOS metrics, multiple-testing accounting",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown job"}},
)
def get_optimization_report(
    job_id: int,
    service: OptimizationServiceDep,
    _user: CurrentUser,
) -> dict[str, Any]:
    return service.report(job_id)


@router.post(
    "/optimizations/{job_id}/cancel",
    response_model=CancelResult,
    summary="Request cancellation; the worker stops between batches",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown job"}},
)
def cancel_optimization(
    job_id: int,
    service: OptimizationServiceDep,
    _user: CurrentUser,
) -> CancelResult:
    accepted = service.cancel(job_id)
    status = service.status(job_id)["status"]
    return CancelResult(job_id=job_id, cancelled=accepted, status=status)


@router.get(
    "/optimizations/{job_id}/export.csv",
    response_class=PlainTextResponse,
    summary="All trials of a job as CSV",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown job"}},
)
def export_optimization_trials(
    job_id: int,
    service: OptimizationServiceDep,
    _user: CurrentUser,
) -> PlainTextResponse:
    content = service.trials_csv(job_id)
    return PlainTextResponse(
        content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="optimization-{job_id}-trials.csv"'},
    )
