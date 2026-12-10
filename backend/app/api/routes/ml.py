"""ML training and model registry endpoints (ADR-032/033)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import Engine

from app.api.deps import CurrentUser, get_engine, get_settings
from app.core.config import Settings
from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from app.repositories.instruments import InstrumentRepository
from app.repositories.ml_models import MLModelRepository
from app.services.ml import MLService, MLTrainError

router = APIRouter(tags=["ml"])


class MLWalkForwardRequest(BaseModel):
    instrument_id: int = Field(gt=0)
    timeframe: Timeframe = Timeframe.H1
    horizon: int = Field(default=5, ge=1, le=100)
    windows: int = Field(default=5, ge=2, le=20)
    threshold: float = Field(default=0.55, gt=0.5, lt=1.0)


class MLTrainRequest(BaseModel):
    instrument_id: int = Field(gt=0)
    timeframe: Timeframe = Timeframe.H1
    horizon: int = Field(default=5, ge=1, le=100)
    threshold: float = Field(default=0.55, gt=0.5, lt=1.0)


def _service(settings: Settings, engine: Engine) -> MLService:
    return MLService(
        store=ParquetStore(settings.data_dir),
        instruments=InstrumentRepository(engine),
        models=MLModelRepository(engine),
        model_dir=settings.data_dir / "models",
    )


@router.get("/ml/models")
def list_models(
    _user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> list[dict[str, Any]]:
    return _service(settings, engine).list_models()


@router.post("/ml/models/{model_id}/activate")
def activate_model(
    model_id: int,
    _user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> dict[str, Any]:
    service = _service(settings, engine)
    result = service.activate(model_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="model not found")
    service.write_manifest()
    return result


@router.get("/ml/model")
def model_status(
    _user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
    model_id: int | None = Query(default=None, gt=0),
    instrument_id: int | None = Query(default=None, gt=0),
    timeframe: str | None = Query(default=None),
) -> dict[str, Any]:
    return _service(settings, engine).status(
        model_id=model_id, instrument_id=instrument_id, timeframe=timeframe
    )


@router.post("/ml/train")
def train_model(
    payload: MLTrainRequest,
    _user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> dict[str, Any]:
    try:
        return _service(settings, engine).train(
            instrument_id=payload.instrument_id,
            timeframe=payload.timeframe,
            horizon=payload.horizon,
            threshold=payload.threshold,
        )
    except MLTrainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.delete("/ml/models/{model_id}")
def delete_model(
    model_id: int,
    _user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> dict[str, Any]:
    result = _service(settings, engine).delete(model_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="model not found")
    return result


@router.post("/ml/walk-forward")
def walk_forward(
    payload: MLWalkForwardRequest,
    _user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> dict[str, Any]:
    try:
        return _service(settings, engine).walk_forward(
            instrument_id=payload.instrument_id,
            timeframe=payload.timeframe,
            horizon=payload.horizon,
            windows=payload.windows,
            threshold=payload.threshold,
        )
    except MLTrainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/ml/models/prune")
def prune_models(
    _user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
    keep: int = Query(default=5, ge=1, le=100),
) -> dict[str, Any]:
    try:
        return _service(settings, engine).prune(keep=keep)
    except MLTrainError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
