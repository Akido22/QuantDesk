from __future__ import annotations

from types import SimpleNamespace

from app.services.strategy_definitions import _live_symbol


def test_live_symbol_prefers_the_active_broker_source() -> None:
    instrument = SimpleNamespace(
        sources=[
            SimpleNamespace(provider="moex_iss", provider_symbol="SBER"),
            SimpleNamespace(provider="tbank", provider_symbol="SBER"),
        ]
    )
    live = SimpleNamespace(status=lambda: {"broker": "tbank"})
    assert _live_symbol(instrument, "MOEX:SBER", live) == "SBER"


def test_live_symbol_uses_mt5_source_then_strips_venue() -> None:
    instrument = SimpleNamespace(
        sources=[SimpleNamespace(provider="mt5", provider_symbol="EURUSD")]
    )
    live = SimpleNamespace(status=lambda: {"broker": None})
    assert _live_symbol(instrument, "YF:EURUSD=X", live) == "EURUSD"
    assert _live_symbol(SimpleNamespace(sources=[]), "YF:EURUSD=X", live) == "EURUSD"
