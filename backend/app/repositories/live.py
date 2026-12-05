"""Live account and order persistence (SPEC FR-8, M6).

Live orders live in the same `orders` table as paper orders: one ledger, one
audit trail. `instrument_id` may be NULL for exchange symbols that are not in our
instrument registry yet; `symbol` is always filled.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.repositories.base import BaseRepository

_ORDER_COLUMNS = (
    "id, client_order_id, account_id, strategy_id, instrument_id, symbol, side, type, qty,"
    " price, stop, take, status, broker_order_id, created_at, updated_at, error"
)


@dataclass(frozen=True, slots=True)
class LiveOrderRecord:
    id: int
    client_order_id: str
    account_id: int | None
    instrument_id: int | None
    symbol: str | None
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


class LiveRepository(BaseRepository):
    def ensure_account(self, *, broker: str, label: str, currency: str = "USD") -> int:
        with self.engine.begin() as connection:
            row = connection.exec_driver_sql(
                "SELECT id FROM accounts WHERE mode = 'live' AND broker = ? ORDER BY id LIMIT 1",
                (broker,),
            ).one_or_none()
            if row is not None:
                return int(row[0])
            connection.exec_driver_sql(
                "INSERT INTO accounts (broker, label, mode, currency, is_enabled, created_at)"
                " VALUES (?, ?, 'live', ?, 1, ?)",
                (broker, label, currency, utc_now_iso()),
            )
            return int(connection.exec_driver_sql("SELECT last_insert_rowid()").scalar_one())

    def create_order(
        self,
        *,
        account_id: int,
        client_order_id: str,
        symbol: str,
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
                " (client_order_id, account_id, instrument_id, symbol, side, type, qty, price,"
                "  stop, take, status, created_at, updated_at, error)"
                " VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    client_order_id,
                    account_id,
                    symbol,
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
            return int(connection.exec_driver_sql("SELECT last_insert_rowid()").scalar_one())

    def update_order(
        self,
        order_id: int,
        *,
        status: str,
        broker_order_id: str | None = None,
        error: str | None = None,
    ) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE orders SET status = ?, broker_order_id = COALESCE(?, broker_order_id),"
                " error = ?, updated_at = ? WHERE id = ?",
                (status, broker_order_id, error, utc_now_iso(), order_id),
            )

    def add_fill(
        self,
        *,
        order_id: int,
        exec_id: str,
        qty: float,
        price: float,
        fee_minor: int,
        fee_ccy: str,
    ) -> bool:
        with self.engine.begin() as connection:
            cursor = connection.exec_driver_sql(
                "INSERT OR IGNORE INTO fills"
                " (order_id, ts, qty, price, fee_minor, fee_ccy, exec_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (order_id, utc_now_iso(), qty, price, fee_minor, fee_ccy, exec_id),
            )
        return cursor.rowcount == 1

    def update_by_client_id(
        self,
        client_order_id: str,
        *,
        status: str,
        broker_order_id: str | None = None,
    ) -> bool:
        with self.engine.begin() as connection:
            cursor = connection.exec_driver_sql(
                "UPDATE orders SET status = ?, broker_order_id = COALESCE(?, broker_order_id),"
                " updated_at = ? WHERE client_order_id = ?",
                (status, broker_order_id, utc_now_iso(), client_order_id),
            )
        return cursor.rowcount > 0

    def get_by_client_id(self, client_order_id: str) -> LiveOrderRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    f"SELECT {_ORDER_COLUMNS} FROM orders WHERE client_order_id = ?",
                    (client_order_id,),
                )
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def list_open(self, account_id: int) -> list[LiveOrderRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    f"SELECT {_ORDER_COLUMNS} FROM orders WHERE account_id = ?"
                    " AND status IN ('NEW', 'VALIDATED', 'SUBMITTED', 'PARTIALLY_FILLED',"
                    " 'new', 'validated', 'submitted', 'partially_filled') ORDER BY id",
                    (account_id,),
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]

    def list(self, account_id: int, limit: int = 100) -> list[LiveOrderRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    f"SELECT {_ORDER_COLUMNS} FROM orders WHERE account_id = ?"
                    " ORDER BY id DESC LIMIT ?",
                    (account_id, max(1, min(limit, 500))),
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]


def _to_record(row: RowMapping) -> LiveOrderRecord:
    return LiveOrderRecord(
        id=int(row["id"]),
        client_order_id=str(row["client_order_id"]),
        account_id=None if row["account_id"] is None else int(row["account_id"]),
        instrument_id=None if row["instrument_id"] is None else int(row["instrument_id"]),
        symbol=None if row["symbol"] is None else str(row["symbol"]),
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
