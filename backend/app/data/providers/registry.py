"""Provider registry: adapters, capabilities, and test injection (SPEC FR-1).

Providers declared in the database but without an adapter in this stage
(`oanda`, `bybit`, `ccxt`) stay visible in the UI as "adapter missing" instead
of silently disappearing.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.core.config import Settings
from app.data.providers.base import MarketDataProvider, ProviderInfo
from app.data.providers.binance import BinanceProvider
from app.data.providers.bybit import BybitProvider
from app.data.providers.moex_iss import MoexIssProvider
from app.data.providers.mt5 import Mt5BridgeProvider
from app.data.providers.tbank import TbankProvider
from app.data.providers.yahoo import YahooProvider

#: Implemented in M1.
IMPLEMENTED: tuple[str, ...] = ("moex_iss", "yahoo", "binance", "bybit", "mt5")
#: Present in `providers` (SPEC §6) but without an adapter yet.
DECLARED_ONLY: tuple[str, ...] = ("oanda", "ccxt")


def build_providers(settings: Settings) -> dict[str, MarketDataProvider]:
    providers: dict[str, MarketDataProvider] = {
        "moex_iss": MoexIssProvider(
            timeout_seconds=settings.provider_timeout_seconds,
            max_retries=settings.provider_max_retries,
            verify_tls=settings.moex_verify_tls,
        ),
        "yahoo": YahooProvider(
            timeout_seconds=settings.provider_timeout_seconds,
            max_retries=settings.provider_max_retries,
        ),
        "bybit": BybitProvider(
            timeout_seconds=settings.provider_timeout_seconds,
            max_retries=settings.provider_max_retries,
        ),
        "binance": BinanceProvider(
            timeout_seconds=settings.provider_timeout_seconds,
            max_retries=settings.provider_max_retries,
        ),
        "mt5": Mt5BridgeProvider(bridge_url=settings.mt5_bridge_url),
    }
    if settings.tbank_token is not None:
        providers["tbank"] = TbankProvider(
            settings.tbank_token.get_secret_value(),
            timeout_seconds=settings.provider_timeout_seconds,
            max_retries=settings.provider_max_retries,
            verify_tls=settings.tbank_verify_tls,
        )
    return providers


class ProviderRegistry:
    """Holds one adapter instance per provider for the process lifetime.

    Tests inject fakes through `providers`, so no network is touched in CI.
    """

    def __init__(
        self,
        settings: Settings,
        providers: Mapping[str, MarketDataProvider] | None = None,
    ) -> None:
        self._providers: dict[str, MarketDataProvider] = dict(
            providers if providers is not None else build_providers(settings)
        )

    @property
    def catalog(self) -> dict[str, ProviderInfo]:
        return {provider_id: provider.info for provider_id, provider in self._providers.items()}

    def is_implemented(self, provider_id: str) -> bool:
        return provider_id in self._providers

    def get(self, provider_id: str) -> MarketDataProvider | None:
        return self._providers.get(provider_id)

    def close(self) -> None:
        for provider in self._providers.values():
            close = getattr(provider, "close", None)
            if callable(close):
                close()
        self._providers.clear()
