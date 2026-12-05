"""Paper trading and risk limits API (SPEC FR-7, FR-9)."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import CurrentAdmin, CurrentTrader, CurrentUser, PaperServiceDep
from app.api.paper_schemas import (
    PaperAccountOut,
    PaperOrderOut,
    PaperOrderRequest,
    PaperPositionOut,
    RiskLimitOut,
    RiskLimitsUpdate,
)
from app.models.market import Timeframe

router = APIRouter(tags=["paper"])


@router.get(
    "/paper/account",
    response_model=PaperAccountOut,
    summary="Paper account: cash, equity, P&L",
    responses={401: {"description": "Missing token"}},
)
def paper_account(
    service: PaperServiceDep,
    _user: CurrentUser,
    timeframe: Timeframe = Timeframe.H1,
) -> PaperAccountOut:
    return PaperAccountOut.model_validate(service.account_summary(timeframe))


@router.get(
    "/paper/positions",
    response_model=list[PaperPositionOut],
    summary="Open paper positions with mark price",
    responses={401: {"description": "Missing token"}},
)
def paper_positions(
    service: PaperServiceDep,
    _user: CurrentUser,
    timeframe: Timeframe = Timeframe.H1,
) -> list[PaperPositionOut]:
    return [PaperPositionOut.model_validate(item) for item in service.list_positions(timeframe)]


@router.get(
    "/paper/orders",
    response_model=list[PaperOrderOut],
    summary="Paper order history (including rejects with reasons)",
    responses={401: {"description": "Missing token"}},
)
def paper_orders(
    service: PaperServiceDep,
    _user: CurrentUser,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[PaperOrderOut]:
    return [PaperOrderOut.model_validate(item) for item in service.list_orders(limit)]


@router.post(
    "/paper/orders",
    status_code=201,
    response_model=PaperOrderOut,
    summary="Place a paper order; the risk engine runs first",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Trader or admin role required"},
        409: {"description": "Risk limit blocked the order (order persisted as rejected)"},
        400: {"description": "No market data or invalid request"},
    },
)
def place_paper_order(
    body: PaperOrderRequest,
    service: PaperServiceDep,
    user: CurrentTrader,
) -> PaperOrderOut:
    return PaperOrderOut.model_validate(
        service.place_order(body.to_request(), actor=str(user.email))
    )


@router.post(
    "/paper/process",
    response_model=dict[str, int],
    summary="Fill pending limit orders whose price has been crossed",
    responses={401: {"description": "Missing token"}},
)
def process_pending(service: PaperServiceDep, _user: CurrentUser) -> dict[str, int]:
    return service.process_pending_orders()


@router.get(
    "/risk/limits",
    response_model=list[RiskLimitOut],
    summary="Effective global risk limits",
    responses={401: {"description": "Missing token"}},
)
def get_risk_limits(service: PaperServiceDep, _user: CurrentUser) -> list[RiskLimitOut]:
    return [RiskLimitOut.model_validate(item) for item in service.limits()]


@router.put(
    "/risk/limits",
    response_model=list[RiskLimitOut],
    summary="Update global risk limits (audited)",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Admin role required"},
        400: {"description": "Unknown limit or invalid action"},
    },
)
def update_risk_limits(
    body: RiskLimitsUpdate,
    service: PaperServiceDep,
    admin: CurrentAdmin,
) -> list[RiskLimitOut]:
    payload = [item.model_dump() for item in body.limits]
    return [
        RiskLimitOut.model_validate(item)
        for item in service.update_limits(payload, actor=str(admin.email))
    ]
