"""HTTP schemas for walk-forward optimization (SPEC FR-6)."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.market import Timeframe
from app.services.optimization import OptimizationParams

Objective = Literal["sharpe", "total_return_pct", "profit_factor", "calmar", "expectancy"]
Sampler = Literal["grid", "random", "optuna"]


class OptimizationRequest(BaseModel):
    strategy_key: str = Field(examples=["ema_cross"])
    instrument_ids: list[int] = Field(min_length=1, max_length=5, examples=[[4]])
    timeframe: Timeframe = Timeframe.H1
    start: date
    end: date
    objective: Objective = "sharpe"
    sampler: Sampler = "random"
    trials: int = Field(default=50, ge=1, le=2000)
    train_days: int = Field(default=30, ge=1, le=365)
    test_days: int = Field(default=7, ge=1, le=365)
    step_days: int = Field(default=7, ge=1, le=365)
    anchored: bool = False
    workers: int = Field(default=4, ge=1, le=8)
    initial_cash: float = Field(default=10_000.0, gt=0, le=1e9)
    commission_bps: float = Field(default=5.0, ge=0, le=1000)
    spread_bps: float = Field(default=2.0, ge=0, le=1000)
    slippage_bps: float = Field(default=1.0, ge=0, le=1000)

    def to_params(self) -> OptimizationParams:
        return OptimizationParams(
            strategy_key=self.strategy_key,
            instrument_ids=tuple(self.instrument_ids),
            timeframe=self.timeframe,
            start=self.start,
            end=self.end,
            objective=self.objective,
            sampler=self.sampler,
            trials=self.trials,
            train_days=self.train_days,
            test_days=self.test_days,
            step_days=self.step_days,
            anchored=self.anchored,
            workers=self.workers,
            initial_cash=self.initial_cash,
            commission_bps=self.commission_bps,
            spread_bps=self.spread_bps,
            slippage_bps=self.slippage_bps,
        )


class OptimizationCreated(BaseModel):
    job_id: int
    status: str


class OptimizationJobOut(BaseModel):
    job_id: int
    status: str
    strategy_key: str
    timeframe: str
    instrument_ids: list[int]
    period: dict[str, str]
    objective: str
    sampler: str
    trials: int
    train_days: int
    test_days: int
    step_days: int
    anchored: bool
    workers: int
    status_detail: dict[str, Any]
    best_params: dict[str, Any] | None
    metrics: dict[str, Any] | None
    error: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None


class CancelResult(BaseModel):
    job_id: int
    cancelled: bool
    status: str


__all__ = [
    "CancelResult",
    "OptimizationCreated",
    "OptimizationJobOut",
    "OptimizationRequest",
]
