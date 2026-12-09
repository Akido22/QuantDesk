"""HTTP schemas for backtests (SPEC FR-5)."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from app.models.market import Timeframe
from app.services.backtest import BacktestParams, PortfolioAllocation


class AllocationIn(BaseModel):
    instrument_id: int = Field(gt=0)
    strategy_key: str = Field(min_length=1)
    weight_pct: float = Field(default=100.0, gt=0, le=100)


class BacktestRequest(BaseModel):
    strategy_key: str = Field(default="portfolio", examples=["ema_cross", "portfolio"])
    instrument_ids: list[int] = Field(min_length=1, max_length=20, examples=[[2]])
    timeframe: Timeframe = Timeframe.H1
    start: date
    end: date
    initial_cash: float = Field(default=10_000.0, gt=0, le=1e9)
    position_size_pct: float = Field(default=100.0, gt=0, le=100)
    max_holding_bars: int = Field(default=0, ge=0, le=10_000)
    participation: float = Field(default=1.0, gt=0, le=1)
    allow_shorts: bool = False
    allocations: list[AllocationIn] | None = None
    commission_bps: float = Field(default=5.0, ge=0, le=1000)
    spread_bps: float = Field(default=2.0, ge=0, le=1000)
    slippage_bps: float = Field(default=1.0, ge=0, le=1000)

    def to_params(self) -> BacktestParams:
        return BacktestParams(
            strategy_key=self.strategy_key,
            instrument_ids=tuple(self.instrument_ids),
            timeframe=self.timeframe,
            start=self.start,
            end=self.end,
            initial_cash=self.initial_cash,
            position_size_pct=self.position_size_pct,
            max_holding_bars=self.max_holding_bars,
            participation=self.participation,
            allow_shorts=self.allow_shorts,
            allocations=tuple(
                PortfolioAllocation(
                    instrument_id=item.instrument_id,
                    strategy_key=item.strategy_key,
                    weight_pct=item.weight_pct,
                )
                for item in (self.allocations or [])
            ),
            commission_bps=self.commission_bps,
            spread_bps=self.spread_bps,
            slippage_bps=self.slippage_bps,
        )


class BacktestSummary(BaseModel):
    run_id: int
    status: str
    strategy_key: str
    timeframe: Timeframe
    period: dict[str, str]
    instruments: list[dict[str, Any]]
    metrics: dict[str, float | int]
    pnl_histogram: dict[str, int]
    bars_processed: int
    duration_ms: float
    result_hash: str


class RunListItem(BaseModel):
    run_id: int
    status: str
    strategy_key: str | None
    timeframe: Timeframe | None
    period: dict[str, str | None]
    instrument_ids: list[int]
    started_at: str | None
    finished_at: str | None
    metrics: dict[str, Any]
    result_hash: str | None


__all__ = ["BacktestRequest", "BacktestSummary", "RunListItem"]
