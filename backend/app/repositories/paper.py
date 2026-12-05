"""Paper account persistence: accounts, orders, fills, positions, risk limits (FR-7/FR-9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.repositories.base import BaseRepository

_ACCOUNT_COLUMNS = (
    "id, broker, label, mode, currency, is_enabled, initial_balance_minor, cash_minor,"
    " day_start_equity_minor, day_start_date, created_at"
)


@dataclass(frozen=True, slots=True)
class PaperAccount:
    id: int
    broker: str
    label: str
    mode: str
    currency: str
    is_enabled: bool
    initial_balance_minor: int
    cash_minor: int
    day_start_equity_minor: int | None
    day_start_date: str | None
    created_at: str | None


@dataclass(frozen=True, slots=True)
class PaperPosition:
    instrument_id: int
    symbol: str
    asset_class: str
    qty: float
    avg_price: float
    realized_pnl_minor: int


@dataclass(frozen=True, slots=True)
class PaperOrder:
    id: int
    client_order_id: str
    account_id: int
    strategy_id: int | None
    instrument_id: int
    symbol: str
    side: str
    type: str
    qty: float
    price: float | None
    stop: float | None
    take: float | None
    status: str
    broker_order_id: str | None
    created_at: str
    updated_at: str | None
    error: str | None


@dataclass(frozen=True, slots=True)
class PaperFill:
    id: int
    order_id: int
    ts: str
    qty: float
    price: float
    fee_minor: int
    fee_ccy: str


@dataclass(frozen=True, slots=True)
class RiskLimitRecord:
    id: int
    scope: str
    ref_id: int | None
    name: str
    value: float
    action: str
    is_enabled: bool


class PaperRepository(BaseRepository):
    # -- accounts -----------------------------------------------------------

    def get_paper_account(self) -> PaperAccount | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    f"SELECT {_ACCOUNT_COLUMNS} FROM accounts WHERE mode = 'paper'"
                    " ORDER BY id LIMIT 1"
                )
                .mappings()
                .one_or_none()
            )
        return _to_account(row) if row is not None else None

    def get_account(self, account_id: int) -> PaperAccount | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    f"SELECT {_ACCOUNT_COLUMNS} FROM accounts WHERE id = ?", (account_id,)
                )
                .mappings()
                .one_or_none()
            )
        return _to_account(row) if row is not None else None

    def update_account(
        self,
        account_id: int,
        *,
        cash_minor: int | None = None,
        day_start_equity_minor: int | None = None,
        day_start_date: str | None = None,
    ) -> None:
        fields: list[str] = []
        parameters: list[object] = []
        if cash_minor is not None:
            fields.append("cash_minor = ?")
            parameters.append(cash_minor)
        if day_start_equity_minor is not None:
            fields.append("day_start_equity_minor = ?")
            parameters.append(day_start_equity_minor)
        if day_start_date is not None:
            fields.append("day_start_date = ?")
            parameters.append(day_start_date)
        if not fields:
            return
        parameters.append(account_id)
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                f"UPDATE accounts SET {', '.join(fields)} WHERE id = ?", tuple(parameters)
            )

    # -- positions ----------------------------------------------------------

    def list_positions(self, account_id: int) -> list[PaperPosition]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    "SELECT p.instrument_id, i.symbol, i.asset_class, p.qty, p.avg_price,"
                    " p.realized_pnl_minor FROM positions p"
                    " JOIN instruments i ON i.id = p.instrument_id"
                    " WHERE p.account_id = ? AND p.qty != 0 ORDER BY i.symbol",
                    (account_id,),
                )
                .mappings()
                .all()
            )
        return [
            PaperPosition(
                instrument_id=int(row["instrument_id"]),
                symbol=str(row["symbol"]),
                asset_class=str(row["asset_class"]),
                qty=float(row["qty"]),
                avg_price=float(row["avg_price"]),
                realized_pnl_minor=int(row["realized_pnl_minor"]),
            )
            for row in rows
        ]

    def get_position(self, account_id: int, instrument_id: int) -> PaperPosition | None:
        positions = [
            position
            for position in self.list_positions(account_id)
            if position.instrument_id == instrument_id
        ]
        return positions[0] if positions else None

    def upsert_position(
        self,
        account_id: int,
        instrument_id: int,
        *,
        qty: float,
        avg_price: float,
        realized_pnl_minor: int,
    ) -> None:
        with self.engine.begin() as connection:
            existing = connection.exec_driver_sql(
                "SELECT id FROM positions WHERE account_id = ? AND instrument_id = ?",
                (account_id, instrument_id),
            ).one_or_none()
            if existing is None:
                connection.exec_driver_sql(
                    "INSERT INTO positions"
                    " (account_id, instrument_id, qty, avg_price, realized_pnl_minor, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (account_id, instrument_id, qty, avg_price, realized_pnl_minor, utc_now_iso()),
                )
            else:
                connection.exec_driver_sql(
                    "UPDATE positions SET qty = ?, avg_price = ?, realized_pnl_minor = ?,"
                    " updated_at = ? WHERE account_id = ? AND instrument_id = ?",
                    (
                        qty,
                        avg_price,
                        realized_pnl_minor,
                        utc_now_iso(),
                        account_id,
                        instrument_id,
                    ),
                )

    # -- orders and fills ---------------------------------------------------

    def create_order(
        self,
        *,
        client_order_id: str,
        account_id: int,
        strategy_id: int | None,
        instrument_id: int,
        side: str,
        order_type: str,
        qty: float,
        price: float | None,
        stop: float | None,
        take: float | None,
        status: str,
        error: str | None = None,
    ) -> int:
        now = utc_now_iso()
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO orders"
                " (client_order_id, account_id, strategy_id, instrument_id, side, type, qty,"
                "  price, stop, take, status, created_at, updated_at, error)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    client_order_id,
                    account_id,
                    strategy_id,
                    instrument_id,
                    side,
                    order_type,
                    qty,
                    price,
                    stop,
                    take,
                    status,
                    now,
                    now,
                    error,
                ),
            )
            order_id = int(connection.exec_driver_sql("SELECT last_insert_rowid()").scalar_one())
        return order_id

    def update_order(
        self,
        order_id: int,
        *,
        status: str,
        price: float | None = None,
        error: str | None = None,
    ) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE orders SET status = ?, price = COALESCE(?, price), error = ?,"
                " updated_at = ? WHERE id = ?",
                (status, price, error, utc_now_iso(), order_id),
            )

    def add_fill(
        self,
        *,
        order_id: int,
        qty: float,
        price: float,
        fee_minor: int,
        fee_ccy: str,
    ) -> int:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO fills (order_id, ts, qty, price, fee_minor, fee_ccy)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (order_id, utc_now_iso(), qty, price, fee_minor, fee_ccy),
            )
            fill_id = int(connection.exec_driver_sql("SELECT last_insert_rowid()").scalar_one())
        return fill_id

    def get_order(self, order_id: int) -> PaperOrder | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(_ORDER_SELECT + " WHERE o.id = ?", (order_id,))
                .mappings()
                .one_or_none()
            )
        return _to_order(row) if row is not None else None

    def list_orders_by_status(
        self, account_id: int, status: str, limit: int = 100
    ) -> list[PaperOrder]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    _ORDER_SELECT
                    + " WHERE o.account_id = ? AND o.status = ? ORDER BY o.id LIMIT ?",
                    (account_id, status, max(1, min(limit, 500))),
                )
                .mappings()
                .all()
            )
        return [_to_order(row) for row in rows]

    def list_orders(self, account_id: int, limit: int = 100) -> list[PaperOrder]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    _ORDER_SELECT + " WHERE o.account_id = ? ORDER BY o.id DESC LIMIT ?",
                    (account_id, max(1, min(limit, 500))),
                )
                .mappings()
                .all()
            )
        return [_to_order(row) for row in rows]

    # -- risk limits --------------------------------------------------------

    def list_limits(self) -> list[RiskLimitRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    "SELECT id, scope, ref_id, name, value, action, is_enabled"
                    " FROM risk_limits ORDER BY scope, name"
                )
                .mappings()
                .all()
            )
        return [_to_limit(row) for row in rows]

    def update_limit(
        self,
        name: str,
        *,
        value: float,
        action: str,
        scope: str = "global",
        ref_id: int | None = None,
    ) -> RiskLimitRecord | None:
        with self.engine.begin() as connection:
            row = (
                connection.exec_driver_sql(
                    "SELECT id, scope, ref_id, name, value, action, is_enabled"
                    " FROM risk_limits WHERE scope = ? AND name = ? AND ref_id IS ?",
                    (scope, name, ref_id),
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                if scope == "global":
                    return None
                connection.exec_driver_sql(
                    "INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)"
                    " VALUES (?, ?, ?, ?, ?, 1)",
                    (scope, ref_id, name, value, action),
                )
            else:
                connection.exec_driver_sql(
                    "UPDATE risk_limits SET value = ?, action = ? WHERE id = ?",
                    (value, action, row["id"]),
                )
            row = (
                connection.exec_driver_sql(
                    "SELECT id, scope, ref_id, name, value, action, is_enabled"
                    " FROM risk_limits WHERE scope = ? AND name = ? AND ref_id IS ?",
                    (scope, name, ref_id),
                )
                .mappings()
                .one_or_none()
            )
        return _to_limit(row) if row is not None else None


_ORDER_SELECT = (
    "SELECT o.id, o.client_order_id, o.account_id, o.strategy_id, o.instrument_id,"
    " i.symbol, o.side, o.type, o.qty, o.price, o.stop, o.take, o.status,"
    " o.broker_order_id, o.created_at, o.updated_at, o.error"
    " FROM orders o JOIN instruments i ON i.id = o.instrument_id"
)


def _to_account(row: RowMapping) -> PaperAccount:
    return PaperAccount(
        id=int(row["id"]),
        broker=str(row["broker"]),
        label=str(row["label"]),
        mode=str(row["mode"]),
        currency=str(row["currency"]),
        is_enabled=bool(row["is_enabled"]),
        initial_balance_minor=int(row["initial_balance_minor"]),
        cash_minor=int(row["cash_minor"]),
        day_start_equity_minor=None
        if row["day_start_equity_minor"] is None
        else int(row["day_start_equity_minor"]),
        day_start_date=None if row["day_start_date"] is None else str(row["day_start_date"]),
        created_at=None if row["created_at"] is None else str(row["created_at"]),
    )


def _to_order(row: RowMapping) -> PaperOrder:
    return PaperOrder(
        id=int(row["id"]),
        client_order_id=str(row["client_order_id"]),
        account_id=int(row["account_id"]),
        strategy_id=None if row["strategy_id"] is None else int(row["strategy_id"]),
        instrument_id=int(row["instrument_id"]),
        symbol=str(row["symbol"]),
        side=str(row["side"]),
        type=str(row["type"]),
        qty=float(row["qty"]),
        price=None if row["price"] is None else float(row["price"]),
        stop=None if row["stop"] is None else float(row["stop"]),
        take=None if row["take"] is None else float(row["take"]),
        status=str(row["status"]),
        broker_order_id=None if row["broker_order_id"] is None else str(row["broker_order_id"]),
        created_at=str(row["created_at"]),
        updated_at=None if row["updated_at"] is None else str(row["updated_at"]),
        error=None if row["error"] is None else str(row["error"]),
    )


def _to_limit(row: RowMapping) -> RiskLimitRecord:
    return RiskLimitRecord(
        id=int(row["id"]),
        scope=str(row["scope"]),
        ref_id=None if row["ref_id"] is None else int(row["ref_id"]),
        name=str(row["name"]),
        value=float(row["value"]),
        action=str(row["action"]),
        is_enabled=bool(row["is_enabled"]),
    )


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


__all__ = [
    "PaperAccount",
    "PaperFill",
    "PaperOrder",
    "PaperPosition",
    "PaperRepository",
    "RiskLimitRecord",
    "_today",
    "cast",
]
