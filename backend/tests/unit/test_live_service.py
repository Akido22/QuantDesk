from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.config import Settings
from app.repositories.audit import AuditRepository
from app.repositories.live import LiveRepository
from app.repositories.paper import PaperRepository
from app.services.live import (
    CONFIRM_PHRASE,
    LiveArmError,
    LiveOrderRequest,
    LiveRiskBlockedError,
    LiveTradingDisabledError,
    LiveTradingError,
    LiveTradingService,
)
from engine.execution import (
    BrokerBalance,
    BrokerError,
    BrokerOrder,
    BrokerPosition,
    OrderIntent,
)


class FakeBroker:
    name = "fake"

    def __init__(self) -> None:
        self.orders: list[OrderIntent] = []
        self.cancelled: list[str] = []
        self.open_orders: list[BrokerOrder] = []
        self.positions: list[BrokerPosition] = []
        self.order_status = "Filled"
        self.fail_place = False

    def health(self) -> bool:
        return True

    def get_balance(self) -> BrokerBalance:
        return BrokerBalance(currency="USD", cash=1000.0, equity=1000.0, available=1000.0)

    def get_positions(self) -> list[BrokerPosition]:
        return self.positions

    def place_order(self, intent: OrderIntent) -> BrokerOrder:
        if self.fail_place:
            raise BrokerError("exchange rejected")
        self.orders.append(intent)
        return BrokerOrder(
            order_id="oid-1",
            client_order_id=intent.client_order_id,
            symbol=intent.symbol,
            side=intent.side,
            qty=intent.qty,
            filled_qty=0.0,
            avg_price=None,
            status="submitted",
        )

    def cancel_order(
        self, *, symbol: str, order_id: str | None = None, client_order_id: str | None = None
    ) -> bool:
        self.cancelled.append(order_id or client_order_id or "")
        return True

    def get_order(
        self, *, symbol: str, order_id: str | None = None, client_order_id: str | None = None
    ) -> BrokerOrder | None:
        for intent in self.orders:
            if intent.client_order_id == client_order_id:
                return BrokerOrder(
                    order_id="oid-1",
                    client_order_id=intent.client_order_id,
                    symbol=intent.symbol,
                    side=intent.side,
                    qty=intent.qty,
                    filled_qty=intent.qty,
                    avg_price=100.0,
                    status=self.order_status,
                )
        return None

    def get_open_orders(self) -> list[BrokerOrder]:
        return self.open_orders

    def get_price(self, symbol: str) -> float:
        return 100.0


@pytest.fixture()
def live_service(settings: Settings, engine: Engine) -> tuple[LiveTradingService, FakeBroker]:
    broker = FakeBroker()
    settings.live_trading_enabled = True
    service = LiveTradingService(
        broker=broker,
        settings=settings,
        limits=PaperRepository(engine),
        orders=LiveRepository(engine),
        audit=AuditRepository(engine),
    )
    return service, broker


class FakeStream:
    def __init__(self) -> None:
        self.started = 0
        self.stopped = 0
        self.on_order: Any = None
        self.on_execution: Any = None

    def start(self, on_order, on_execution) -> None:  # type: ignore[no-untyped-def]
        self.started += 1
        self.on_order = on_order
        self.on_execution = on_execution

    def stop(self) -> None:
        self.stopped += 1


def arm_and_enable(service: LiveTradingService) -> None:
    nonce = service.preflight("admin@test")["nonce"]
    token = service.arm(nonce=nonce, actor="admin@test")["token"]
    service.enable(token=token, confirm=CONFIRM_PHRASE, actor="admin@test")


def test_master_switch_blocks_everything(settings: Settings, engine: Engine) -> None:
    service = LiveTradingService(
        broker=FakeBroker(),
        settings=settings,
        limits=PaperRepository(engine),
        orders=LiveRepository(engine),
        audit=AuditRepository(engine),
    )
    assert service.status()["master_enabled"] is False
    with pytest.raises(LiveTradingDisabledError):
        service.preflight("admin@test")
    with pytest.raises(LiveTradingDisabledError):
        service.place_order(
            LiveOrderRequest(symbol="BTCUSDT", side="buy", qty=1), actor="admin@test"
        )


def test_three_step_enable(live_service: tuple[LiveTradingService, FakeBroker]) -> None:
    service, _ = live_service
    with pytest.raises(LiveTradingDisabledError):
        service.place_order(
            LiveOrderRequest(symbol="BTCUSDT", side="buy", qty=1), actor="admin@test"
        )
    nonce = service.preflight("admin@test")["nonce"]
    with pytest.raises(LiveArmError):
        service.arm(nonce="wrong", actor="admin@test")
    token = service.arm(nonce=nonce, actor="admin@test")["token"]
    with pytest.raises(LiveArmError):
        service.enable(token=token, confirm="yes", actor="admin@test")
    service.enable(token=token, confirm=CONFIRM_PHRASE, actor="admin@test")
    assert service.status()["enabled"] is True
    service.disable(actor="admin@test")
    assert service.status()["enabled"] is False


def test_place_order_passes_risk_and_broker(
    live_service: tuple[LiveTradingService, FakeBroker],
) -> None:
    service, broker = live_service
    arm_and_enable(service)
    order = service.place_order(
        LiveOrderRequest(symbol="BTCUSDT", side="buy", qty=1), actor="admin@test"
    )
    assert order["status"] == "submitted"
    assert len(broker.orders) == 1
    assert broker.orders[0].client_order_id.startswith("qd-")


def test_risk_limit_blocks_live_order(
    live_service: tuple[LiveTradingService, FakeBroker], engine: Engine
) -> None:
    service, broker = live_service
    paper = PaperRepository(engine)
    paper.update_limit("max_order_notional", value=0.0, action="reject")
    arm_and_enable(service)
    with pytest.raises(LiveRiskBlockedError) as caught:
        service.place_order(
            LiveOrderRequest(symbol="BTCUSDT", side="buy", qty=1, price=100.0),
            actor="admin@test",
        )
    assert "max_order_notional" in str(caught.value)
    assert broker.orders == []


def test_broker_error_propagates(live_service: tuple[LiveTradingService, FakeBroker]) -> None:
    service, broker = live_service
    broker.fail_place = True
    arm_and_enable(service)
    with pytest.raises(BrokerError):
        service.place_order(
            LiveOrderRequest(symbol="BTCUSDT", side="buy", qty=1, price=100.0),
            actor="admin@test",
        )


def test_kill_switch_cancels_and_disarms(
    live_service: tuple[LiveTradingService, FakeBroker],
) -> None:
    service, broker = live_service
    broker.open_orders = [
        BrokerOrder(
            order_id="a",
            client_order_id="qa",
            symbol="BTCUSDT",
            side="buy",
            qty=1,
            filled_qty=0,
            avg_price=None,
            status="submitted",
        ),
        BrokerOrder(
            order_id="b",
            client_order_id="qb",
            symbol="ETHUSDT",
            side="sell",
            qty=2,
            filled_qty=0,
            avg_price=None,
            status="submitted",
        ),
    ]
    arm_and_enable(service)
    result = service.kill_switch(actor="admin@test")
    assert result["cancelled"] == 2
    assert broker.cancelled == ["a", "b"]
    assert result["enabled"] is False


def test_status_without_broker(settings: Settings, engine: Engine) -> None:
    settings.live_trading_enabled = True
    service = LiveTradingService(
        broker=None,
        settings=settings,
        limits=PaperRepository(engine),
        orders=LiveRepository(engine),
        audit=AuditRepository(engine),
    )
    status = service.status()
    assert status["broker_configured"] is False
    assert status["broker_healthy"] is False
    with pytest.raises(LiveTradingDisabledError):
        service.preflight("admin@test")


def test_place_order_persists_and_reconciles(
    live_service: tuple[LiveTradingService, FakeBroker], engine: Engine
) -> None:
    service, _broker = live_service
    arm_and_enable(service)
    order = service.place_order(
        LiveOrderRequest(symbol="BTCUSDT", side="buy", qty=1),
        actor="admin@test",
    )
    assert order["status"] == "submitted"
    account_id = LiveRepository(engine).ensure_account(broker="fake", label="fake testnet")
    stored = LiveRepository(engine).list(account_id)
    assert stored[0].status == "submitted"
    result = service.reconcile(actor="admin@test")
    assert result["checked"] == 1
    assert result["updated"] == 1
    refreshed = LiveRepository(engine).list(account_id)
    assert refreshed[0].status == "filled"


def test_kill_switch_can_flatten_spot_balances(
    live_service: tuple[LiveTradingService, FakeBroker],
) -> None:
    service, broker = live_service
    broker.positions = [
        BrokerPosition(symbol="BTC", qty=0.1, avg_price=100.0, mark_price=100.0),
        BrokerPosition(symbol="USDT", qty=100.0, avg_price=1.0, mark_price=1.0),
    ]
    arm_and_enable(service)
    result = service.kill_switch(actor="admin@test", flatten=True)
    assert result["flattened"] == 1
    assert result["flatten_failed"] == []
    assert len(broker.orders) == 1
    assert broker.orders[0].symbol == "BTCUSDT"
    assert broker.orders[0].side == "sell"


def test_stream_starts_on_enable_and_updates_orders_and_fills(
    settings: Settings, engine: Engine
) -> None:
    from sqlalchemy import text as sql_text

    broker = FakeBroker()
    stream = FakeStream()
    settings.live_trading_enabled = True
    service = LiveTradingService(
        broker=broker,
        settings=settings,
        limits=PaperRepository(engine),
        orders=LiveRepository(engine),
        audit=AuditRepository(engine),
        stream=stream,
    )
    arm_and_enable(service)
    assert stream.started == 1
    order = service.place_order(
        LiveOrderRequest(symbol="BTCUSDT", side="buy", qty=1), actor="admin@test"
    )
    client_id = order["client_order_id"]
    assert stream.on_order is not None
    stream.on_order({"orderLinkId": client_id, "orderStatus": "Filled", "orderId": "oid-9"})
    record = LiveRepository(engine).get_by_client_id(client_id)
    assert record is not None
    assert record.status == "filled"

    assert stream.on_execution is not None
    execution = {
        "orderLinkId": client_id,
        "execId": "exec-1",
        "execQty": "1",
        "execPrice": "100",
        "execFee": "0.1",
        "symbol": "BTCUSDT",
    }
    stream.on_execution(execution)
    stream.on_execution(execution)  # duplicate execId must be ignored
    with engine.connect() as connection:
        count: int = connection.execute(
            sql_text("SELECT count(1) FROM fills WHERE exec_id = 'exec-1'")
        ).scalar_one()
    assert count == 1

    service.disable(actor="admin@test")
    assert stream.stopped == 1


def test_live_short_is_allowed_only_on_mt5(
    live_service: tuple[LiveTradingService, FakeBroker],
) -> None:
    service, broker = live_service
    broker.name = "mt5"
    service._settings.live_allow_shorts = True
    arm_and_enable(service)
    order = service.place_order(
        LiveOrderRequest(symbol="EURUSD", side="sell", qty=1),
        actor="admin@test",
    )
    assert order["status"] == "submitted"
    assert broker.orders[-1].side == "sell"


def test_live_short_is_rejected_on_spot_broker(
    live_service: tuple[LiveTradingService, FakeBroker],
) -> None:
    service, broker = live_service
    broker.name = "bybit"
    service._settings.live_allow_shorts = True
    arm_and_enable(service)
    with pytest.raises(LiveTradingError, match="shorting is not supported"):
        service.place_order(
            LiveOrderRequest(symbol="BTCUSDT", side="sell", qty=1),
            actor="admin@test",
        )
