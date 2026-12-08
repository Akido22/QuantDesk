"""One-command dev launcher with restart supervision.

Usage (from repo root):

    .venv\\Scripts\\python.exe scripts\\dev.py
    start.cmd            # Windows one-click wrapper

UI: built `frontend/dist` is served by scripts/e2e_serve.py when present,
otherwise Vite dev is used. MT5 bridge starts automatically when the terminal
and MetaTrader5 package are present; `--mt5` forces it, `--no-mt5` disables it.
Ctrl+C stops all children. If a child exits unexpectedly, it is restarted with
backoff (2s..30s) instead of leaving the UI with an unreachable API.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parents[1]
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
PYTHON = VENV_PY if VENV_PY.exists() else Path(sys.executable)
LOGS = ROOT / "logs"
API_PORT = 8000
UI_PORT = 5173
BRIDGE_PORT = 6600


def acquire_single_instance() -> object | None:
    """Hold a byte-range lock so only one launcher owns the stack."""
    lock_path = LOGS / "dev.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    handle.seek(0, os.SEEK_END)
    if handle.tell() == 0:
        handle.write(b"0")
        handle.flush()
    handle.seek(0)
    try:
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return None
    return handle


def port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def mt5_available() -> bool:
    """True when MetaTrader5 package and a running terminal are present."""
    if os.name != "nt" or importlib.util.find_spec("MetaTrader5") is None:
        return False
    try:
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq terminal64.exe"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "terminal64.exe" in result.stdout.lower()


def _spawn(
    name: str,
    command: list[str],
    cwd: Path | None,
    env: dict[str, str],
) -> tuple[subprocess.Popen[bytes], IO[bytes]]:
    log = (LOGS / f"dev-{name}.log").open("ab")
    try:
        process = subprocess.Popen(
            command,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    except FileNotFoundError:
        log.close()
        raise
    return process, log


def main() -> int:
    if not (ROOT / ".env").exists():
        print("Нет .env: сначала запусти run_dev.ps1 один раз или создай .env из .env.example")
        return 1
    LOGS.mkdir(parents=True, exist_ok=True)
    lock = acquire_single_instance()
    if lock is None:
        print("QuantDesk уже запущен (другой dev.py держит lock) — открываю UI")
        if "--no-browser" not in sys.argv:
            webbrowser.open(f"http://127.0.0.1:{UI_PORT}/login")
        return 0

    env = dict(os.environ)
    env["PYTHONPATH"] = f"{ROOT / 'backend'};{ROOT}"
    python = str(PYTHON)
    specs: dict[str, tuple[list[str], Path | None, dict[str, str]]] = {}

    if not port_busy(API_PORT):
        specs["api"] = (
            [
                python,
                "-m",
                "uvicorn",
                "app.main:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(API_PORT),
                "--log-level",
                "warning",
            ],
            ROOT,
            env,
        )
    if not port_busy(UI_PORT):
        dist = ROOT / "frontend" / "dist"
        if dist.exists():
            specs["ui"] = ([python, str(ROOT / "scripts" / "e2e_serve.py")], ROOT, env)
        else:
            node = ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
            specs["ui"] = (
                [shutil.which("node") or "node", str(node)],
                ROOT / "frontend",
                env,
            )

    start_mt5 = "--mt5" in sys.argv or ("--no-mt5" not in sys.argv and mt5_available())
    if start_mt5 and not port_busy(BRIDGE_PORT):
        specs["mt5"] = (
            [
                python,
                "-m",
                "uvicorn",
                "mt5_bridge.main:create_bridge_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(BRIDGE_PORT),
                "--log-level",
                "warning",
            ],
            ROOT,
            env,
        )

    specs["worker"] = ([python, "-m", "worker.consumer"], ROOT, env)

    running: dict[str, tuple[subprocess.Popen[bytes], IO[bytes], float, int]] = {}
    retry_at: dict[str, float] = {}
    for name in list(specs):
        try:
            process, log = _spawn(name, *specs[name])
        except FileNotFoundError as exc:
            print(f"{name}: не запустился — {exc}")
            retry_at[name] = time.monotonic() + 5
            continue
        running[name] = (process, log, time.monotonic(), 0)
        print(f"{name}: запущен (pid {process.pid})")

    if not specs:
        print("Сервисы уже слушают порты — открываю UI")
        if "--no-browser" not in sys.argv:
            webbrowser.open(f"http://127.0.0.1:{UI_PORT}/login")
        return 0

    print(f"UI: http://127.0.0.1:{UI_PORT}  (логи: {LOGS})")
    time.sleep(3)
    if "--no-browser" not in sys.argv:
        webbrowser.open(f"http://127.0.0.1:{UI_PORT}/login")

    try:
        while True:
            now = time.monotonic()
            for name in list(specs):
                entry = running.get(name)
                if entry is None:
                    if now < retry_at.get(name, 0.0):
                        continue
                    try:
                        process, log = _spawn(name, *specs[name])
                    except FileNotFoundError as exc:
                        print(f"{name}: перезапуск не удался — {exc}")
                        retry_at[name] = now + 10
                        continue
                    running[name] = (process, log, now, 0)
                    print(f"{name}: запущен (pid {process.pid})")
                    continue

                process, log, started, restarts = entry
                code = process.poll()
                if code is None:
                    continue
                log.close()
                del running[name]
                uptime = now - started
                delay = 2.0 if uptime > 60 else min(30.0, 2.0 * (2**restarts))
                retry_at[name] = now + delay
                print(
                    f"{name}: завершился (код {code}, uptime {uptime:.0f}s), "
                    f"перезапуск через {delay:.0f}s — logs/dev-{name}.log"
                )
            time.sleep(1)
    except KeyboardInterrupt:
        print("Останавливаю…")
    finally:
        for _name, (process, log, _started, _restarts) in list(running.items()):
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
