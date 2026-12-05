"""Backtest API: run, history, report, comparison, CSV (SPEC FR-5)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse, Response

from app.api.backtest_schemas import BacktestRequest, BacktestSummary, RunListItem
from app.api.deps import BacktestServiceDep, CurrentAdmin, CurrentUser
from app.services.backtest_pdf import render_backtest_pdf

router = APIRouter(tags=["backtests"])


@router.post(
    "/backtests",
    response_model=BacktestSummary,
    summary="Run a backtest over stored silver bars",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Admin role required"},
        400: {"description": "Invalid request, unknown strategy or no data"},
    },
)
def run_backtest(
    body: BacktestRequest,
    service: BacktestServiceDep,
    _admin: CurrentAdmin,
) -> BacktestSummary:
    result = service.run(body.to_params())
    return BacktestSummary.model_validate(result)


@router.get(
    "/backtests",
    response_model=list[RunListItem],
    summary="Backtest history, newest first",
    responses={401: {"description": "Missing token"}},
)
def list_backtests(
    service: BacktestServiceDep,
    _user: CurrentUser,
    limit: int = Query(default=50, ge=1, le=500),
) -> list[RunListItem]:
    return [RunListItem.model_validate(item) for item in service.list_runs(limit)]


@router.get(
    "/backtests/compare",
    response_model=list[RunListItem],
    summary="Metric comparison for several runs",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown run"}},
)
def compare_backtests(
    service: BacktestServiceDep,
    _user: CurrentUser,
    ids: str = Query(description="Comma-separated run ids, e.g. `1,2`"),
) -> list[RunListItem]:
    run_ids = [int(part) for part in ids.split(",") if part.strip()]
    return [RunListItem.model_validate(item) for item in service.compare(run_ids)]


@router.get(
    "/backtests/compare/equity",
    response_model=list[dict[str, Any]],
    summary="Equity series of several runs for overlay",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown run"}},
)
def compare_equity(
    service: BacktestServiceDep,
    _user: CurrentUser,
    ids: str = Query(description="Comma-separated run ids, e.g. `1,2`"),
) -> list[dict[str, Any]]:
    run_ids = [int(part) for part in ids.split(",") if part.strip()]
    return service.compare_equity(run_ids)


@router.get(
    "/backtests/{run_id}",
    response_model=dict[str, Any],
    summary="Full report of a run: metrics, equity, trades, fills",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown run"}},
)
def get_backtest_report(
    run_id: int,
    service: BacktestServiceDep,
    _user: CurrentUser,
) -> dict[str, Any]:
    return service.report(run_id)


@router.get(
    "/backtests/{run_id}/export.pdf",
    response_class=Response,
    summary="Backtest report as PDF",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown run"}},
)
def export_pdf(
    run_id: int,
    service: BacktestServiceDep,
    _user: CurrentUser,
) -> Response:
    content = render_backtest_pdf(service.report(run_id))
    return Response(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="backtest-{run_id}.pdf"'},
    )


@router.get(
    "/backtests/{run_id}/export.csv",
    response_class=PlainTextResponse,
    summary="Trades of a run as CSV",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown run"}},
)
def export_trades(
    run_id: int,
    service: BacktestServiceDep,
    _user: CurrentUser,
) -> PlainTextResponse:
    content = service.trades_csv(run_id)
    return PlainTextResponse(
        content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="backtest-{run_id}-trades.csv"'},
    )
