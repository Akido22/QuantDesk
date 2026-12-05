"""HTTP schemas for live trading (SPEC FR-8)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.services.live import LiveOrderRequest
from engine.execution import OrderType


class LiveOrderIn(BaseModel):
    symbol: str = Field(examples=["BTCUSDT"])
    side: Literal["buy", "sell"]
    qty: float = Field(gt=0, le=1_000_000)
    order_type: Literal["market", "limit"] = "market"
    price: float | None = Field(default=None, gt=0)
    stop: float | None = Field(default=None, gt=0)
    take: float | None = Field(default=None, gt=0)

    def to_request(self) -> LiveOrderRequest:
        return LiveOrderRequest(
            symbol=self.symbol.upper(),
            side=self.side,
            qty=self.qty,
            order_type=OrderType.LIMIT if self.order_type == "limit" else OrderType.MARKET,
            price=self.price,
            stop=self.stop,
            take=self.take,
        )


class LiveStatusOut(BaseModel):
    master_enabled: bool
    enabled: bool
    armed: bool
    broker_configured: bool
    broker: str | None
    broker_healthy: bool
    environment: str
    balance: dict[str, Any] | None
    confirm_phrase: str
    arm_ttl_seconds: int
    allow_shorts: bool = False


class PreflightOut(BaseModel):
    ok: bool
    nonce: str
    checks: list[dict[str, Any]]
    balance: dict[str, Any]
    reconciliation: dict[str, Any] | None = None


class ArmIn(BaseModel):
    nonce: str


class ArmOut(BaseModel):
    token: str
    expires_in: int


class EnableIn(BaseModel):
    token: str
    confirm: str


class LiveOrderOut(BaseModel):
    order_id: str
    client_order_id: str
    symbol: str
    side: str
    qty: float
    filled_qty: float
    avg_price: float | None
    status: str


class KillSwitchOut(BaseModel):
    cancelled: int
    failed: list[str]
    flattened: int = 0
    flatten_failed: list[str] = []
    enabled: bool


__all__ = [
    "ArmIn",
    "ArmOut",
    "EnableIn",
    "KillSwitchOut",
    "LiveOrderIn",
    "LiveOrderOut",
    "LiveStatusOut",
    "PreflightOut",
]
