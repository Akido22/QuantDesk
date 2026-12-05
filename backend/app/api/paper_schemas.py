"""HTTP schemas for paper trading and risk limits (SPEC FR-7, FR-9)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.models.market import Timeframe
from app.services.paper import OrderRequest

Side = Literal["buy", "sell"]
RiskAction = Literal["reject", "reduce_size"]


class PaperOrderRequest(BaseModel):
    instrument_id: int
    side: Side
    qty: float = Field(gt=0, le=1_000_000)
    timeframe: Timeframe = Timeframe.H1
    stop: float | None = Field(default=None, gt=0)
    take: float | None = Field(default=None, gt=0)
    strategy_id: int | None = None
    order_type: Literal["market", "limit"] = "market"
    limit_price: float | None = Field(default=None, gt=0)

    def to_request(self) -> OrderRequest:
        return OrderRequest(
            instrument_id=self.instrument_id,
            side=self.side,
            qty=self.qty,
            timeframe=self.timeframe,
            stop=self.stop,
            take=self.take,
            strategy_id=self.strategy_id,
            order_type=self.order_type,
            limit_price=self.limit_price,
        )


class PaperOrderOut(BaseModel):
    id: int
    client_order_id: str
    instrument_id: int
    symbol: str
    side: str
    type: str
    qty: float
    price: float | None
    stop: float | None
    take: float | None
    status: str
    created_at: str
    updated_at: str | None
    error: str | None


class PaperAccountOut(BaseModel):
    account_id: int
    broker: str
    label: str
    mode: str
    currency: str
    cash: float
    equity: float
    initial_balance: float
    unrealized_pnl: float
    realized_pnl: float
    daily_pnl: float
    open_positions: int
    as_of: str


class PaperPositionOut(BaseModel):
    instrument_id: int
    symbol: str
    asset_class: str
    qty: float
    avg_price: float
    mark_price: float
    unrealized_pnl: float
    realized_pnl: float


class RiskLimitOut(BaseModel):
    name: str
    scope: str
    ref_id: int | None = None
    value: float
    action: str
    is_enabled: bool


class RiskLimitUpdate(BaseModel):
    name: str
    value: float = Field(ge=0)
    action: RiskAction = "reject"
    scope: Literal["global", "strategy"] = "global"
    ref_id: int | None = Field(default=None, ge=1)


class RiskLimitsUpdate(BaseModel):
    limits: list[RiskLimitUpdate] = Field(min_length=1, max_length=32)


__all__ = [
    "PaperAccountOut",
    "PaperOrderOut",
    "PaperOrderRequest",
    "PaperPositionOut",
    "RiskLimitOut",
    "RiskLimitsUpdate",
]
