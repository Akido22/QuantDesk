"""ML training endpoints (ADR-032)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import Engine

from app.api.deps import CurrentUser, get_engine, get_settings
from app.core.config import Settings
from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from app.repositories.instruments import InstrumentRepository
from app.services.ml import MLService, MLTrainError

router = APIRouter(tags=["ml"])


class MLTrainRequest(BaseModel):
    instrument_id: int = Field(gt=0)
    timeframe: Timeframe = Timeframe.H1
    horizon: int = Field(default=5, ge=1, le=100)
    threshold: float = Field(default=0.55, gt=0.5, lt=1.0)


def _service(settings: Settings, engine: Engine) -> MLService:
    return MLService(
        store=ParquetStore(settings.data_dir),
        instruments=InstrumentRepository(engine),
        model_path=settings.data_dir / "models" / "latest.json",
    )


@router.get("/ml/model")
def model_status(
    _user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> dict[str, Any]:
    return _service(settings, engine).status()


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
