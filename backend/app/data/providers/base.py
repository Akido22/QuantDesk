"""Provider protocol and shared HTTP plumbing (SPEC FR-1)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, runtime_checkable

import httpx

from app.models.market import ProviderCapabilities, RawBar, Timeframe


@dataclass(frozen=True, slots=True)
class ProviderInfo:
    id: str
    kind: str
    capabilities: ProviderCapabilities


class ProviderError(RuntimeError):
    """Base class for any provider failure; the caller moves down the fallback chain."""

    def __init__(self, provider: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.retryable = retryable


class ProviderUnavailableError(ProviderError):
    """Network error, timeout, 5xx, rate limit."""


class SymbolNotSupportedError(ProviderError):
    """The provider has no data for this symbol/timeframe."""


@runtime_checkable
class MarketDataProvider(Protocol):
    info: ProviderInfo

    def get_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        *,
        limit: int | None = None,
    ) -> list[RawBar]: ...

    def health(self) -> tuple[bool, str]: ...


class HttpProvider:
    """Small synchronous HTTP client with bounded retries and exponential backoff.

    A full circuit breaker (SPEC FR-1) belongs to the provider registry and
    arrives with the scheduler in M2; here each call gets at most `retries`
    extra attempts, which is enough to survive a transient 5xx.
    """

    provider_id: str = "http"

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        verify_tls: bool = True,
        headers: dict[str, str] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._client = httpx.Client(
            timeout=timeout_seconds,
            verify=verify_tls,
            headers={"User-Agent": "QuantDesk/0.1 (+self-hosted)", **(headers or {})},
            follow_redirects=True,
            transport=transport,
        )

    @property
    def client(self) -> httpx.Client:
        return self._client

    def close(self) -> None:
        self._client.close()

    def get_json(
        self,
        path: str,
        params: dict[str, str | int | float] | None = None,
        *,
        allow_404: bool = False,
    ) -> object:
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.get(f"{self._base_url}{path}", params=params)
            except httpx.TransportError as exc:
                last_error = exc
                if attempt < self._max_retries:
                    self._sleep(attempt)
                    continue
                msg = f"transport error: {type(exc).__name__}"
                raise ProviderUnavailableError(self.provider_id, msg, retryable=True) from exc

            if response.status_code == 404 and allow_404:
                return None
            if response.status_code == 429 or response.status_code >= 500:
                last_error = ProviderUnavailableError(
                    self.provider_id, f"HTTP {response.status_code}", retryable=True
                )
                if attempt < self._max_retries:
                    self._sleep(attempt)
                    continue
                raise ProviderUnavailableError(
                    self.provider_id, f"HTTP {response.status_code}", retryable=True
                )
            if response.status_code >= 400:
                raise SymbolNotSupportedError(
                    self.provider_id, f"HTTP {response.status_code} for {path}"
                )
            return response.json()

        msg = "retries exhausted"
        raise ProviderUnavailableError(self.provider_id, msg, retryable=True) from last_error

    def post_json(
        self,
        path: str,
        body: dict[str, object],
        *,
        allow_404: bool = False,
    ) -> object:
        """POST JSON with the same retry policy as :meth:`get_json`."""
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(f"{self._base_url}{path}", json=body)
            except httpx.TransportError as exc:
                last_error = exc
                if attempt < self._max_retries:
                    self._sleep(attempt)
                    continue
                msg = f"transport error: {type(exc).__name__}"
                raise ProviderUnavailableError(self.provider_id, msg, retryable=True) from exc

            if response.status_code == 404 and allow_404:
                return None
            if response.status_code == 429 or response.status_code >= 500:
                last_error = ProviderUnavailableError(
                    self.provider_id, f"HTTP {response.status_code}", retryable=True
                )
                if attempt < self._max_retries:
                    self._sleep(attempt)
                    continue
                raise ProviderUnavailableError(
                    self.provider_id, f"HTTP {response.status_code}", retryable=True
                )
            if response.status_code >= 400:
                raise SymbolNotSupportedError(
                    self.provider_id, f"HTTP {response.status_code} for {path}"
                )
            return response.json()

        msg = "retries exhausted"
        raise ProviderUnavailableError(self.provider_id, msg, retryable=True) from last_error

    def _sleep(self, attempt: int) -> None:
        time.sleep(min(0.5 * (2**attempt), 4.0))
