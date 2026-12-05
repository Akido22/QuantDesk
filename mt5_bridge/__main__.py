"""Run the bridge: `python -m mt5_bridge` (listens on 127.0.0.1:6600)."""

from __future__ import annotations

import uvicorn

from mt5_bridge.main import BRIDGE_PORT, create_bridge_app


def main() -> None:
    uvicorn.run(create_bridge_app(), host="127.0.0.1", port=BRIDGE_PORT, log_level="info")


if __name__ == "__main__":
    main()
