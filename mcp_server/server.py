"""QuantDesk MCP tools (Streamable HTTP, SPEC FR-13).

Every tool calls the local REST API; it never touches SQLite or the broker directly.
Money-moving tools default to `dry_run=True` and require `confirm=True`.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from mcp.server.fastmcp import FastMCP


class ApiClient(Protocol):
    def get(self, path: str, **kwargs: Any) -> Any: ...

    def post(self, path: str, **kwargs: Any) -> Any: ...

    def put(self, path: str, **kwargs: Any) -> Any: ...

    def text(self, path: str, **kwargs: Any) -> str: ...


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def build_server(api: ApiClient, *, host: str = "127.0.0.1", port: int = 8010) -> FastMCP:
    server = FastMCP(
        "quantdesk",
        instructions=(
            "QuantDesk: market history, screening, backtests, paper trading. "
            "Money-moving tools default to dry_run=true; pass confirm=true to execute."
        ),
        host=host,
        port=port,
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
    )

    @server.tool()
    def list_strategies() -> str:
        """List registered strategies and their parameter schemas."""
        return _dump(api.get("/api/v1/strategies"))

    @server.tool()
    def list_instruments(timeframe: str = "1d") -> str:
        """List instruments with source and history depth for a timeframe."""
        return _dump(api.get("/api/v1/instruments", params={"timeframe": timeframe}))

    @server.tool()
    def get_bars(
        instrument_id: int,
        timeframe: str = "1d",
        limit: int = 300,
        indicators: str = "",
    ) -> str:
        """Read OHLCV history; `indicators` is a comma-separated list (ema20,rsi14)."""
        return _dump(
            api.get(
                f"/api/v1/instruments/{instrument_id}/bars",
                params={"timeframe": timeframe, "limit": limit, "indicators": indicators},
            )
        )

    @server.tool()
    def run_screener(timeframe: str = "1d", strategies: list[str] | None = None) -> str:
        """Run the strategy screener across the instrument universe."""
        return _dump(
            api.post(
                "/api/v1/screener/run",
                json={"timeframe": timeframe, "strategies": strategies},
            )
        )

    @server.tool()
    def run_backtest(
        strategy_key: str,
        instrument_ids: list[int],
        timeframe: str = "1d",
        start: str = "2024-01-01",
        end: str = "2025-01-01",
        initial_cash: float = 100_000.0,
        position_size_pct: float = 10.0,
        commission_bps: float = 5.0,
        spread_bps: float = 0.0,
        slippage_bps: float = 0.0,
        max_holding_bars: int = 0,
        participation: float = 0.1,
    ) -> str:
        """Run a deterministic backtest and return metrics, equity and trades count."""
        payload = {
            "strategy_key": strategy_key,
            "instrument_ids": instrument_ids,
            "timeframe": timeframe,
            "start": start,
            "end": end,
            "initial_cash": initial_cash,
            "position_size_pct": position_size_pct,
            "commission_bps": commission_bps,
            "spread_bps": spread_bps,
            "slippage_bps": slippage_bps,
            "max_holding_bars": max_holding_bars,
            "participation": participation,
        }
        return _dump(api.post("/api/v1/backtests", json=payload))

    @server.tool()
    def get_backtest_report(run_id: int) -> str:
        """Full backtest report: params, equity curve, trades, fills."""
        return _dump(api.get(f"/api/v1/backtests/{run_id}"))

    @server.tool()
    def list_backtests(limit: int = 20) -> str:
        """Recent backtest runs."""
        return _dump(api.get("/api/v1/backtests", params={"limit": limit}))

    @server.tool()
    def paper_account(timeframe: str = "1d") -> str:
        """Paper account summary (cash, equity, P&L)."""
        return _dump(api.get("/api/v1/paper/account", params={"timeframe": timeframe}))

    @server.tool()
    def paper_positions(timeframe: str = "1d") -> str:
        """Open paper positions."""
        return _dump(api.get("/api/v1/paper/positions", params={"timeframe": timeframe}))

    @server.tool()
    def paper_orders(limit: int = 50) -> str:
        """Recent paper orders."""
        return _dump(api.get("/api/v1/paper/orders", params={"limit": limit}))

    @server.tool()
    def place_paper_order(
        instrument_id: int,
        side: str,
        qty: float,
        timeframe: str = "1d",
        stop: float | None = None,
        take: float | None = None,
        dry_run: bool = True,
        confirm: bool = False,
    ) -> str:
        """Place a paper order. Defaults to dry_run; real placement needs confirm=true."""
        payload = {
            "instrument_id": instrument_id,
            "side": side,
            "qty": qty,
            "timeframe": timeframe,
            "stop": stop,
            "take": take,
        }
        if dry_run or not confirm:
            return _dump(
                {"dry_run": True, "request": payload, "note": "pass confirm=true to execute"}
            )
        return _dump(api.post("/api/v1/paper/orders", json=payload))

    @server.tool()
    def live_status() -> str:
        """Live gate state, broker health and balance (read-only)."""
        return _dump(api.get("/api/v1/live/status"))

    @server.tool()
    def reconcile_live(dry_run: bool = True, confirm: bool = False) -> str:
        """Reconcile live orders with the broker; execution requires confirm=true."""
        if dry_run or not confirm:
            return _dump({"dry_run": True, "note": "pass confirm=true to reconcile"})
        return _dump(api.post("/api/v1/live/reconcile"))

    @server.tool()
    def get_system_status() -> str:
        """System status: database, worker, providers."""
        return _dump(api.get("/api/v1/status"))

    @server.tool()
    def get_health() -> str:
        """Liveness probe."""
        return _dump(api.get("/healthz"))

    @server.tool()
    def get_readiness() -> str:
        """Readiness probe (database + worker heartbeat)."""
        return _dump(api.get("/readyz"))

    @server.tool()
    def list_providers() -> str:
        """Provider registry with capability matrix."""
        return _dump(api.get("/api/v1/providers"))

    @server.tool()
    def get_instrument(instrument_id: int, timeframe: str = "1d") -> str:
        """One instrument with sources and history depth."""
        return _dump(
            api.get(f"/api/v1/instruments/{instrument_id}", params={"timeframe": timeframe})
        )

    @server.tool()
    def sync_instrument(instrument_id: int, timeframe: str = "1d", days: int = 30) -> str:
        """Download history through the provider chain and rebuild silver."""
        return _dump(
            api.post(
                f"/api/v1/instruments/{instrument_id}/sync",
                params={"timeframe": timeframe, "days": days},
            )
        )

    @server.tool()
    def get_current_user() -> str:
        """Current API user/role."""
        return _dump(api.get("/api/v1/auth/me"))

    @server.tool()
    def list_signals(limit: int = 100, status: str = "") -> str:
        """Stored signals, newest first."""
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        return _dump(api.get("/api/v1/signals", params=params))

    @server.tool()
    def acknowledge_signal(signal_id: int) -> str:
        """Acknowledge a manual signal."""
        return _dump(api.post(f"/api/v1/signals/{signal_id}/acknowledge"))

    @server.tool()
    def notification_status() -> str:
        """Notification channels configured on this instance."""
        return _dump(api.get("/api/v1/notifications/status"))

    @server.tool()
    def compare_backtests(run_ids: list[int]) -> str:
        """Compare metrics of several backtest runs."""
        return _dump(
            api.get("/api/v1/backtests/compare", params={"ids": ",".join(map(str, run_ids))})
        )

    @server.tool()
    def export_backtest_csv(run_id: int) -> str:
        """Trades of a backtest run as CSV text."""
        return api.text(f"/api/v1/backtests/{run_id}/export.csv")

    @server.tool()
    def list_optimizations(limit: int = 20) -> str:
        """Optimization history, newest first."""
        return _dump(api.get("/api/v1/optimizations", params={"limit": limit}))

    @server.tool()
    def start_optimization(
        strategy_key: str,
        instrument_ids: list[int],
        timeframe: str = "1h",
        start: str = "2025-01-01",
        end: str = "2025-10-01",
        objective: str = "sharpe",
        sampler: str = "random",
        trials: int = 50,
        train_days: int = 30,
        test_days: int = 7,
        step_days: int = 7,
        workers: int = 4,
    ) -> str:
        """Start a walk-forward optimization job (compute only)."""
        payload = {
            "strategy_key": strategy_key,
            "instrument_ids": instrument_ids,
            "timeframe": timeframe,
            "start": start,
            "end": end,
            "objective": objective,
            "sampler": sampler,
            "trials": trials,
            "train_days": train_days,
            "test_days": test_days,
            "step_days": step_days,
            "workers": workers,
        }
        return _dump(api.post("/api/v1/optimizations", json=payload))

    @server.tool()
    def get_optimization(job_id: int) -> str:
        """Optimization job status and progress."""
        return _dump(api.get(f"/api/v1/optimizations/{job_id}"))

    @server.tool()
    def get_optimization_report(job_id: int) -> str:
        """Walk-forward report: windows, IS/OOS metrics, multiple-testing accounting."""
        return _dump(api.get(f"/api/v1/optimizations/{job_id}/report"))

    @server.tool()
    def cancel_optimization(job_id: int, dry_run: bool = True, confirm: bool = False) -> str:
        """Cancel an optimization job; requires confirm=true."""
        if dry_run or not confirm:
            return _dump({"dry_run": True, "job_id": job_id, "note": "pass confirm=true to cancel"})
        return _dump(api.post(f"/api/v1/optimizations/{job_id}/cancel"))

    @server.tool()
    def export_optimization_csv(job_id: int) -> str:
        """All trials of an optimization job as CSV text."""
        return api.text(f"/api/v1/optimizations/{job_id}/export.csv")

    @server.tool()
    def get_risk_limits() -> str:
        """Effective global risk limits."""
        return _dump(api.get("/api/v1/risk/limits"))

    @server.tool()
    def update_risk_limit(
        name: str,
        value: float,
        action: str = "reject",
        dry_run: bool = True,
        confirm: bool = False,
    ) -> str:
        """Update one global risk limit; money-affecting, requires confirm=true."""
        payload = {"limits": [{"name": name, "value": value, "action": action}]}
        if dry_run or not confirm:
            return _dump(
                {"dry_run": True, "request": payload, "note": "pass confirm=true to apply"}
            )
        return _dump(api.put("/api/v1/risk/limits", json=payload))

    @server.tool()
    def live_preflight() -> str:
        """Step 1 of live enable: credentials, broker reachability, funding."""
        return _dump(api.post("/api/v1/live/preflight"))

    @server.tool()
    def live_arm(nonce: str) -> str:
        """Step 2 of live enable: exchange the preflight nonce for an arm token."""
        return _dump(api.post("/api/v1/live/arm", json={"nonce": nonce}))

    @server.tool()
    def live_enable(
        token: str, confirm_phrase: str, dry_run: bool = True, confirm: bool = False
    ) -> str:
        """Step 3: enable live for this process; requires confirm=true."""
        payload = {"token": token, "confirm": confirm_phrase}
        if dry_run or not confirm:
            return _dump({"dry_run": True, "request": {"confirm": confirm_phrase}})
        return _dump(api.post("/api/v1/live/enable", json=payload))

    @server.tool()
    def live_disable(dry_run: bool = True, confirm: bool = False) -> str:
        """Disable live trading immediately; requires confirm=true."""
        if dry_run or not confirm:
            return _dump({"dry_run": True, "note": "pass confirm=true to disable"})
        return _dump(api.post("/api/v1/live/disable"))

    @server.tool()
    def live_kill_switch(flatten: bool = False, dry_run: bool = True, confirm: bool = False) -> str:
        """Cancel all live orders (optionally flatten); requires confirm=true."""
        if dry_run or not confirm:
            return _dump({"dry_run": True, "flatten": flatten, "note": "pass confirm=true"})
        return _dump(api.post("/api/v1/live/kill-switch", params={"flatten": str(flatten).lower()}))

    @server.tool()
    def live_balance() -> str:
        """Live broker wallet balance."""
        return _dump(api.get("/api/v1/live/balance"))

    @server.tool()
    def live_positions() -> str:
        """Live broker positions."""
        return _dump(api.get("/api/v1/live/positions"))

    @server.tool()
    def live_orders() -> str:
        """Open live orders at the broker."""
        return _dump(api.get("/api/v1/live/orders"))

    @server.tool()
    def place_live_order(
        symbol: str,
        side: str,
        qty: float,
        order_type: str = "market",
        price: float | None = None,
        dry_run: bool = True,
        confirm: bool = False,
    ) -> str:
        """Place a live order through the risk engine; requires confirm=true."""
        payload = {
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "order_type": order_type,
            "price": price,
        }
        if dry_run or not confirm:
            return _dump({"dry_run": True, "request": payload, "note": "pass confirm=true"})
        return _dump(api.post("/api/v1/live/orders", json=payload))

    return server


__all__ = ["build_server"]
