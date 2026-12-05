from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine

from app.core.config import Settings
from app.data.duckdb_query import BarQueryEngine
from app.data.parquet_store import ParquetStore
from app.models.market import Bar, Timeframe
from app.repositories.audit import AuditRepository
from app.repositories.instruments import InstrumentRepository
from app.repositories.paper import PaperRepository
from app.services.paper import (
    OrderRequest,
    PaperRiskBlockedError,
    PaperTradingError,
    PaperTradingService,
)


def seed_bars(store: ParquetStore, engine: Engine) -> int:
    instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
    assert instrument is not None
    end = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    bars = [
        Bar(
            instrument_id=instrument.id,
            ts=end - timedelta(hours=100 - index),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.0,
            volume=1000.0,
        )
        for index in range(100)
    ]
    store.write_silver_bars(
        instrument_id=instrument.id,
        timeframe=Timeframe.H1,
        bars=bars,
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )
    return instrument.id


@pytest.fixture()
def paper_service(
    settings: Settings, engine: Engine, store: ParquetStore, bar_engine: BarQueryEngine
) -> tuple[PaperTradingService, int, PaperRepository]:
    instrument_id = seed_bars(store, engine)
    repository = PaperRepository(engine)
    service = PaperTradingService(
        store=store,
        bars=bar_engine,
        paper=repository,
        instruments=InstrumentRepository(engine),
        audit=AuditRepository(engine),
        commission_bps=5.0,
    )
    return service, instrument_id, repository


def test_initial_account(paper_service: tuple[PaperTradingService, int, PaperRepository]) -> None:
    service, _, _ = paper_service
    summary = service.account_summary()
    assert summary["cash"] == pytest.approx(100_000.0)
    assert summary["equity"] == pytest.approx(100_000.0)
    assert summary["mode"] == "paper"
    assert summary["open_positions"] == 0


def test_buy_fills_and_updates_account(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, instrument_id, _repository = paper_service
    order = service.place_order(
        OrderRequest(instrument_id=instrument_id, side="buy", qty=10), actor="admin@test"
    )
    assert order["status"] == "filled"
    assert order["price"] == pytest.approx(100.0)
    summary = service.account_summary()
    assert summary["cash"] == pytest.approx(98_999.5)  # 1000 notional + 0.5 fee
    assert summary["equity"] == pytest.approx(99_999.5)
    positions = service.list_positions()
    assert positions[0]["qty"] == pytest.approx(10.0)
    assert positions[0]["avg_price"] == pytest.approx(100.0)
    audits = AuditRepository(engine).recent(10)
    assert any(record.action == "paper.order_filled" for record in audits)


def test_sell_closes_and_realizes_pnl(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, instrument_id, _ = paper_service
    service.place_order(
        OrderRequest(instrument_id=instrument_id, side="buy", qty=10), actor="admin@test"
    )
    sell = service.place_order(
        OrderRequest(instrument_id=instrument_id, side="sell", qty=5), actor="admin@test"
    )
    assert sell["status"] == "filled"
    positions = service.list_positions()
    assert positions[0]["qty"] == pytest.approx(5.0)
    assert positions[0]["realized_pnl"] == pytest.approx(-0.25)  # exit fee only (flat price)
    summary = service.account_summary()
    assert summary["realized_pnl"] == pytest.approx(-0.25)
    assert summary["cash"] == pytest.approx(99_499.25)


def test_short_sell_is_blocked_and_persisted(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, instrument_id, _ = paper_service
    with pytest.raises(PaperRiskBlockedError) as caught:
        service.place_order(
            OrderRequest(instrument_id=instrument_id, side="sell", qty=1), actor="admin@test"
        )
    assert "short selling" in str(caught.value)
    orders = service.list_orders()
    assert orders[0]["status"] == "rejected"
    assert "short selling" in (orders[0]["error"] or "")
    audits = AuditRepository(engine).recent(10)
    assert any(record.action == "paper.order_rejected" for record in audits)


def test_order_size_is_reduced_by_limit(
    paper_service: tuple[PaperTradingService, int, PaperRepository],
) -> None:
    service, instrument_id, _ = paper_service
    service.update_limits(
        [{"name": "max_order_notional", "value": 500.0, "action": "reduce_size"}],
        actor="admin@test",
    )
    order = service.place_order(
        OrderRequest(instrument_id=instrument_id, side="buy", qty=100), actor="admin@test"
    )
    assert order["qty"] == pytest.approx(5.0)
    assert order["status"] == "filled"


def test_daily_loss_blocks_new_orders(
    paper_service: tuple[PaperTradingService, int, PaperRepository],
) -> None:
    service, instrument_id, repository = paper_service
    account = repository.get_paper_account()
    assert account is not None
    equity_minor = account.cash_minor
    repository.update_account(
        account.id,
        day_start_equity_minor=equity_minor + 300_000,
        day_start_date=datetime.now(UTC).date().isoformat(),
    )
    with pytest.raises(PaperRiskBlockedError) as caught:
        service.place_order(
            OrderRequest(instrument_id=instrument_id, side="buy", qty=1), actor="admin@test"
        )
    assert "daily loss" in str(caught.value)


def test_limits_update_is_audited(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, _, _ = paper_service
    limits = service.update_limits(
        [{"name": "max_leverage", "value": 0.25, "action": "reject"}], actor="admin@test"
    )
    updated = next(item for item in limits if item["name"] == "max_leverage")
    assert updated["value"] == pytest.approx(0.25)
    audits = AuditRepository(engine).recent(10)
    assert any(record.action == "risk.limits_updated" for record in audits)


def test_unknown_limit_is_rejected(
    paper_service: tuple[PaperTradingService, int, PaperRepository],
) -> None:
    service, _, _ = paper_service
    with pytest.raises(PaperTradingError):
        service.update_limits(
            [{"name": "max_everything", "value": 1.0, "action": "reject"}], actor="admin@test"
        )


def test_no_bars_means_no_trade(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, _, _ = paper_service
    btc = InstrumentRepository(engine).get_by_symbol("BINANCE:BTCUSDT")
    assert btc is not None
    with pytest.raises(PaperTradingError, match="no 1h bars"):
        service.place_order(
            OrderRequest(instrument_id=btc.id, side="buy", qty=1), actor="admin@test"
        )


def test_unknown_instrument_and_bad_side_are_rejected(
    paper_service: tuple[PaperTradingService, int, PaperRepository],
) -> None:
    service, instrument_id, _ = paper_service
    with pytest.raises(PaperTradingError, match="unknown instrument"):
        service.place_order(
            OrderRequest(instrument_id=999_999, side="buy", qty=1), actor="admin@test"
        )
    with pytest.raises(PaperTradingError, match="unsupported side"):
        service.place_order(
            OrderRequest(instrument_id=instrument_id, side="hold", qty=1), actor="admin@test"
        )
    with pytest.raises(PaperTradingError, match="qty must be positive"):
        service.place_order(
            OrderRequest(instrument_id=instrument_id, side="buy", qty=0), actor="admin@test"
        )


def test_limits_validation_branches(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, _, _ = paper_service
    with pytest.raises(PaperTradingError, match="unknown action"):
        service.update_limits(
            [{"name": "max_order_notional", "value": 1, "action": "explode"}],
            actor="admin@test",
        )
    with pytest.raises(PaperTradingError, match="invalid value"):
        service.update_limits(
            [{"name": "max_order_notional", "value": -1, "action": "reject"}],
            actor="admin@test",
        )
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "DELETE FROM risk_limits WHERE scope = 'global' AND name = 'max_leverage'"
        )
    with pytest.raises(PaperTradingError, match="not configured"):
        service.update_limits(
            [{"name": "max_leverage", "value": 1, "action": "reject"}], actor="admin@test"
        )


def test_instrument_scope_and_unknown_limits_are_ignored(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, instrument_id, _ = paper_service
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)"
            " VALUES ('instrument', ?, 'max_order_notional', 1.0, 'reject', 1)",
            (instrument_id,),
        )
        connection.exec_driver_sql(
            "INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)"
            " VALUES ('global', NULL, 'mystery_limit', 1.0, 'reject', 1)"
        )
    order = service.place_order(
        OrderRequest(instrument_id=instrument_id, side="buy", qty=1), actor="admin@test"
    )
    assert order["status"] == "filled"


def test_position_without_bars_uses_avg_price_as_mark(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, _, repository = paper_service
    btc = InstrumentRepository(engine).get_by_symbol("BINANCE:BTCUSDT")
    assert btc is not None
    account = repository.get_paper_account()
    assert account is not None
    repository.upsert_position(account.id, btc.id, qty=1.0, avg_price=50.0, realized_pnl_minor=0)
    positions = service.list_positions()
    assert positions[0]["mark_price"] == pytest.approx(50.0)


def test_missing_or_disabled_account_is_rejected(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    service, _, _ = paper_service
    with engine.begin() as connection:
        connection.exec_driver_sql("UPDATE accounts SET is_enabled = 0 WHERE mode = 'paper'")
    with pytest.raises(PaperTradingError, match="disabled"):
        service.account_summary()
    with engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM accounts WHERE mode = 'paper'")
    with pytest.raises(PaperTradingError, match="not configured"):
        service.account_summary()


def test_strategy_limit_overrides_global_for_matching_strategy(
    paper_service: tuple[PaperTradingService, int, PaperRepository], engine: Engine
) -> None:
    from app.repositories.strategies import StrategyRepository

    service, instrument_id, _ = paper_service
    strategy = StrategyRepository(engine).get_by_key("ema_cross")
    assert strategy is not None
    service.update_limits(
        [
            {
                "name": "max_order_notional",
                "value": 1.0,
                "action": "reject",
                "scope": "strategy",
                "ref_id": strategy.id,
            }
        ],
        actor="admin@test",
    )
    with pytest.raises(PaperRiskBlockedError, match="max_order_notional"):
        service.place_order(
            OrderRequest(
                instrument_id=instrument_id,
                side="buy",
                qty=10,
                strategy_id=strategy.id,
            ),
            actor="admin@test",
        )
    other = service.place_order(
        OrderRequest(instrument_id=instrument_id, side="buy", qty=1),
        actor="admin@test",
    )
    assert other["status"] == "filled"


def test_limit_buy_below_market_stays_pending_then_fills(
    paper_service: tuple[PaperTradingService, int, PaperRepository],
    store: ParquetStore,
    engine: Engine,
) -> None:
    from app.models.market import Bar, Timeframe
    from app.repositories.instruments import InstrumentRepository

    service, instrument_id, _ = paper_service
    order = service.place_order(
        OrderRequest(
            instrument_id=instrument_id,
            side="buy",
            qty=1,
            order_type="limit",
            limit_price=50.0,
        ),
        actor="admin@test",
    )
    assert order["status"] == "pending"
    assert service.list_positions() == []
    assert service.process_pending_orders() == {"filled": 0, "rejected": 0}

    instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
    assert instrument is not None
    bars = [
        Bar(
            instrument_id=instrument_id,
            ts=order["created_at"]
            and __import__("datetime").datetime.fromisoformat(order["created_at"]),
            open=40.0,
            high=41.0,
            low=39.0,
            close=40.0,
            volume=1000.0,
        )
    ]
    store.write_silver_bars(
        instrument_id=instrument_id,
        timeframe=Timeframe.H1,
        bars=bars,
        source="test",
        is_delayed=False,
        volume_unit="shares",
    )
    processed = service.process_pending_orders()
    assert processed["filled"] == 1
    positions = service.list_positions()
    assert positions[0]["qty"] == pytest.approx(1.0)


def test_limit_buy_above_market_fills_immediately(
    paper_service: tuple[PaperTradingService, int, PaperRepository],
) -> None:
    service, instrument_id, _ = paper_service
    order = service.place_order(
        OrderRequest(
            instrument_id=instrument_id,
            side="buy",
            qty=1,
            order_type="limit",
            limit_price=110.0,
        ),
        actor="admin@test",
    )
    assert order["status"] == "filled"
    assert order["price"] == pytest.approx(100.0)


def test_limit_order_requires_price(
    paper_service: tuple[PaperTradingService, int, PaperRepository],
) -> None:
    service, instrument_id, _ = paper_service
    with pytest.raises(PaperTradingError, match="limit_price"):
        service.place_order(
            OrderRequest(instrument_id=instrument_id, side="buy", qty=1, order_type="limit"),
            actor="admin@test",
        )


@pytest.fixture()
def short_paper_service(
    settings: Settings, engine: Engine, store: ParquetStore, bar_engine: BarQueryEngine
) -> tuple[PaperTradingService, int, PaperRepository]:
    instrument_id = seed_bars(store, engine)
    repository = PaperRepository(engine)
    service = PaperTradingService(
        store=store,
        bars=bar_engine,
        paper=repository,
        instruments=InstrumentRepository(engine),
        audit=AuditRepository(engine),
        commission_bps=5.0,
        allow_shorts=True,
    )
    return service, instrument_id, repository


def test_short_sell_opens_negative_position_and_buy_covers(
    short_paper_service: tuple[PaperTradingService, int, PaperRepository],
) -> None:
    service, instrument_id, _ = short_paper_service
    opened = service.place_order(
        OrderRequest(instrument_id=instrument_id, side="sell", qty=10),
        actor="admin@test",
    )
    assert opened["status"] == "filled"
    positions = service.list_positions()
    assert positions[0]["qty"] == pytest.approx(-10.0)
    account = service.account_summary()
    assert account["cash"] == pytest.approx(100_999.5)

    covered = service.place_order(
        OrderRequest(instrument_id=instrument_id, side="buy", qty=10),
        actor="admin@test",
    )
    assert covered["status"] == "filled"
    assert service.list_positions() == []
    account = service.account_summary()
    assert account["cash"] == pytest.approx(99_999.0)
    assert account["equity"] == pytest.approx(99_999.0)


def test_short_sell_is_blocked_when_disabled(
    paper_service: tuple[PaperTradingService, int, PaperRepository],
) -> None:
    service, instrument_id, _ = paper_service
    with pytest.raises(PaperRiskBlockedError, match="short selling is disabled"):
        service.place_order(
            OrderRequest(instrument_id=instrument_id, side="sell", qty=1),
            actor="admin@test",
        )
