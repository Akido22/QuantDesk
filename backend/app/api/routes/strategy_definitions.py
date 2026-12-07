"""HTTP for user-defined composite strategies (ADR-026)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import (
    CurrentAdmin,
    CurrentUser,
    get_strategy_definition_service,
)
from app.api.strategy_definition_schemas import (
    IndicatorCatalogOut,
    RuleIn,
    StrategyDefinitionCreate,
    StrategyDefinitionOut,
    StrategyDefinitionUpdate,
    StrategyExecuteIn,
    StrategyExecuteOut,
    StrategyScanOut,
    StrategySignalOut,
)
from app.models.strategy_definitions import StrategyDefinitionRecord
from app.services.strategy_definitions import (
    StrategyDefinitionError,
    StrategyDefinitionNotFoundError,
    StrategyDefinitionService,
)

router = APIRouter(tags=["signals"])

DefinitionServiceDep = Annotated[
    StrategyDefinitionService, Depends(get_strategy_definition_service)
]


def _out(record: StrategyDefinitionRecord, symbol: str) -> StrategyDefinitionOut:
    return StrategyDefinitionOut(
        id=record.id,
        name=record.name,
        instrument_id=record.instrument_id,
        instrument_symbol=symbol,
        provider=record.provider,
        timeframe=record.timeframe,
        mode=record.mode,
        min_matches=record.min_matches,
        require_no_conflict=record.require_no_conflict,
        direction=record.direction,
        rules=[RuleIn(**item) for item in record.rules],
        status=record.status,
        created_at=datetime.fromisoformat(record.created_at),
        updated_at=datetime.fromisoformat(record.updated_at),
    )


@router.get(
    "/indicators",
    response_model=list[IndicatorCatalogOut],
    summary="Indicator catalog for the strategy builder",
    responses={401: {"description": "Missing token"}},
)
def list_indicators(_user: CurrentUser) -> list[IndicatorCatalogOut]:
    from sdk.indicator_catalog import indicator_catalog

    return [
        IndicatorCatalogOut(
            kind=meta.kind,
            title=meta.title,
            params=[
                {
                    "name": param.name,
                    "type": param.type,
                    "default": float(param.default),
                    "min": param.minimum,
                    "max": param.maximum,
                }
                for param in meta.params
            ],
            conditions=list(meta.conditions),
            warmup=meta.warmup,
            description=meta.description,
        )
        for meta in indicator_catalog()
    ]


@router.get(
    "/strategies/definitions",
    response_model=list[StrategyDefinitionOut],
    summary="User-defined composite strategies",
    responses={401: {"description": "Missing token"}},
)
def list_definitions(
    service: DefinitionServiceDep,
    _user: CurrentUser,
) -> list[StrategyDefinitionOut]:
    return [_out(record, symbol) for record, symbol in service.list_all()]


@router.post(
    "/strategies/definitions",
    response_model=StrategyDefinitionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a composite strategy",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def create_definition(
    body: StrategyDefinitionCreate,
    service: DefinitionServiceDep,
    admin: CurrentAdmin,
) -> StrategyDefinitionOut:
    try:
        record = service.create(
            name=body.name,
            instrument_id=body.instrument_id,
            provider=body.provider,
            timeframe=body.timeframe,
            mode=body.mode,
            min_matches=body.min_matches,
            require_no_conflict=body.require_no_conflict,
            direction=body.direction,
            rules=[rule.model_dump() for rule in body.rules],
            created_by=admin.id,
        )
    except StrategyDefinitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _out(record, service.get(record.id)[1])


@router.get(
    "/strategies/definitions/{definition_id}",
    response_model=StrategyDefinitionOut,
    summary="One composite strategy",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown strategy"}},
)
def get_definition(
    definition_id: int,
    service: DefinitionServiceDep,
    _user: CurrentUser,
) -> StrategyDefinitionOut:
    try:
        record, symbol = service.get(definition_id)
    except StrategyDefinitionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _out(record, symbol)


@router.patch(
    "/strategies/definitions/{definition_id}",
    response_model=StrategyDefinitionOut,
    summary="Update a composite strategy",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def update_definition(
    definition_id: int,
    body: StrategyDefinitionUpdate,
    service: DefinitionServiceDep,
    _admin: CurrentAdmin,
) -> StrategyDefinitionOut:
    changes = body.model_dump(exclude_unset=True)
    if "rules" in changes and changes["rules"] is not None:
        changes["rules"] = [RuleIn(**item).model_dump() for item in changes["rules"]]
    try:
        record, symbol = service.update(definition_id, changes=changes)
    except StrategyDefinitionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StrategyDefinitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _out(record, symbol)


@router.delete(
    "/strategies/definitions/{definition_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a composite strategy",
    responses={401: {"description": "Missing token"}, 403: {"description": "Admin only"}},
)
def delete_definition(
    definition_id: int,
    service: DefinitionServiceDep,
    _admin: CurrentAdmin,
) -> None:
    try:
        service.delete(definition_id)
    except StrategyDefinitionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/strategies/definitions/{definition_id}/scan",
    response_model=StrategyScanOut,
    summary="Evaluate a composite strategy on stored bars",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown strategy"}},
)
def scan_definition(
    definition_id: int,
    service: DefinitionServiceDep,
    _user: CurrentUser,
) -> StrategyScanOut:
    try:
        result = service.scan(definition_id)
    except StrategyDefinitionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StrategyDefinitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return StrategyScanOut(**result)


@router.post(
    "/strategies/definitions/{definition_id}/execute",
    response_model=StrategyExecuteOut,
    summary="Execute the current signal in paper or live mode",
    responses={
        401: {"description": "Missing token"},
        403: {"description": "Admin only"},
        404: {"description": "Unknown strategy"},
    },
)
def execute_definition(
    definition_id: int,
    body: StrategyExecuteIn,
    service: DefinitionServiceDep,
    admin: CurrentAdmin,
) -> StrategyExecuteOut:
    try:
        result = service.execute(
            definition_id,
            qty=body.qty,
            confirm=body.confirm,
            actor=admin.email,
        )
    except StrategyDefinitionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StrategyDefinitionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return StrategyExecuteOut(**result)


@router.get(
    "/strategies/definitions/{definition_id}/signals",
    response_model=list[StrategySignalOut],
    summary="Execution history of a composite strategy",
    responses={401: {"description": "Missing token"}, 404: {"description": "Unknown strategy"}},
)
def definition_signals(
    definition_id: int,
    service: DefinitionServiceDep,
    _user: CurrentUser,
) -> list[StrategySignalOut]:
    try:
        records = service.history(definition_id)
    except StrategyDefinitionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [
        StrategySignalOut(
            id=record.id,
            definition_id=record.definition_id,
            instrument_id=record.instrument_id,
            side=record.side,
            entry=record.entry,
            stop=record.stop,
            take=record.take,
            confidence=record.confidence,
            qty=record.qty,
            reasons=list(record.reasons),
            status=record.status,
            order_ref=record.order_ref,
            message=record.message,
            created_at=datetime.fromisoformat(record.created_at),
        )
        for record in records
    ]
