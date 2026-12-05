"""End-to-end smoke test against a running QuantDesk dev stack.

Checks exactly what M0 promises (SPEC §13): the API is up, `/readyz` is `ok`
(the worker heartbeat is fresh), the admin from `.env` can log in, the status
WebSocket authenticates with its first frame and pushes updates, and bad
credentials are rejected.

Usage (API and worker must be running):

    python -m scripts.smoke --base-url http://127.0.0.1:5173

Exit code 0 means every check passed. Uses dev dependencies (httpx, websockets).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

import httpx
import websockets


class SmokeError(RuntimeError):
    pass


def check(condition: bool, message: str) -> None:
    status = "ok  " if condition else "FAIL"
    print(f"[{status}] {message}")
    if not condition:
        raise SmokeError(message)


async def run(base_url: str, email: str, password: str) -> None:
    ws_url = base_url.replace("https://", "wss://").replace("http://", "ws://") + "/ws/status"

    async with httpx.AsyncClient(base_url=base_url, timeout=10) as client:
        health = await client.get("/healthz")
        check(health.status_code == 200, "/healthz returns 200")

        ready = await client.get("/readyz")
        body = ready.json()
        components = {item["name"]: item["status"] for item in body["components"]}
        check(ready.status_code == 200, f"/readyz returns 200 (schema {body['schema_version']})")
        check(components.get("database") == "ok", "database component is ok")
        check(components.get("worker") == "ok", "worker heartbeat is fresh")

        unauthorized = await client.get("/api/v1/status")
        check(unauthorized.status_code == 401, "/api/v1/status rejects anonymous access")

        bad_login = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": password + "-wrong"}
        )
        check(bad_login.status_code == 401, "wrong password is rejected")

        login = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        check(login.status_code == 200, "admin can log in")
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        me = await client.get("/api/v1/auth/me", headers=headers)
        check(me.status_code == 200 and me.json()["role"] == "admin", "token identifies the admin")

        status = await client.get("/api/v1/status", headers=headers)
        payload = status.json()
        check(status.status_code == 200, "authenticated status read works")
        check(payload["live_trading_enabled"] is False, "live trading is disabled in M0")
        check(payload["trading_mode"] == "paper", "trading mode is paper")

        providers = await client.get("/api/v1/providers", headers=headers)
        check(providers.status_code == 200, "provider registry is readable")
        implemented = [item for item in providers.json() if item["implemented"]]
        check(len(implemented) >= 4, f"{len(implemented)} provider adapters implemented")

        instruments = await client.get("/api/v1/instruments", headers=headers)
        check(instruments.status_code == 200, "instrument list is readable")
        items = instruments.json()
        check(len(items) >= 4, f"{len(items)} instruments registered")
        check(all(len(item["sources"]) >= 1 for item in items), "every instrument has a source")
        check(
            all(item["depth"]["bars"] >= 0 and "missing_percent" in item for item in items),
            "depth and data-quality metrics are exposed",
        )

        with_data = [item for item in items if item["depth"]["bars"] > 0]
        if not with_data:
            print("[warn] no market data yet: click 'Fetch' on the Data page (or POST /sync)")
        else:
            target = with_data[0]
            bars = await client.get(
                f"/api/v1/instruments/{target['id']}/bars",
                headers=headers,
                params={
                    "timeframe": "1h",
                    "limit": 100,
                    "indicators": "ema:20,rsi:14,bollinger:20:2",
                },
            )
            check(bars.status_code == 200, f"bars for {target['symbol']} are readable")
            chart = bars.json()
            check(len(chart["bars"]) > 0, f"{len(chart['bars'])} bars returned")
            check(
                {"ema_20", "rsi_14", "bollinger_20_2"} <= set(chart["indicators"]),
                "three indicators are computed on the server",
            )
            check(chart["source"] is not None, f"source provenance is present: {chart['source']}")

        strategies = await client.get("/api/v1/strategies", headers=headers)
        check(
            strategies.status_code == 200 and len(strategies.json()) == 5,
            "five strategies are registered",
        )
        notifications = await client.get("/api/v1/notifications/status", headers=headers)
        check(notifications.status_code == 200, "notification channel status is readable")
        channel = notifications.json()["channel"]
        print(f"[info] notification channel: {channel}")
        journal = await client.get("/api/v1/signals", headers=headers, params={"limit": 5})
        check(journal.status_code == 200, "signal journal is readable")
        print(f"[info] stored signals in the journal: {len(journal.json())} (last 5)")

        backtests = await client.get("/api/v1/backtests", headers=headers, params={"limit": 5})
        check(backtests.status_code == 200, "backtest history is readable")
        print(f"[info] stored backtest runs: {len(backtests.json())} (last 5)")

        optimizations = await client.get(
            "/api/v1/optimizations", headers=headers, params={"limit": 5}
        )
        check(optimizations.status_code == 200, "optimization history is readable")
        print(f"[info] stored optimization jobs: {len(optimizations.json())} (last 5)")

        paper = await client.get("/api/v1/paper/account", headers=headers)
        check(paper.status_code == 200, "paper account is readable")
        print(f"[info] paper cash: {paper.json()['cash']} {paper.json()['currency']}")

    async with websockets.connect(ws_url) as websocket:
        await websocket.send(json.dumps({"type": "auth", "token": token}))
        snapshot = json.loads(await asyncio.wait_for(websocket.recv(), timeout=5))
        check(snapshot["type"] == "status", "WS sends a snapshot after auth")
        check(snapshot["data"]["version"] == payload["version"], "WS snapshot matches REST status")
        pushed = json.loads(await asyncio.wait_for(websocket.recv(), timeout=10))
        check(pushed["type"] == "status", "WS pushes periodic updates")

    for label, frame in (
        ("bad token", {"type": "auth", "token": "not-a-jwt"}),
        ("missing token", {"type": "auth"}),
    ):
        try:
            async with websockets.connect(ws_url) as websocket:
                await websocket.send(json.dumps(frame))
                await asyncio.wait_for(websocket.recv(), timeout=5)
        except websockets.exceptions.ConnectionClosed as exc:
            check(exc.code == 4401, f"WS closes {label} with 4401")
        else:
            raise SmokeError(f"WS accepted a connection with {label}")

    print("\nSmoke test passed.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantDesk M0 smoke test.")
    parser.add_argument("--base-url", default="http://127.0.0.1:5173")
    parser.add_argument("--email", default=os.environ.get("QUANTDESK_ADMIN_EMAIL", ""))
    parser.add_argument("--password", default=os.environ.get("QUANTDESK_ADMIN_PASSWORD", ""))
    args = parser.parse_args(argv)

    if not args.email or not args.password:
        print(
            "Pass --email/--password or set QUANTDESK_ADMIN_EMAIL/QUANTDESK_ADMIN_PASSWORD.",
            file=sys.stderr,
        )
        return 2

    try:
        asyncio.run(run(args.base_url.rstrip("/"), args.email, args.password))
    except SmokeError:
        return 1
    except (httpx.HTTPError, OSError) as exc:
        print(f"[FAIL] cannot reach {args.base_url}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
