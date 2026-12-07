"""Executed/rejected signals of user-defined strategies."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StrategyDefinitionSignalRecord:
    id: int
    definition_id: int
    instrument_id: int
    side: str
    entry: float
    stop: float
    take: float
    confidence: float
    qty: float
    reasons: tuple[str, ...]
    status: str
    order_ref: str | None
    message: str | None
    created_at: str


__all__ = ["StrategyDefinitionSignalRecord"]
