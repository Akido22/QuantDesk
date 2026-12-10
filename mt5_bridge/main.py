"""`mt5_bridge` — isolated MetaTrader 5 process (SPEC §8, §19.9).

Why a separate process: the `MetaTrader5` package is not thread-safe, can block
the interpreter, and requires a logged-in Windows terminal. The main `app` never
imports it; it talks HTTP to this bridge on `127.0.0.1:6600`.

The bridge holds no trading state — only the terminal connection and a small
cache of symbol metadata (mt5_bridge/AGENTS.md).
"""

from __future__ import annotations

import importlib.util
import logging
from datetime import UTC, datetime
from typing import Any, Literal, cast

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.models.market import Timeframe

logger = logging.getLogger(__name__)

BRIDGE_PORT = 6600

#: MetaTrader5 timeframe constants, resolved lazily so the module imports on
#: machines without the terminal.
_TIMEFRAME_ATTRS: dict[Timeframe, str] = {
    Timeframe.M1: "TIMEFRAME_M1",
    Timeframe.M5: "TIMEFRAME_M5",
    Timeframe.M15: "TIMEFRAME_M15",
    Timeframe.M30: "TIMEFRAME_M30",
    Timeframe.H1: "TIMEFRAME_H1",
    Timeframe.H4: "TIMEFRAME_H4",
    Timeframe.D1: "TIMEFRAME_D1",
}


class OrderBody(BaseModel):
    symbol: str = Field(min_length=1)
    side: Literal["buy", "sell"]
    volume: float = Field(gt=0)
    order_type: Literal["market", "limit"] = "limit"
    price: float | None = None
    client_order_id: str = ""
    deviation: int = 20


class CloseBody(BaseModel):
    ticket: int = Field(gt=0)


class TerminalUnavailableError(RuntimeError):
    pass


def _load_mt5() -> Any:
    """Import MetaTrader5 inside this process only."""
    if importlib.util.find_spec("MetaTrader5") is None:
        raise TerminalUnavailableError("MetaTrader5 package is not installed in this environment")
    module: Any = importlib.import_module("MetaTrader5")
    if not module.initialize():
        raise TerminalUnavailableError(
            f"terminal is not running or not logged in: {module.last_error()}"
        )
    return module


def _terminal_status() -> tuple[bool, str]:
    try:
        _load_mt5()
    except TerminalUnavailableError as exc:
        return False, str(exc)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return True, "terminal is available"


def create_bridge_app() -> FastAPI:
    app = FastAPI(
        title="QuantDesk mt5_bridge",
        version="0.3.5",
        description="Isolated MetaTrader 5 bridge. The main app never imports MetaTrader5.",
        docs_url="/docs",
    )

    @app.get("/healthz")
    def healthz() -> dict[str, object]:
        available, detail = _terminal_status()
        return {
            "service": "mt5_bridge",
            "terminal_available": available,
            "detail": detail,
        }

    @app.get("/bars")
    def bars(
        symbol: str = Query(min_length=1),
        timeframe: Timeframe = Query(default=Timeframe.H1),
        start: datetime = Query(...),
        end: datetime = Query(...),
    ) -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})

        attribute = _TIMEFRAME_ATTRS.get(timeframe)
        if attribute is None:
            return JSONResponse(
                status_code=400,
                content={"detail": f"{timeframe.value} is not an MT5 timeframe"},
            )
        constant = cast(int, getattr(module, attribute))
        rates = module.copy_rates_range(
            symbol, constant, start.astimezone(UTC), end.astimezone(UTC)
        )
        if rates is None:
            return JSONResponse(
                status_code=503,
                content={"detail": f"copy_rates_range failed: {module.last_error()}"},
            )
        payload = [
            {
                "ts": datetime.fromtimestamp(int(item["time"]), tz=UTC).isoformat(),
                "open": float(item["open"]),
                "high": float(item["high"]),
                "low": float(item["low"]),
                "close": float(item["close"]),
                "volume": float(item["tick_volume"]),
                "is_closed": True,
            }
            for item in rates
        ]
        return JSONResponse(
            content={"symbol": symbol, "timeframe": timeframe.value, "bars": payload}
        )

    @app.get("/account")
    def account() -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        info = module.account_info()
        if info is None:
            return JSONResponse(status_code=503, content={"detail": "account_info failed"})
        return JSONResponse(
            content={
                "login": info.login,
                "server": info.server,
                "currency": info.currency,
                "balance": float(info.balance),
                "equity": float(info.equity),
                "margin_free": float(info.margin_free),
                "leverage": int(info.leverage),
            }
        )

    @app.get("/positions")
    def positions() -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        rows = module.positions_get() or []
        return JSONResponse(
            content=[
                {
                    "ticket": int(row.ticket),
                    "symbol": row.symbol,
                    "volume": float(row.volume),
                    "price_open": float(row.price_open),
                    "profit": float(row.profit),
                    "side": "buy" if int(row.type) == 0 else "sell",
                }
                for row in rows
            ]
        )

    @app.get("/quote")
    def quote(symbol: str = Query(min_length=1)) -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        tick = module.symbol_info_tick(symbol)
        if tick is None:
            return JSONResponse(status_code=404, content={"detail": f"symbol {symbol} not found"})
        return JSONResponse(
            content={
                "symbol": symbol,
                "bid": float(tick.bid),
                "ask": float(tick.ask),
                "last": float(tick.last or tick.bid),
                "time": int(tick.time),
            }
        )

    @app.post("/close")
    def close(body: CloseBody) -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        positions = module.positions_get(ticket=body.ticket) or []
        if not positions:
            return JSONResponse(status_code=404, content={"detail": "position not found"})
        row = positions[0]
        tick = module.symbol_info_tick(row.symbol)
        info = module.symbol_info(row.symbol)
        flags = int(getattr(info, "filling_mode", 0) or 0)
        if flags & 1:
            filling = module.ORDER_FILLING_FOK
        elif flags & 2:
            filling = module.ORDER_FILLING_IOC
        else:
            filling = module.ORDER_FILLING_RETURN
        closing_sell = int(row.type) == 0
        request: dict[str, Any] = {
            "action": module.TRADE_ACTION_DEAL,
            "position": int(row.ticket),
            "symbol": row.symbol,
            "volume": float(row.volume),
            "type": module.ORDER_TYPE_SELL if closing_sell else module.ORDER_TYPE_BUY,
            "price": float(tick.bid if closing_sell else tick.ask),
            "deviation": 30,
            "magic": 20261205,
            "comment": "qd-close",
            "type_time": module.ORDER_TIME_GTC,
            "type_filling": filling,
        }
        result = module.order_send(request)
        if result is None:
            return JSONResponse(status_code=503, content={"detail": str(module.last_error())})
        accepted = int(result.retcode) in {10008, 10009}
        return JSONResponse(
            content={
                "closed": accepted,
                "retcode": int(result.retcode),
                "ticket": int(row.ticket),
                "comment": str(result.comment or ""),
            }
        )

    @app.post("/order")
    def order(body: OrderBody) -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        tick = module.symbol_info_tick(body.symbol)
        if tick is None:
            return JSONResponse(
                status_code=404, content={"detail": f"symbol {body.symbol} not found"}
            )
        is_buy = body.side == "buy"
        market = body.order_type == "market"
        if not market and body.price is None:
            return JSONResponse(status_code=400, content={"detail": "limit order requires price"})
        request: dict[str, Any] = {
            "action": module.TRADE_ACTION_DEAL if market else module.TRADE_ACTION_PENDING,
            "symbol": body.symbol,
            "volume": body.volume,
            "type": (
                module.ORDER_TYPE_BUY
                if market and is_buy
                else module.ORDER_TYPE_SELL
                if market
                else module.ORDER_TYPE_BUY_LIMIT
                if is_buy
                else module.ORDER_TYPE_SELL_LIMIT
            ),
            "deviation": body.deviation,
            "magic": 20261205,
            "comment": body.client_order_id[:31],
            "type_time": module.ORDER_TIME_GTC,
        }
        if market:
            request["price"] = float(tick.ask if is_buy else tick.bid)
            # Brokers differ: EURUSD on MetaQuotes-Demo supports FOK/RETURN, not IOC.
            symbol_info = module.symbol_info(body.symbol)
            flags = int(getattr(symbol_info, "filling_mode", 0) or 0)
            if flags & 1:
                filling = module.ORDER_FILLING_FOK
            elif flags & 2:
                filling = module.ORDER_FILLING_IOC
            else:
                filling = module.ORDER_FILLING_RETURN
            request["type_filling"] = filling
        else:
            request["price"] = body.price
        result = module.order_send(request)
        if result is None:
            return JSONResponse(status_code=503, content={"detail": str(module.last_error())})
        accepted = int(result.retcode) in {10008, 10009}
        return JSONResponse(
            content={
                "ticket": int(result.order or 0),
                "retcode": int(result.retcode),
                "status": "submitted" if accepted else "rejected",
                "price": float(result.price or 0),
                "volume": float(result.volume or 0),
                "comment": str(result.comment or ""),
            }
        )

    @app.get("/orders")
    def open_orders(symbol: str | None = None) -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        rows = module.orders_get(symbol=symbol) if symbol else module.orders_get()
        return JSONResponse(content=[_order_payload(row) for row in rows or []])

    @app.get("/order")
    def order_status(ticket: int | None = None, comment: str | None = None) -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        if ticket is None and comment is None:
            return JSONResponse(
                status_code=400, content={"detail": "ticket or comment is required"}
            )
        if ticket is not None:
            open_rows = module.orders_get(ticket=ticket) or []
        else:
            open_rows = [row for row in (module.orders_get() or []) if str(row.comment) == comment]
        if open_rows:
            return JSONResponse(content=_order_payload(open_rows[0]))
        history = (
            module.history_orders_get(ticket=ticket)
            if ticket is not None
            else module.history_orders_get()
        ) or []
        if history:
            return JSONResponse(content=_order_payload(history[-1]))
        return JSONResponse(status_code=404, content={"detail": "order not found"})

    @app.delete("/order")
    def cancel_order(ticket: int) -> JSONResponse:
        try:
            module = _load_mt5()
        except TerminalUnavailableError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        result = module.order_send({"action": module.TRADE_ACTION_REMOVE, "order": ticket})
        if result is None:
            return JSONResponse(status_code=503, content={"detail": str(module.last_error())})
        return JSONResponse(
            content={
                "ticket": ticket,
                "retcode": int(result.retcode),
                "cancelled": int(result.retcode) == 10009,
            }
        )

    return app


_STATE_MAP = {
    0: "submitted",
    1: "submitted",
    2: "canceled",
    3: "partially_filled",
    4: "filled",
    5: "rejected",
    6: "expired",
}


def _order_payload(row: Any) -> dict[str, object]:
    return {
        "ticket": int(row.ticket),
        "symbol": str(row.symbol),
        "volume": float(row.volume_initial),
        "filled_volume": float(row.volume_initial) - float(row.volume_current),
        "price": float(row.price_open),
        "state": _STATE_MAP.get(int(row.state), "submitted"),
        "comment": str(row.comment or ""),
    }
