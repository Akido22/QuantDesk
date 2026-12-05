"""Static `dist` server with API proxy for Playwright e2e (no Vite required).

Why: Vite dev needs more memory than this machine reliably has; Playwright only
needs the built frontend and a proxy for `/api/*`. Run after `npm run build`.

    python scripts/e2e_serve.py   # http://127.0.0.1:5173 -> dist + api :8000
"""

from __future__ import annotations

import http.client
import mimetypes
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
DIST = REPO_ROOT / "frontend" / "dist"
API = ("127.0.0.1", 8000)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, directory=str(DIST), **kwargs)  # type: ignore[arg-type]

    def log_message(self, format: str, *args: object) -> None:
        return

    def _proxy(self) -> None:
        body = None
        length = self.headers.get("Content-Length")
        if length:
            body = self.rfile.read(int(length))
        connection = http.client.HTTPConnection(*API, timeout=60)
        headers = {
            key: value
            for key, value in self.headers.items()
            if key.lower() not in {"host", "connection"}
        }
        connection.request(self.command, self.path, body=body, headers=headers)
        response = connection.getresponse()
        payload = response.read()
        self.send_response(response.status)
        for key, value in response.getheaders():
            if key.lower() in {"transfer-encoding", "connection", "content-length"}:
                continue
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        connection.close()

    def do_GET(self) -> None:
        if self.path.startswith("/api/"):
            self._proxy()
            return
        parsed = urlparse(self.path)
        target = DIST / parsed.path.lstrip("/")
        if parsed.path != "/" and not target.exists():
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        self._proxy()

    def do_PUT(self) -> None:
        self._proxy()

    def do_DELETE(self) -> None:
        self._proxy()


def main() -> None:
    mimetypes.add_type("application/javascript", ".js")
    server = ThreadingHTTPServer(("127.0.0.1", 5173), Handler)
    print("e2e static server on http://127.0.0.1:5173")
    server.serve_forever()


if __name__ == "__main__":
    main()
