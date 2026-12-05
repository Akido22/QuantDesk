"""Strategies, screener and signals API (SPEC FR-4, FR-12)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import (
    CurrentAdmin,
    CurrentUser,
    NotifierDep,
    ScreenerServiceDep,
    SettingsDep,
    SignalRepositoryDep,
    StrategyRepositoryDep,
)
from app.api.signal_schemas import (
    NotificationStatusOut,
    ScreenerOut,
    ScreenerRequest,
    SignalOut,
    StrategyOut,
)
from app.models.market import Timeframe
from sdk.registry import strategy_catalog

router = APIRouter(tags=["signals"])


@router.get(
    "/strategies",
    response_model=list[StrategyOut],
    summary="Active strategies with their parameters",
    responses={401: {"description": "Missing, invalid or expired token"}},
)
def list_strategies(
    strategies: StrategyRepositoryDep,
    _user: CurrentUser,
) -> list[StrategyOut]:
    catalog = {meta.key: meta for meta in strategy_catalog()}
    result: list[StrategyOut] = []
    for record in strategies.list_active():
        meta = catalog.get(record.key)
        result.append(
            StrategyOut(
                id=record.id,
                key=record.key,
                name=record.name,
                description=meta.description if meta is not None else "",
                timeframe=meta.timeframe if meta is not None else Timeframe.H1,
                params=dict(record.params),
                mode=record.mode,
                status=record.status,
            )
        )
    return result


@router.post(
    "/screener/run",
    response_model=ScreenerOut,
    summary="Run one screener pass over the universe",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Admin role required"},
        400: {"description": "Unknown strategy key"},
    },
)
def run_screener(
    body: ScreenerRequest,
    screener: ScreenerServiceDep,
    _admin: CurrentAdmin,
) -> ScreenerOut:
    outcome = screener.run(
        body.timeframe,
        strategy_keys=body.strategies,
        instrument_ids=body.instrument_ids,
    )
    return ScreenerOut.from_outcome(outcome)


@router.get(
    "/signals",
    response_model=list[SignalOut],
    summary="Stored signals, newest first",
    responses={401: {"description": "Missing, invalid or expired token"}},
)
def list_signals(
    signals: SignalRepositoryDep,
    _user: CurrentUser,
    signal_status: str | None = Query(default=None, alias="status"),
    strategy_id: int | None = Query(default=None),
    instrument_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
) -> list[SignalOut]:
    records = signals.list(
        status=signal_status,
        strategy_id=strategy_id,
        instrument_id=instrument_id,
        limit=limit,
    )
    return [SignalOut.from_record(record) for record in records]


@router.post(
    "/signals/{signal_id}/acknowledge",
    response_model=SignalOut,
    summary="Mark a manual signal as acknowledged",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Admin role required"},
        404: {"description": "Signal not round or already handled"},
    },
)
def acknowledge_signal(
    signal_id: int,
    signals: SignalRepositoryDep,
    _admin: CurrentAdmin,
) -> SignalOut:
    if not signals.acknowledge(signal_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"signal {signal_id} not round or already handled",
        )
    record = signals.get(signal_id)
    if record is None:  # pragma: no cover - just updated
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="signal vanished")
    return SignalOut.from_record(record)


@router.get(
    "/notifications/status",
    response_model=NotificationStatusOut,
    summary="Notification channels or this instance",
    responses={401: {"description": "Missing, invalid or expired token"}},
)
def notification_status(
    notifier: NotifierDep,
    settings: SettingsDep,
    _user: CurrentUser,
) -> NotificationStatusOut:
    return NotificationStatusOut(
        channel=notifier.primary_channel,
        channels=notifier.channel_names,
        telegram_enabled=settings.telegram_enabled,
        telegram_configured=settings.telegram_bot_token is not None
        and bool(settings.telegram_chat_id),
    )
