"""Thin authenticated REST client used by MCP tools."""

from __future__ import annotations

from typing import Any

import httpx


class McpApiError(RuntimeError):
    pass


class QuantDeskApi:
    def __init__(
        self,
        *,
        base_url: str,
        email: str,
        password: str,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
            headers={"Accept": "application/json"},
        )
        self._email = email
        self._password = password
        self._token: str | None = None

    def close(self) -> None:
        self._client.close()

    def _login(self) -> None:
        response = self._client.post(
            "/api/v1/auth/login", json={"email": self._email, "password": self._password}
        )
        if response.status_code != 200:
            raise McpApiError(f"login failed: HTTP {response.status_code}")
        payload = response.json()
        token = payload.get("access_token") or payload.get("token")
        if not token:
            raise McpApiError("login response has no access token")
        self._token = str(token)

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        for attempt in (0, 1):
            if self._token is None:
                self._login()
            response = self._client.request(
                method, path, headers={"Authorization": f"Bearer {self._token}"}, **kwargs
            )
            if response.status_code == 401 and attempt == 0:
                self._token = None
                continue
            if response.status_code >= 400:
                raise McpApiError(
                    f"{method} {path}: HTTP {response.status_code} {response.text[:300]}"
                )
            if response.status_code == 204 or not response.content:
                return None
            return response.json()
        raise McpApiError("authentication failed")

    def get(self, path: str, **kwargs: Any) -> Any:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Any:
        return self.request("PUT", path, **kwargs)

    def text(self, path: str, **kwargs: Any) -> str:
        for attempt in (0, 1):
            if self._token is None:
                self._login()
            response = self._client.get(
                path, headers={"Authorization": f"Bearer {self._token}"}, **kwargs
            )
            if response.status_code == 401 and attempt == 0:
                self._token = None
                continue
            if response.status_code >= 400:
                raise McpApiError(f"GET {path}: HTTP {response.status_code}")
            return response.text
        raise McpApiError("authentication failed")


__all__ = ["McpApiError", "QuantDeskApi"]
