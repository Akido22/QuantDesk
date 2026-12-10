"""Live trading API: status, three-step enable, orders, kill switch (SPEC FR-8)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.api.deps import CurrentAdmin, CurrentTrader, CurrentUser, LiveServiceDep
from app.api.live_schemas import (
    ArmIn,
    ArmOut,
    EnableIn,
    KillSwitchOut,
    LiveOrderIn,
    LiveOrderOut,
    LiveStatusOut,
    PreflightOut,
)

router = APIRouter(tags=["live"])


@router.get(
    "/live/status",
    response_model=LiveStatusOut,
    summary="Live gate state, broker health and balance",
    responses={401: {"description": "Missing token"}},
)
def live_status(service: LiveServiceDep, _user: CurrentUser) -> LiveStatusOut:
    return LiveStatusOut.model_validate(service.status())


@router.get("/live/readiness")
def live_readiness(service: LiveServiceDep, _user: CurrentUser) -> dict[str, Any]:
    return service.readiness()


@router.post(
    "/live/preflight",
    response_model=PreflightOut,
    summary="Step 1: check credentials, broker reachability and funding",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def live_preflight(service: LiveServiceDep, admin: CurrentAdmin) -> PreflightOut:
    return PreflightOut.model_validate(service.preflight(str(admin.email)))


@router.post(
    "/live/arm",
    response_model=ArmOut,
    summary="Step 2: exchange the preflight nonce for a short-lived arm token",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def live_arm(body: ArmIn, service: LiveServiceDep, admin: CurrentAdmin) -> ArmOut:
    return ArmOut.model_validate(service.arm(nonce=body.nonce, actor=str(admin.email)))


@router.post(
    "/live/enable",
    response_model=LiveStatusOut,
    summary="Step 3: confirm the phrase and enable live trading for this process",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def live_enable(body: EnableIn, service: LiveServiceDep, admin: CurrentAdmin) -> LiveStatusOut:
    return LiveStatusOut.model_validate(
        service.enable(token=body.token, confirm=body.confirm, actor=str(admin.email))
    )


@router.post(
    "/live/disable",
    response_model=LiveStatusOut,
    summary="Disable live trading immediately",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def live_disable(service: LiveServiceDep, admin: CurrentAdmin) -> LiveStatusOut:
    return LiveStatusOut.model_validate(service.disable(actor=str(admin.email)))


@router.post(
    "/live/reconcile",
    response_model=dict[str, Any],
    summary="Compare local live orders with the broker",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def live_reconcile(service: LiveServiceDep, admin: CurrentAdmin) -> dict[str, Any]:
    return service.reconcile(actor=str(admin.email))


@router.post(
    "/live/kill-switch",
    response_model=KillSwitchOut,
    summary="Cancel every open order and disarm live trading",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def live_kill_switch(
    service: LiveServiceDep, admin: CurrentAdmin, flatten: bool = False
) -> KillSwitchOut:
    return KillSwitchOut.model_validate(
        service.kill_switch(actor=str(admin.email), flatten=flatten)
    )


@router.get(
    "/live/balance",
    response_model=dict[str, Any],
    summary="Broker wallet balance",
    responses={401: {"description": "Missing token"}},
)
def live_balance(service: LiveServiceDep, _user: CurrentUser) -> dict[str, Any]:
    return service.balance()


@router.get(
    "/live/positions",
    response_model=list[dict[str, Any]],
    summary="Broker positions (spot: coin balances)",
    responses={401: {"description": "Missing token"}},
)
def live_positions(service: LiveServiceDep, _user: CurrentUser) -> list[dict[str, Any]]:
    return service.positions()


@router.get(
    "/live/orders",
    response_model=list[dict[str, Any]],
    summary="Open orders at the broker",
    responses={401: {"description": "Missing token"}},
)
def live_open_orders(service: LiveServiceDep, _user: CurrentUser) -> list[dict[str, Any]]:
    return service.open_orders()


@router.post(
    "/live/orders",
    status_code=201,
    response_model=LiveOrderOut,
    summary="Place a live order; risk engine runs before the broker",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Trader/admin or live not enabled"},
        409: {"description": "Risk limit blocked the order"},
    },
)
def live_place_order(
    body: LiveOrderIn,
    service: LiveServiceDep,
    user: CurrentTrader,
) -> LiveOrderOut:
    return LiveOrderOut.model_validate(
        service.place_order(body.to_request(), actor=str(user.email))
    )
