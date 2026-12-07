"""One-command dev launcher: API + worker + UI, no PowerShell required.

Usage (from repo root):

    .venv\\Scripts\\python.exe scripts\\dev.py
    start.cmd            # Windows one-click wrapper

UI: built `frontend/dist` is served by scripts/e2e_serve.py when present,
otherwise Vite dev is used. MT5 bridge starts automatically when the terminal
and MetaTrader5 package are present; `--mt5` forces it, `--no-mt5` disables it.
Ctrl+C stops all children.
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


def main() -> int:
    if not (ROOT / ".env").exists():
        print("Нет .env: сначала запусти run_dev.ps1 один раз или создай .env из .env.example")
        return 1
    LOGS.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PYTHONPATH"] = f"{ROOT / 'backend'};{ROOT}"
    python = str(PYTHON)
    services: list[tuple[str, list[str], Path | None, dict[str, str]]] = []

    if not port_busy(API_PORT):
        services.append(
            (
                "api",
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
        )
    if not port_busy(UI_PORT):
        dist = ROOT / "frontend" / "dist"
        if dist.exists():
            services.append(("ui", [python, str(ROOT / "scripts" / "e2e_serve.py")], ROOT, env))
        else:
            node = ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
            services.append(
                (
                    "ui",
                    [shutil.which("node") or "node", str(node)],
                    ROOT / "frontend",
                    env,
                )
            )

    start_mt5 = "--mt5" in sys.argv or ("--no-mt5" not in sys.argv and mt5_available())
    if start_mt5 and not port_busy(BRIDGE_PORT):
        services.append(
            (
                "mt5",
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
        )

    services.append(("worker", [python, "-m", "worker.consumer"], ROOT, env))

    processes: list[tuple[str, subprocess.Popen[bytes], IO[bytes]]] = []
    for name, command, cwd, service_env in services:
        log = (LOGS / f"dev-{name}.log").open("wb")
        try:
            process = subprocess.Popen(
                command,
                cwd=str(cwd) if cwd else None,
                env=service_env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        except FileNotFoundError as exc:
            print(f"{name}: не запустился — {exc}")
            log.close()
            continue
        processes.append((name, process, log))
        print(f"{name}: запущен (pid {process.pid})")

    if not processes:
        print("Все сервисы уже слушают порты — открываю UI")
    else:
        print(f"UI: http://127.0.0.1:{UI_PORT}  (логи: {LOGS})")
        time.sleep(3)
        if "--no-browser" not in sys.argv:
            webbrowser.open(f"http://127.0.0.1:{UI_PORT}/login")

    try:
        while processes:
            for name, process, service_log in list(processes):
                code = process.poll()
                if code is not None:
                    print(f"{name}: завершился (код {code}), см. logs/dev-{name}.log")
                    service_log.close()
                    processes.remove((name, process, service_log))
            if processes:
                time.sleep(1)
    except KeyboardInterrupt:
        print("Останавливаю…")
    finally:
        for _name, process, service_log in processes:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            service_log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
