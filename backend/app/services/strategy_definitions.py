"""Application service for user-defined composite strategies (ADR-026)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.exc import IntegrityError

from app.data.providers.registry import ProviderRegistry
from app.models.market import Timeframe
from app.models.strategy_definitions import StrategyDefinitionRecord
from app.repositories.instruments import InstrumentRepository
from app.repositories.strategy_definitions import StrategyDefinitionRepository
from app.services.market_data import MarketDataService
from sdk.composite import (
    IndicatorRule,
    composite_signal,
    evaluate_composite,
    validate_rule,
)


class StrategyDefinitionError(ValueError):
    pass


class StrategyDefinitionNotFoundError(StrategyDefinitionError):
    pass


class StrategyDefinitionService:
    def __init__(
        self,
        definitions: StrategyDefinitionRepository,
        instruments: InstrumentRepository,
        market: MarketDataService,
        providers: ProviderRegistry,
    ) -> None:
        self._definitions = definitions
        self._instruments = instruments
        self._market = market
        self._providers = providers

    def list_all(self) -> list[tuple[StrategyDefinitionRecord, str]]:
        result: list[tuple[StrategyDefinitionRecord, str]] = []
        for record in self._definitions.list_all():
            instrument = self._instruments.get(record.instrument_id)
            result.append((record, instrument.symbol if instrument is not None else "?"))
        return result

    def get(self, definition_id: int) -> tuple[StrategyDefinitionRecord, str]:
        record = self._definitions.get(definition_id)
        if record is None:
            raise StrategyDefinitionNotFoundError(f"strategy {definition_id} not found")
        instrument = self._instruments.get(record.instrument_id)
        return record, instrument.symbol if instrument is not None else "?"

    def create(
        self,
        *,
        name: str,
        instrument_id: int,
        provider: str | None,
        timeframe: Timeframe,
        mode: str,
        min_matches: int,
        require_no_conflict: bool,
        direction: str,
        rules: list[dict[str, object]],
        created_by: int | None,
    ) -> StrategyDefinitionRecord:
        self._validate(instrument_id, provider, timeframe, rules, min_matches)
        try:
            return self._definitions.create(
                name=name,
                instrument_id=instrument_id,
                provider=provider,
                timeframe=timeframe,
                mode=mode,
                min_matches=min_matches,
                require_no_conflict=require_no_conflict,
                direction=direction,
                rules=rules,
                created_by=created_by,
            )
        except IntegrityError as exc:
            raise StrategyDefinitionError(f"strategy name {name!r} already exists") from exc

    def update(
        self,
        definition_id: int,
        *,
        changes: dict[str, Any],
    ) -> tuple[StrategyDefinitionRecord, str]:
        current, _symbol = self.get(definition_id)
        merged = {
            "name": changes.get("name", current.name),
            "instrument_id": changes.get("instrument_id", current.instrument_id),
            "provider": changes.get("provider", current.provider),
            "timeframe": changes.get("timeframe", current.timeframe),
            "mode": changes.get("mode", current.mode),
            "min_matches": changes.get("min_matches", current.min_matches),
            "require_no_conflict": changes.get("require_no_conflict", current.require_no_conflict),
            "direction": changes.get("direction", current.direction),
            "rules": changes.get("rules", list(current.rules)),
            "status": changes.get("status", current.status),
        }
        self._validate(
            int(merged["instrument_id"]),
            merged["provider"],
            merged["timeframe"],
            merged["rules"],
            int(merged["min_matches"]),
        )
        try:
            record = self._definitions.update(
                definition_id,
                name=str(merged["name"]),
                instrument_id=int(merged["instrument_id"]),
                provider=merged["provider"],
                timeframe=merged["timeframe"],
                mode=str(merged["mode"]),
                min_matches=int(merged["min_matches"]),
                require_no_conflict=bool(merged["require_no_conflict"]),
                direction=str(merged["direction"]),
                rules=merged["rules"],
                status=str(merged["status"]),
            )
        except IntegrityError as exc:
            raise StrategyDefinitionError(
                f"strategy name {merged['name']!r} already exists"
            ) from exc
        if record is None:
            raise StrategyDefinitionNotFoundError(f"strategy {definition_id} not found")
        instrument = self._instruments.get(record.instrument_id)
        return record, instrument.symbol if instrument is not None else "?"

    def delete(self, definition_id: int) -> None:
        if not self._definitions.delete(definition_id):
            raise StrategyDefinitionNotFoundError(f"strategy {definition_id} not found")

    def scan(self, definition_id: int) -> dict[str, Any]:
        record, symbol = self.get(definition_id)
        rules = _rules(record.rules)
        payload = self._market.bars(record.instrument_id, record.timeframe, limit=500)
        if payload.frame.is_empty():
            raise StrategyDefinitionError(
                f"no bars for {symbol} {record.timeframe.value}; ingest data first"
            )
        decision = evaluate_composite(
            payload.frame,
            rules,
            min_matches=record.min_matches,
            require_no_conflict=record.require_no_conflict,
            direction=record.direction,  # type: ignore[arg-type]
        )
        signal = composite_signal(
            payload.frame,
            rules,
            min_matches=record.min_matches,
            require_no_conflict=record.require_no_conflict,
            direction=record.direction,  # type: ignore[arg-type]
        )
        return {
            "strategy_id": record.id,
            "instrument_id": record.instrument_id,
            "instrument_symbol": symbol,
            "timeframe": record.timeframe,
            "source": payload.source,
            "bars": payload.frame.height,
            "side": None if decision.side is None else decision.side.value,
            "matches": decision.matches,
            "confidence": decision.confidence,
            "reasons": list(decision.reasons),
            "rule_sides": list(decision.rule_sides),
            "entry": None if signal is None else signal.entry,
            "stop": None if signal is None else signal.stop,
            "take": None if signal is None else signal.take,
        }

    def _validate(
        self,
        instrument_id: int,
        provider: str | None,
        timeframe: Timeframe,
        rules: list[dict[str, object]],
        min_matches: int,
    ) -> None:
        if self._instruments.get(instrument_id) is None:
            raise StrategyDefinitionError(f"instrument {instrument_id} not found")
        if provider is not None and not self._providers.is_implemented(provider):
            raise StrategyDefinitionError(f"provider {provider!r} is not available")
        if len(rules) < 2:
            raise StrategyDefinitionError("at least two rules are required")
        if not 2 <= min_matches <= len(rules):
            raise StrategyDefinitionError("min_matches must be between 2 and the rule count")
        _rules(rules)
        _ = timeframe


def _rules(raw: list[dict[str, object]] | tuple[dict[str, object], ...]) -> list[IndicatorRule]:
    result: list[IndicatorRule] = []
    for item in raw:
        try:
            raw_params = item.get("params")
            if not isinstance(raw_params, list):
                raise ValueError("params must be a list")
            params = tuple(float(str(value)) for value in raw_params)
            raw_value = item.get("value")
            rule = IndicatorRule(
                kind=str(item.get("kind", "")),
                params=tuple(int(value) if value.is_integer() else value for value in params),
                condition=str(item.get("condition", "")),
                value=None if raw_value is None else float(str(raw_value)),
            )
            validate_rule(rule)
        except (TypeError, ValueError) as exc:
            raise StrategyDefinitionError(f"invalid rule: {exc}") from exc
        result.append(rule)
    return result


__all__ = [
    "StrategyDefinitionError",
    "StrategyDefinitionNotFoundError",
    "StrategyDefinitionService",
]
