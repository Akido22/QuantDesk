"""HTTP schemas for user-defined strategies (ADR-026)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.market import Timeframe

DefinitionMode = Literal["signal", "paper", "live"]
DefinitionDirection = Literal["both", "buy", "sell"]
DefinitionStatus = Literal["active", "paused"]


class IndicatorParamOut(BaseModel):
    name: str
    type: str
    default: float
    min: float
    max: float


class IndicatorCatalogOut(BaseModel):
    kind: str
    title: str
    params: list[IndicatorParamOut]
    conditions: list[str]
    warmup: int
    description: str


class RuleIn(BaseModel):
    kind: str = Field(min_length=1, max_length=40)
    params: list[float] = Field(min_length=1, max_length=6)
    condition: str = Field(min_length=1, max_length=40)
    value: float | None = None


class StrategyDefinitionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    instrument_id: int = Field(gt=0)
    provider: str | None = Field(default=None, max_length=40)
    timeframe: Timeframe = Timeframe.H1
    mode: DefinitionMode = "signal"
    min_matches: int = Field(default=2, ge=2, le=6)
    require_no_conflict: bool = True
    direction: DefinitionDirection = "both"
    rules: list[RuleIn] = Field(min_length=2, max_length=6)


class StrategyDefinitionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    instrument_id: int | None = Field(default=None, gt=0)
    provider: str | None = Field(default=None, max_length=40)
    timeframe: Timeframe | None = None
    mode: DefinitionMode | None = None
    min_matches: int | None = Field(default=None, ge=2, le=6)
    require_no_conflict: bool | None = None
    direction: DefinitionDirection | None = None
    rules: list[RuleIn] | None = Field(default=None, min_length=2, max_length=6)
    status: DefinitionStatus | None = None


class StrategyExecuteIn(BaseModel):
    qty: float = Field(gt=0, le=1_000_000)
    confirm: bool = False


class StrategyExecuteOut(BaseModel):
    definition_id: int
    side: str
    qty: float
    status: str
    order_ref: str | None
    message: str | None


class StrategySignalOut(BaseModel):
    id: int
    definition_id: int
    instrument_id: int
    side: str
    entry: float
    stop: float
    take: float
    confidence: float
    qty: float
    reasons: list[str]
    status: str
    order_ref: str | None
    message: str | None
    created_at: datetime


class StrategyDefinitionOut(BaseModel):
    id: int
    name: str
    instrument_id: int
    instrument_symbol: str
    provider: str | None
    timeframe: Timeframe
    mode: DefinitionMode
    min_matches: int
    require_no_conflict: bool
    direction: DefinitionDirection
    rules: list[RuleIn]
    status: DefinitionStatus
    created_at: datetime
    updated_at: datetime


class StrategyScanOut(BaseModel):
    strategy_id: int
    instrument_id: int
    instrument_symbol: str
    timeframe: Timeframe
    source: str | None
    bars: int
    side: Literal["buy", "sell"] | None
    matches: int
    confidence: float
    reasons: list[str]
    rule_sides: list[int]
    entry: float | None
    stop: float | None
    take: float | None


__all__ = [
    "IndicatorCatalogOut",
    "IndicatorParamOut",
    "RuleIn",
    "StrategyDefinitionCreate",
    "StrategyDefinitionOut",
    "StrategyDefinitionUpdate",
    "StrategyExecuteIn",
    "StrategyExecuteOut",
    "StrategyScanOut",
    "StrategySignalOut",
]
