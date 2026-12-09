"""Aggregated `/api/v1` router."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import (
    auth,
    backtests,
    live,
    market,
    ml,
    optimizations,
    paper,
    signals,
    status,
    strategy_definitions,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(status.router)
api_router.include_router(market.router)
api_router.include_router(ml.router)
api_router.include_router(signals.router)
api_router.include_router(strategy_definitions.router)
api_router.include_router(backtests.router)
api_router.include_router(optimizations.router)
api_router.include_router(paper.router)
api_router.include_router(live.router)
