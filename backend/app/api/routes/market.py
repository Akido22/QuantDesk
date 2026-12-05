"""Market data API: providers, instruments, depth, bars, ingest (SPEC FR-1..FR-3)."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import (
    CurrentAdmin,
    CurrentUser,
    MarketServiceDep,
    ProviderRepositoryDep,
    RegistryDep,
)
from app.api.market_schemas import (
    BarsOut,
    InstrumentOut,
    ProviderOut,
    SyncOut,
    SyncRequest,
)
from app.data.providers.registry import DECLARED_ONLY
from app.models.market import Timeframe

router = APIRouter(tags=["market"])


@router.get(
    "/providers",
    response_model=list[ProviderOut],
    summary="Provider registry with capability matrix",
    responses={401: {"description": "Missing, invalid or expired token"}},
)
def list_providers(
    registry: RegistryDep,
    providers: ProviderRepositoryDep,
    _user: CurrentUser,
) -> list[ProviderOut]:
    catalog = registry.catalog
    result: list[ProviderOut] = []
    for record in providers.list_all():
        info = catalog.get(record.id)
        result.append(
            ProviderOut(
                id=record.id,
                kind=info.kind if info is not None else record.kind,
                enabled=record.enabled,
                implemented=info is not None,
                timeframes=[item.value for item in info.capabilities.timeframes] if info else [],
                realtime=info.capabilities.realtime if info else False,
                delayed=info.capabilities.delayed if info else False,
                trade=info.capabilities.trade if info else False,
            )
        )
    known = {item.id for item in result}
    for provider_id in DECLARED_ONLY:
        if provider_id not in known:
            result.append(
                ProviderOut(
                    id=provider_id,
                    kind="unknown",
                    enabled=False,
                    implemented=False,
                    timeframes=[],
                    realtime=False,
                    delayed=False,
                    trade=False,
                )
            )
    return result


@router.get(
    "/instruments",
    response_model=list[InstrumentOut],
    summary="Instruments with sources, history depth and data quality",
    responses={401: {"description": "Missing, invalid or expired token"}},
)
def list_instruments(
    service: MarketServiceDep,
    registry: RegistryDep,
    _user: CurrentUser,
    timeframe: Timeframe = Query(
        default=Timeframe.H1, description="Depth is reported for this frame"
    ),
) -> list[InstrumentOut]:
    implemented = set(registry.catalog)
    return [
        InstrumentOut.from_overview(overview, implemented=implemented)
        for overview in service.list_instruments(timeframe)
    ]


@router.get(
    "/instruments/{instrument_id}",
    response_model=InstrumentOut,
    summary="One instrument with sources and history depth",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown instrument"}},
)
def get_instrument(
    instrument_id: int,
    service: MarketServiceDep,
    registry: RegistryDep,
    _user: CurrentUser,
    timeframe: Timeframe = Query(default=Timeframe.H1),
) -> InstrumentOut:
    overview = service.overview(instrument_id, timeframe)
    return InstrumentOut.from_overview(overview, implemented=set(registry.catalog))


@router.get(
    "/instruments/{instrument_id}/bars",
    response_model=BarsOut,
    summary="Bars from the silver layer plus optional indicators",
    responses={
        401: {"description": "Missing token"},
        404: {"description": "Unknown instrument"},
        400: {"description": "Unsupported timeframe or indicator"},
    },
)
def get_bars(
    instrument_id: int,
    service: MarketServiceDep,
    _user: CurrentUser,
    timeframe: Timeframe = Query(default=Timeframe.H1),
    limit: int = Query(default=500, ge=1, le=5000),
    indicators: str | None = Query(
        default=None,
        description="Comma-separated specs, e.g. `ema:20,rsi:14,bollinger:20:2`",
    ),
) -> BarsOut:
    specs = [part for part in (indicators or "").split(",") if part.strip()]
    payload = service.bars(instrument_id, timeframe, limit=limit, indicators=specs)
    return BarsOut.from_payload(payload)


@router.post(
    "/instruments/{instrument_id}/sync",
    response_model=SyncOut,
    summary="Download history through the provider chain and rebuild silver",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Admin role required"},
        404: {"description": "Unknown instrument"},
        400: {"description": "Unsupported timeframe"},
        502: {"description": "Every provider in the chain failed"},
    },
    status_code=200,
)
def sync_instrument(
    instrument_id: int,
    body: SyncRequest,
    service: MarketServiceDep,
    _admin: CurrentAdmin,
) -> SyncOut:
    result = service.sync(instrument_id, body.timeframe, days=body.days)
    return SyncOut.from_result(result)
