"""PaperTradingService factory shared by the API/worker/tests."""

from __future__ import annotations

from sqlalchemy import Engine

from app.core.config import Settings
from app.data.duckdb_query import BarQueryEngine
from app.data.parquet_store import ParquetStore
from app.repositories.audit import AuditRepository
from app.repositories.instruments import InstrumentRepository
from app.repositories.paper import PaperRepository
from app.services.paper import PaperTradingService


def build_paper_service(settings: Settings, engine: Engine) -> PaperTradingService:
    store = ParquetStore(settings.data_dir)
    return PaperTradingService(
        store=store,
        bars=BarQueryEngine(store),
        paper=PaperRepository(engine),
        instruments=InstrumentRepository(engine),
        audit=AuditRepository(engine),
        commission_bps=settings.paper_commission_bps,
        allow_shorts=settings.paper_allow_shorts,
    )


__all__ = ["build_paper_service"]
