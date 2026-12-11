"""Live trading gate (SPEC FR-7/FR-8, ADR-010/011).

Three independent locks protect real money:

1. `QUANTDESK_LIVE_TRADING_ENABLED=true` — master switch, default false;
2. preflight — credentials present, broker reachable, account funded;
3. arm token + explicit confirmation phrase — issued for a short TTL and valid
   only in this process (an API restart disarms live trading).

After that every order still passes `RiskEngine.evaluate` before the broker call.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from app.core.config import Settings
from app.repositories.audit import AuditRepository
from app.repositories.live import LiveRepository
from app.repositories.paper import PaperRepository
from engine.execution import (
    BrokerBalance,
    BrokerError,
    BrokerOrder,
    BrokerPosition,
    ExecutionBroker,
    OrderIntent,
    OrderType,
)
from engine.orders import state_from_broker_status
from engine.risk import RiskEngine, RiskLimits, RiskState

CONFIRM_PHRASE = "ENABLE LIVE"


class LiveTradingError(ValueError):
    """Live request cannot be executed."""


class LiveTradingDisabledError(LiveTradingError):
    """Master switch off or live mode not armed/enabled."""


class LiveArmError(LiveTradingError):
    """Preflight/arm token invalid or expired."""


class LiveRiskBlockedError(LiveTradingError):
    def __init__(self, reasons: tuple[str, ...]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True, slots=True)
class LiveOrderRequest:
    symbol: str
    side: str
    qty: float
    order_type: OrderType = OrderType.MARKET
    price: float | None = None
    stop: float | None = None
    take: float | None = None


class OrderStream(Protocol):
    def start(self, on_order: Any, on_execution: Any) -> None: ...

    def stop(self) -> None: ...


class LiveTradingService:
    def __init__(
        self,
        *,
        broker: ExecutionBroker | None,
        settings: Settings,
        limits: PaperRepository,
        orders: LiveRepository,
        audit: AuditRepository,
        stream: OrderStream | None = None,
        risk_engine: RiskEngine | None = None,
        backup_dir: Path | None = None,
    ) -> None:
        self._broker = broker
        self._settings = settings
        self._limits = limits
        self._orders = orders
        self._audit = audit
        self._stream = stream
        self._risk = risk_engine or RiskEngine()
        self._backup_dir = backup_dir or Path("backups")
        self._nonce: str | None = None
        self._nonce_expires = 0.0
        self._token: str | None = None
        self._token_expires = 0.0
        self._enabled = False

    # -- state --------------------------------------------------------------

    @property
    def broker(self) -> ExecutionBroker:
        if self._broker is None:
            raise LiveTradingDisabledError("Bybit credentials are not configured")
        return self._broker

    def _master(self) -> bool:
        return bool(self._settings.live_trading_enabled)

    def status(self) -> dict[str, Any]:
        broker_ok = False
        balance: BrokerBalance | None = None
        if self._broker is not None:
            broker_ok = self._broker.health()
            if broker_ok:
                try:
                    balance = self._broker.get_balance()
                except BrokerError:
                    balance = None
        return {
            "master_enabled": self._master(),
            "enabled": self._enabled and self._master(),
            "armed": self._token is not None and self._token_expires > time.monotonic(),
            "broker_configured": self._broker is not None,
            "broker": None if self._broker is None else self._broker.name,
            "broker_healthy": broker_ok,
            "environment": self._environment(),
            "balance": None if balance is None else _balance_dict(balance),
            "confirm_phrase": CONFIRM_PHRASE,
            "stream_configured": self._stream is not None,
            "stream_running": bool(getattr(self._stream, "running", False)),
            "arm_ttl_seconds": self._settings.live_arm_ttl_seconds,
            "allow_shorts": bool(self._settings.live_allow_shorts),
        }

    def readiness(self) -> dict[str, Any]:
        """Read-only pre-live checklist. Never places or cancels orders."""
        checks: list[dict[str, Any]] = []

        def add(check_id: str, ok: bool, severity: str, detail: str) -> None:
            checks.append({"id": check_id, "ok": ok, "severity": severity, "detail": detail})

        master = self._master()
        add("master_switch", master, "blocker", "QUANTDESK_LIVE_TRADING_ENABLED")
        configured = self._broker is not None
        add("broker_configured", configured, "blocker", "broker adapter is configured")
        healthy = False
        balance: BrokerBalance | None = None
        if configured and self._broker is not None:
            try:
                healthy = self._broker.health()
                if healthy:
                    balance = self._broker.get_balance()
            except BrokerError as exc:
                add("broker_error", False, "blocker", str(exc))
        add("broker_healthy", healthy, "blocker", "broker responds to health check")
        funded = balance is not None and balance.equity > 0
        add(
            "account_funded",
            funded,
            "blocker",
            "—" if balance is None else f"equity {balance.equity:.2f} {balance.currency}",
        )

        limits = self._risk_limits()
        limits_ok = (
            limits.max_order_notional > 0
            and limits.max_position_notional > 0
            and limits.max_open_positions > 0
            and limits.max_daily_loss > 0
            and limits.max_gross_exposure > 0
            and limits.max_leverage > 0
            and limits.max_risk_per_trade_pct > 0
        )
        add("risk_limits", limits_ok, "blocker", "positive hard limits are configured")

        backup_ok, backup_detail = self._backup_status()
        add("backup_recent", backup_ok, "blocker", backup_detail)

        environment = self._environment()
        demo_like = environment in {"testnet", "sandbox", "demo"}
        add(
            "demo_environment",
            demo_like,
            "warning",
            f"environment={environment}; confirm this is a demo/testnet account",
        )
        if self._broker is not None and self._broker.name == "tbank":
            sandbox = bool(self._settings.tbank_sandbox)
            add(
                "tbank_sandbox",
                sandbox,
                "warning",
                "T-Bank sandbox endpoint is configured"
                if sandbox
                else "QUANTDESK_TBANK_SANDBOX=false: production Invest API; "
                "use the sandbox account for demo soak",
            )
        add(
            "reconciliation",
            False,
            "warning",
            "run POST /live/preflight to reconcile orders before enabling",
        )
        add(
            "notification_channel",
            True,
            "warning",
            "orders are not blocked by notifications; configure Telegram for alerts",
        )

        ready = all(item["ok"] for item in checks if item["severity"] == "blocker")
        return {
            "ready": ready,
            "environment": environment,
            "checks": checks,
            "blockers": [
                item["id"] for item in checks if item["severity"] == "blocker" and not item["ok"]
            ],
            "warnings": [
                item["id"] for item in checks if item["severity"] == "warning" and not item["ok"]
            ],
        }

    def _backup_status(self) -> tuple[bool, str]:
        root = self._backup_dir
        if not root.exists():
            return False, f"no backups directory at {root}"
        candidates = [path for path in root.iterdir() if path.is_dir()]
        if not candidates:
            return False, f"no backups in {root}"
        latest = max(candidates, key=lambda path: path.stat().st_mtime)
        age = datetime.now(UTC) - datetime.fromtimestamp(latest.stat().st_mtime, tz=UTC)
        age_hours = age.total_seconds() / 3600.0
        if age_hours > 48.0:
            return False, f"latest backup is {age_hours:.1f}h old (max 48h)"
        return True, f"latest backup {latest.name} ({age_hours:.1f}h old)"

    def preflight(self, actor: str) -> dict[str, Any]:
        if not self._master():
            raise LiveTradingDisabledError(
                "live trading master switch is off (QUANTDESK_LIVE_TRADING_ENABLED)"
            )
        broker = self.broker
        checks: list[dict[str, Any]] = []
        healthy = broker.health()
        checks.append({"name": "broker_reachable", "ok": healthy})
        if not healthy:
            raise LiveTradingDisabledError("Bybit is not reachable")
        balance = broker.get_balance()
        checks.append({"name": "account_funded", "ok": balance.equity > 0})
        if balance.equity <= 0:
            raise LiveTradingDisabledError("account equity is zero")
        checks.append({"name": "credentials", "ok": True})
        reconciled = self.reconcile(actor=actor)
        nonce = secrets.token_urlsafe(16)
        self._nonce = nonce
        self._nonce_expires = time.monotonic() + self._settings.live_arm_ttl_seconds
        self._audit.record(
            actor=actor,
            action="live.preflight",
            entity="live",
            payload={"checks": checks, "equity": balance.equity},
        )
        return {
            "ok": True,
            "nonce": nonce,
            "checks": checks,
            "balance": _balance_dict(balance),
            "reconciliation": reconciled,
        }

    def arm(self, *, nonce: str, actor: str) -> dict[str, Any]:
        if not self._master():
            raise LiveTradingDisabledError("live trading master switch is off")
        if self._nonce is None or self._nonce_expires < time.monotonic():
            raise LiveArmError("preflight expired; run preflight again")
        if not secrets.compare_digest(nonce, self._nonce):
            raise LiveArmError("invalid preflight nonce")
        token = secrets.token_urlsafe(24)
        self._token = token
        self._token_expires = time.monotonic() + self._settings.live_arm_ttl_seconds
        self._nonce = None
        self._audit.record(actor=actor, action="live.armed", entity="live")
        return {"token": token, "expires_in": self._settings.live_arm_ttl_seconds}

    def enable(self, *, token: str, confirm: str, actor: str) -> dict[str, Any]:
        if not self._master():
            raise LiveTradingDisabledError("live trading master switch is off")
        if self._token is None or self._token_expires < time.monotonic():
            raise LiveArmError("arm token expired; run preflight and arm again")
        if not secrets.compare_digest(token, self._token):
            raise LiveArmError("invalid arm token")
        if confirm != CONFIRM_PHRASE:
            raise LiveArmError(f'confirmation phrase must be exactly "{CONFIRM_PHRASE}"')
        self.reconcile(actor=actor)
        if self._stream is not None:
            self._stream.start(self._on_order, self._on_execution)
        self._enabled = True
        self._token = None
        self._audit.record(actor=actor, action="live.enabled", entity="live")
        return self.status()

    def disable(self, *, actor: str) -> dict[str, Any]:
        if self._stream is not None:
            self._stream.stop()
        self._enabled = False
        self._token = None
        self._nonce = None
        self._audit.record(actor=actor, action="live.disabled", entity="live")
        return self.status()

    def _environment(self) -> str:
        if self._broker is not None and self._broker.name == "tbank":
            return "sandbox" if self._settings.tbank_sandbox else "production"
        if self._broker is not None and self._broker.name == "mt5":
            return "bridge"
        return "testnet" if self._settings.bybit_testnet else "mainnet"

    # -- broker reads -------------------------------------------------------

    def balance(self) -> dict[str, Any]:
        return _balance_dict(self.broker.get_balance())

    def positions(self) -> list[dict[str, Any]]:
        return [_position_dict(position) for position in self.broker.get_positions()]

    def open_orders(self) -> list[dict[str, Any]]:
        return [_order_dict(order) for order in self.broker.get_open_orders()]

    # -- writes -------------------------------------------------------------

    def place_order(self, request: LiveOrderRequest, *, actor: str) -> dict[str, Any]:
        if not self._enabled or not self._master():
            raise LiveTradingDisabledError("live trading is not enabled")
        if request.side not in {"buy", "sell"}:
            raise LiveTradingError(f"unsupported side {request.side!r}")
        if request.qty <= 0:
            raise LiveTradingError("qty must be positive")
        broker = self.broker
        balance = broker.get_balance()
        positions = broker.get_positions()
        gross = sum(abs(position.qty * position.mark_price) for position in positions)
        position = next(
            (item for item in positions if item.symbol.upper() == request.symbol.upper()), None
        )
        signed_qty = 0.0
        if position is not None:
            signed_qty = position.qty if position.side == "buy" else -position.qty
        allow_shorts = bool(self._settings.live_allow_shorts)
        if (
            request.side == "sell"
            and allow_shorts
            and broker.name != "mt5"
            and request.qty > max(signed_qty, 0.0) + 1e-9
        ):
            raise LiveTradingError(
                f"shorting is not supported by {broker.name}; only MT5 can open shorts"
            )
        price = request.price or broker.get_price(request.symbol)
        decision = self._risk.evaluate(
            side=request.side,
            qty=request.qty,
            price=price,
            stop=request.stop,
            limits=self._risk_limits(),
            allow_shorts=allow_shorts,
            state=RiskState(
                equity=balance.equity,
                cash=balance.available,
                daily_pnl=0.0,
                open_positions=len(positions),
                gross_exposure=gross,
                position_qty=signed_qty,
                position_avg_price=0.0 if position is None else position.avg_price,
            ),
        )
        account_id = self._orders.ensure_account(
            broker=broker.name,
            label=f"{broker.name} testnet" if self._settings.bybit_testnet else broker.name,
        )
        if not decision.approved:
            self._orders.create_order(
                account_id=account_id,
                client_order_id=f"qd-{uuid4().hex[:24]}",
                symbol=request.symbol,
                side=request.side,
                order_type=request.order_type.value,
                qty=request.qty,
                price=request.price,
                stop=request.stop,
                take=request.take,
                status="rejected",
                error="; ".join(decision.reasons),
            )
            self._audit.record(
                actor=actor,
                action="live.order_rejected",
                entity="live",
                payload={"symbol": request.symbol, "reasons": list(decision.reasons)},
            )
            raise LiveRiskBlockedError(decision.reasons)
        client_order_id = f"qd-{uuid4().hex[:24]}"
        local_order_id = self._orders.create_order(
            account_id=account_id,
            client_order_id=client_order_id,
            symbol=request.symbol,
            side=request.side,
            order_type=request.order_type.value,
            qty=decision.qty,
            price=request.price,
            stop=request.stop,
            take=request.take,
            status="validated",
        )
        intent = OrderIntent(
            client_order_id=client_order_id,
            symbol=request.symbol,
            side=request.side,
            qty=decision.qty,
            order_type=request.order_type,
            price=request.price,
            stop=request.stop,
            take=request.take,
            category=self._settings.bybit_category,
        )
        try:
            order = broker.place_order(intent)
        except BrokerError as exc:
            self._orders.update_order(local_order_id, status="rejected", error=str(exc))
            self._audit.record(
                actor=actor,
                action="live.order_failed",
                entity="live",
                entity_id=str(local_order_id),
                payload={"symbol": request.symbol, "error": str(exc)},
            )
            raise
        self._orders.update_order(
            local_order_id, status="submitted", broker_order_id=order.order_id
        )
        self._audit.record(
            actor=actor,
            action="live.order_submitted",
            entity="live",
            entity_id=order.order_id,
            payload={
                "symbol": order.symbol,
                "side": order.side,
                "qty": order.qty,
                "reduced": abs(decision.qty - request.qty) > 1e-9,
                "reasons": list(decision.reasons),
            },
        )
        return _order_dict(order)

    def reconcile(self, *, actor: str) -> dict[str, Any]:
        broker = self.broker
        account_id = self._orders.ensure_account(
            broker=broker.name,
            label=f"{broker.name} testnet" if self._settings.bybit_testnet else broker.name,
        )
        checked = 0
        updated = 0
        missing: list[str] = []
        for record in self._orders.list_open(account_id):
            checked += 1
            order = None
            if record.broker_order_id:
                order = broker.get_order(
                    symbol=record.symbol or "", order_id=record.broker_order_id
                )
            if order is None:
                order = broker.get_order(
                    symbol=record.symbol or "", client_order_id=record.client_order_id
                )
            if order is None:
                missing.append(record.client_order_id)
                continue
            new_status = state_from_broker_status(order.status).value
            if new_status != record.status:
                self._orders.update_order(
                    record.id,
                    status=new_status,
                    broker_order_id=order.order_id or record.broker_order_id,
                )
                updated += 1
        self._audit.record(
            actor=actor,
            action="live.reconciled",
            entity="live",
            payload={"checked": checked, "updated": updated, "missing": missing},
        )
        return {"checked": checked, "updated": updated, "missing": missing}

    def kill_switch(self, *, actor: str, flatten: bool = False) -> dict[str, Any]:
        broker = self.broker
        cancelled = 0
        failed: list[str] = []
        flattened = 0
        flatten_failed: list[str] = []
        for order in broker.get_open_orders():
            try:
                broker.cancel_order(
                    symbol=order.symbol,
                    order_id=order.order_id or None,
                    client_order_id=order.client_order_id or None,
                )
                cancelled += 1
            except BrokerError as exc:
                failed.append(f"{order.order_id}: {exc}")
        if flatten:
            skip = {"USDT", "USDC", "USD"}
            for position in broker.get_positions():
                if position.qty <= 0 or position.symbol.upper() in skip:
                    continue
                pair = (
                    position.symbol
                    if position.symbol.upper().endswith("USDT")
                    else f"{position.symbol.upper()}USDT"
                )
                try:
                    close_position = getattr(broker, "close_position", None)
                    if callable(close_position):
                        close_position(position)
                    else:
                        broker.place_order(
                            OrderIntent(
                                client_order_id=f"qd-flat-{uuid4().hex[:20]}",
                                symbol=pair,
                                side="sell",
                                qty=abs(position.qty),
                                order_type=OrderType.MARKET,
                                category=self._settings.bybit_category,
                                reduce_only=True,
                            )
                        )
                    flattened += 1
                except BrokerError as exc:
                    flatten_failed.append(f"{pair}: {exc}")
        if self._stream is not None:
            self._stream.stop()
        self._enabled = False
        self._token = None
        self._audit.record(
            actor=actor,
            action="live.kill_switch",
            entity="live",
            payload={
                "cancelled": cancelled,
                "failed": failed,
                "flattened": flattened,
                "flatten_failed": flatten_failed,
            },
        )
        return {
            "cancelled": cancelled,
            "failed": failed,
            "flattened": flattened,
            "flatten_failed": flatten_failed,
            "enabled": False,
        }

    def _on_order(self, item: dict[str, Any]) -> None:
        client_id = str(item.get("orderLinkId") or "")
        if not client_id:
            return
        status = state_from_broker_status(str(item.get("orderStatus") or "")).value
        self._orders.update_by_client_id(
            client_id, status=status, broker_order_id=item.get("orderId")
        )

    def _on_execution(self, item: dict[str, Any]) -> None:
        client_id = str(item.get("orderLinkId") or "")
        exec_id = str(item.get("execId") or "")
        if not client_id or not exec_id:
            return
        record = self._orders.get_by_client_id(client_id)
        if record is None:
            return
        symbol = str(item.get("symbol") or "")
        self._orders.add_fill(
            order_id=record.id,
            exec_id=exec_id,
            qty=float(item.get("execQty") or 0),
            price=float(item.get("execPrice") or 0),
            fee_minor=round(float(item.get("execFee") or 0) * 100),
            fee_ccy="USDT" if symbol.endswith("USDT") else "USD",
        )

    # -- helpers ------------------------------------------------------------

    def _risk_limits(self) -> RiskLimits:
        defaults = RiskLimits()
        values = {
            "max_order_notional": defaults.max_order_notional,
            "max_position_notional": defaults.max_position_notional,
            "max_open_positions": float(defaults.max_open_positions),
            "max_daily_loss": defaults.max_daily_loss,
            "max_gross_exposure": defaults.max_gross_exposure,
            "max_leverage": defaults.max_leverage,
            "max_risk_per_trade_pct": defaults.max_risk_per_trade_pct,
        }
        actions = dict(defaults.actions)
        for record in self._limits.list_limits():
            if record.scope != "global" or not record.is_enabled:
                continue
            if record.name in values:
                values[record.name] = record.value
            actions[record.name] = record.action
        return RiskLimits(
            max_order_notional=values["max_order_notional"],
            max_position_notional=values["max_position_notional"],
            max_open_positions=int(values["max_open_positions"]),
            max_daily_loss=values["max_daily_loss"],
            max_gross_exposure=values["max_gross_exposure"],
            max_leverage=values["max_leverage"],
            max_risk_per_trade_pct=values["max_risk_per_trade_pct"],
            actions=actions,
        )


def _balance_dict(balance: BrokerBalance) -> dict[str, Any]:
    return {
        "currency": balance.currency,
        "cash": balance.cash,
        "equity": balance.equity,
        "available": balance.available,
    }


def _position_dict(position: BrokerPosition) -> dict[str, Any]:
    return {
        "symbol": position.symbol,
        "qty": position.qty,
        "avg_price": position.avg_price,
        "mark_price": position.mark_price,
        "unrealized_pnl": position.unrealized_pnl,
        "side": position.side,
    }


def _order_dict(order: BrokerOrder) -> dict[str, Any]:
    return {
        "order_id": order.order_id,
        "client_order_id": order.client_order_id,
        "symbol": order.symbol,
        "side": order.side,
        "qty": order.qty,
        "filled_qty": order.filled_qty,
        "avg_price": order.avg_price,
        "status": order.status,
    }
