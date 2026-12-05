"""OptimizationService factory shared by the API and the worker task."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import Engine

from app.core.config import Settings
from app.data.parquet_store import ParquetStore
from app.repositories.instruments import InstrumentRepository
from app.repositories.optimizations import OptimizationRepository
from app.repositories.strategies import StrategyRepository
from app.services.optimization import OptimizationService


def build_optimization_service(
    settings: Settings,
    engine: Engine,
    *,
    enqueue: Callable[[int], None] | None = None,
) -> OptimizationService:
    return OptimizationService(
        store=ParquetStore(settings.data_dir),
        data_dir=settings.data_dir,
        engine=engine,
        jobs=OptimizationRepository(engine),
        strategies=StrategyRepository(engine),
        instruments=InstrumentRepository(engine),
        report_dir=settings.data_dir / "reports",
        enqueue=enqueue,
    )


__all__ = ["build_optimization_service"]
