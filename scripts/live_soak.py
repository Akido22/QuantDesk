"""Read-only demo soak for the live-trading gate (production readiness, no money).

Runs N cycles against a running QuantDesk API and records what the live gate
reports: `GET /api/v1/live/status` and `GET /api/v1/live/readiness` on every
cycle. The default path is strictly read-only: it never calls preflight/arm/
enable, never places an order and never cancels one.

`--reconcile` additionally calls `POST /api/v1/live/reconcile`, which only reads
order state from the broker and updates local order statuses; it still places or
cancels nothing. The flag is off by default.

Usage (admin credentials come from the environment, never from argv):

    $env:QUANTDESK_ADMIN_EMAIL = "admin@quantdesk.local"
    $env:QUANTDESK_ADMIN_PASSWORD = "..."
    .\\.venv\\Scripts\\python.exe -m scripts.live_soak --cycles 5 --interval 60

    # long demo soak with a saved report
    .\\.venv\\Scripts\\python.exe -m scripts.live_soak --cycles 120 --interval 3600 `
        --output logs\\live-soak.json

Exit code 0 means every cycle had `ready=true` and a healthy broker. Exit code 1
means at least one cycle failed, readiness was false or the broker was unhealthy.
Exit code 2 is a usage/config error (missing credentials, running API, ...).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

RECONCILE_ACTOR = "live-soak"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"


class SoakError(RuntimeError):
    """A cycle could not read the live gate (network/auth/JSON problem)."""


class SoakSource(Protocol):
    """Minimal live-gate surface the soak needs; tests use a fake implementation."""

    def status(self) -> dict[str, Any]: ...

    def readiness(self) -> dict[str, Any]: ...

    def reconcile(self, *, actor: str) -> dict[str, Any]: ...


class HttpLiveSource:
    """Thin authenticated client over the read-only live API endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        email: str,
        password: str,
        timeout: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout)
        self._owns_client = client is None
        self._token = self._login(email, password)

    def _login(self, email: str, password: str) -> str:
        response = self._client.post(
            f"{self._base}/api/v1/auth/login",
            json={"email": email, "password": password},
            timeout=10.0,
        )
        payload = _json(response, "login")
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            raise SoakError("login succeeded without an access_token")
        return token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def status(self) -> dict[str, Any]:
        response = self._client.get(f"{self._base}/api/v1/live/status", headers=self._headers())
        return _json(response, "live status")

    def readiness(self) -> dict[str, Any]:
        response = self._client.get(f"{self._base}/api/v1/live/readiness", headers=self._headers())
        return _json(response, "live readiness")

    def reconcile(self, *, actor: str) -> dict[str, Any]:
        response = self._client.post(f"{self._base}/api/v1/live/reconcile", headers=self._headers())
        return _json(response, "live reconcile")

    def close(self) -> None:
        if self._owns_client:
            self._client.close()


def _json(response: httpx.Response, action: str) -> dict[str, Any]:
    if response.status_code >= 400:
        raise SoakError(f"{action} failed: HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise SoakError(f"{action} returned non-JSON") from exc
    if not isinstance(payload, dict):
        raise SoakError(f"{action} returned unexpected JSON")
    return payload


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _error_text(exc: Exception) -> str:
    detail = str(exc).strip()
    return detail or exc.__class__.__name__


def collect_cycle(
    source: SoakSource,
    *,
    cycle: int,
    reconcile: bool = False,
    now: Callable[[], datetime] = _utcnow,
) -> dict[str, Any]:
    """Read one status/readiness snapshot and, optionally, reconcile."""
    status = source.status()
    readiness = source.readiness()
    balance = status.get("balance")
    balance_dict = balance if isinstance(balance, dict) else {}
    configured = bool(status.get("broker_configured"))
    healthy = bool(status.get("broker_healthy"))

    record: dict[str, Any] = {
        "cycle": cycle,
        "checked_at": now().isoformat(),
        "environment": status.get("environment"),
        "broker": status.get("broker"),
        "broker_configured": configured,
        "broker_healthy": healthy,
        "equity": _float_or_none(balance_dict.get("equity")),
        "currency": balance_dict.get("currency"),
        "ready": bool(readiness.get("ready")),
        "blockers": [str(item) for item in readiness.get("blockers") or []],
        "warnings": [str(item) for item in readiness.get("warnings") or []],
    }

    if reconcile:
        if not configured or not healthy:
            record["reconcile_skipped"] = "broker is not configured or unhealthy"
        else:
            try:
                record["reconcile"] = source.reconcile(actor=RECONCILE_ACTOR)
            except Exception as exc:  # one failed cycle must not stop the soak
                record["reconcile_error"] = _error_text(exc)
    return record


def run_soak(
    source: SoakSource,
    *,
    cycles: int,
    interval: float,
    reconcile: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = _utcnow,
) -> dict[str, Any]:
    """Run `cycles` read-only probes and return a JSON-serializable summary."""
    if cycles < 1:
        raise ValueError("cycles must be >= 1")
    if interval < 0:
        raise ValueError("interval must be >= 0")

    started = now()
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index in range(1, cycles + 1):
        try:
            records.append(collect_cycle(source, cycle=index, reconcile=reconcile, now=now))
        except Exception as exc:  # keep soaking through a transient failure
            errors.append({"cycle": index, "error": _error_text(exc)})
        if index < cycles and interval > 0:
            sleep(interval)
    finished = now()

    last = records[-1] if records else None
    reconcile_failed = any("reconcile_error" in record for record in records)
    ok = (
        bool(records)
        and not errors
        and not reconcile_failed
        and all(record["ready"] and record["broker_healthy"] for record in records)
    )
    readiness = (
        {
            "ready": last["ready"],
            "blockers": last["blockers"],
            "warnings": last["warnings"],
        }
        if last is not None
        else {"ready": False, "blockers": ["no_successful_cycles"], "warnings": []}
    )
    return {
        "ok": ok,
        "environment": None if last is None else last["environment"],
        "broker": None if last is None else last["broker"],
        "broker_configured": bool(records)
        and all(record["broker_configured"] for record in records),
        "broker_healthy": bool(records) and all(record["broker_healthy"] for record in records),
        "equity": None if last is None else last["equity"],
        "currency": None if last is None else last["currency"],
        "readiness": readiness,
        "cycles_count": len(records),
        "reconcile_requested": reconcile,
        "cycles": records,
        "errors": errors,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
    }


def summary_exit_code(summary: dict[str, Any]) -> int:
    """0 only when every cycle was ready and the broker was healthy."""
    return 0 if summary.get("ok") is True else 1


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return parsed


def _non_negative_float(value: str) -> float:
    parsed = float(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return parsed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only demo soak: N cycles of live status/readiness "
            "(no preflight/arm/enable, no orders, no cancels)."
        )
    )
    parser.add_argument("--cycles", type=_positive_int, default=5)
    parser.add_argument("--interval", type=_non_negative_float, default=60.0)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("QUANTDESK_API_URL", DEFAULT_BASE_URL),
        help="running QuantDesk API (default: %(default)s)",
    )
    parser.add_argument(
        "--reconcile",
        action="store_true",
        help="also call POST /live/reconcile (broker reads only; still no orders)",
    )
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    email = os.environ.get("QUANTDESK_ADMIN_EMAIL", "")
    password = os.environ.get("QUANTDESK_ADMIN_PASSWORD", "")
    if not email or not password:
        print(
            "Set QUANTDESK_ADMIN_EMAIL and QUANTDESK_ADMIN_PASSWORD environment variables.",
            file=sys.stderr,
        )
        return 2

    summary: dict[str, Any]
    source: HttpLiveSource | None = None
    try:
        source = HttpLiveSource(
            base_url=str(args.base_url).rstrip("/"),
            email=email,
            password=password,
        )
        summary = run_soak(
            source,
            cycles=args.cycles,
            interval=args.interval,
            reconcile=bool(args.reconcile),
        )
    except (SoakError, httpx.HTTPError, OSError, ValueError) as exc:
        summary = {
            "ok": False,
            "errors": [{"cycle": 0, "error": _error_text(exc)}],
            "readiness": {
                "ready": False,
                "blockers": ["soak_failed"],
                "warnings": [],
            },
        }
    finally:
        if source is not None:
            source.close()

    rendered = json.dumps(summary, indent=2, ensure_ascii=False)
    print(rendered)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    return summary_exit_code(summary)


if __name__ == "__main__":
    raise SystemExit(main())
