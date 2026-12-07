"""User-defined composite strategies (ADR-026)."""

from __future__ import annotations

from dataclasses import dataclass

from app.models.market import Timeframe


@dataclass(frozen=True, slots=True)
class StrategyDefinitionRecord:
    id: int
    name: str
    instrument_id: int
    provider: str | None
    timeframe: Timeframe
    mode: str
    min_matches: int
    require_no_conflict: bool
    direction: str
    rules: tuple[dict[str, object], ...]
    status: str
    created_at: str
    updated_at: str


__all__ = ["StrategyDefinitionRecord"]
