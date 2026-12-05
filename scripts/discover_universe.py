"""Register the M2 instrument universe (SPEC FR-1.1, stage M2).

Sources of the universe:

* MOEX ISS `TQBR` board — the most liquid Russian equities by turnover today;
* Binance — the most liquid USDT spot pairs, stablecoins/leveraged tokens excluded;
* Yahoo — a curated list of US large caps/ETFs and FX pairs (MT5 is primary there
  once a terminal exists; it is registered as the first source of the chain).

Everything is idempotent: instruments and sources are upserted, nothing is deleted.

    python -m scripts.discover_universe --moex 60 --binance 35
"""

from __future__ import annotations

import argparse
import warnings
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings
from app.data.db import create_db_engine
from app.data.migrations import apply_migrations
from app.repositories.instruments import InstrumentRepository

warnings.filterwarnings("ignore", message="Unverified HTTPS request")

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

US_TICKERS = [
    "AAPL",
    "MSFT",
    "NVDA",
    "AMZN",
    "GOOGL",
    "META",
    "TSLA",
    "AVGO",
    "JPM",
    "V",
    "UNH",
    "XOM",
    "MA",
    "COST",
    "PG",
    "JNJ",
    "HD",
    "MRK",
    "ABBV",
    "CVX",
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
]
FX_PAIRS = [
    "EURUSD=X",
    "GBPUSD=X",
    "USDJPY=X",
    "AUDUSD=X",
    "USDCAD=X",
    "USDCHF=X",
    "NZDUSD=X",
    "EURGBP=X",
    "EURJPY=X",
    "GBPJPY=X",
]
STABLE_BASES = {
    "USDC",
    "FDUSD",
    "TUSD",
    "BUSD",
    "USD1",
    "DAI",
    "USDP",
    "EUR",
    "GBP",
    "AEUR",
    "USDE",
    "XUSD",
    "PYUSD",
}
LEVERAGED_SUFFIXES = ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")

CAPABILITIES: dict[str, dict[str, Any]] = {
    "moex_iss": {
        "timeframes": ["1m", "1h", "1d", "1w"],
        "realtime": False,
        "delayed": False,
        "trade": False,
        "history_from": {"1m": "2024-01-01", "1h": "2013-01-01", "1d": "2013-01-01"},
    },
    "yahoo": {
        "timeframes": ["1m", "5m", "15m", "30m", "1h", "1d", "1w"],
        "realtime": False,
        "delayed": True,
        "trade": False,
        "history_from": {"1m": "2023-01-01", "1h": "2019-01-01", "1d": "2003-01-01"},
    },
    "binance": {
        "timeframes": ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1M"],
        "realtime": True,
        "delayed": False,
        "trade": False,
        "history_from": {"1m": "2017-08-17", "1h": "2017-08-17", "1d": "2017-08-17"},
    },
    "mt5": {
        "timeframes": ["1m", "5m", "15m", "30m", "1h", "4h", "1d"],
        "realtime": False,
        "delayed": False,
        "trade": False,
        "history_from": {"1m": "2003-01-01"},
    },
}


@dataclass(frozen=True, slots=True)
class SourceCandidate:
    provider: str
    provider_symbol: str
    priority: int
    is_primary: bool


@dataclass(frozen=True, slots=True)
class InstrumentCandidate:
    symbol: str
    asset_class: str
    base_ccy: str
    quote_ccy: str
    lot_size: float | None
    sources: tuple[SourceCandidate, ...]


def _yahoo_source(provider_symbol: str, *, priority: int = 20) -> SourceCandidate:
    return SourceCandidate("yahoo", provider_symbol, priority, priority == 10)


def moex_candidates(limit: int, *, verify_tls: bool = True) -> list[InstrumentCandidate]:
    with httpx.Client(timeout=30.0, headers=UA, verify=verify_tls) as client:
        response = client.get(
            "https://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities.json",
            params={"iss.meta": "off", "iss.only": "securities,marketdata"},
        )
        response.raise_for_status()
        payload = response.json()

    securities = payload["securities"]
    columns = {name: index for index, name in enumerate(securities["columns"])}
    rows = {row[columns["SECID"]]: row for row in securities["data"]}

    market = payload["marketdata"]
    market_columns = {name: index for index, name in enumerate(market["columns"])}
    turnover_column = next(
        (
            market_columns[name]
            for name in ("VALTODAY", "VALTODAY_RUR", "VOLTODAY")
            if name in market_columns
        ),
        None,
    )
    turnover: dict[str, float] = {}
    for row in market["data"]:
        ticker = row[market_columns["SECID"]]
        value = row[turnover_column] if turnover_column is not None else None
        turnover[str(ticker)] = float(value) if isinstance(value, (int, float)) else 0.0

    ranked = sorted(
        (ticker for ticker in rows if ticker in turnover),
        key=lambda ticker: turnover[ticker],
        reverse=True,
    )[:limit]

    candidates: list[InstrumentCandidate] = []
    for ticker in ranked:
        row = rows[ticker]
        lot = row[columns.get("LOTSIZE", -1)] if "LOTSIZE" in columns else None
        candidates.append(
            InstrumentCandidate(
                symbol=f"MOEX:{ticker}",
                asset_class="ru_stocks",
                base_ccy="RUB",
                quote_ccy="RUB",
                lot_size=float(lot) if isinstance(lot, (int, float)) else None,
                sources=(
                    SourceCandidate("moex_iss", ticker, 10, True),
                    _yahoo_source(f"{ticker}.ME"),
                ),
            )
        )
    return candidates


def binance_candidates(limit: int) -> list[InstrumentCandidate]:
    with httpx.Client(timeout=30.0, headers=UA) as client:
        response = client.get("https://api.binance.com/api/v3/ticker/24hr")
        response.raise_for_status()
        tickers = response.json()

    usable = []
    for item in tickers:
        symbol = str(item["symbol"])
        if not symbol.endswith("USDT") or symbol.endswith(LEVERAGED_SUFFIXES):
            continue
        base = symbol[: -len("USDT")]
        if base in STABLE_BASES:
            continue
        usable.append((symbol, float(item["quoteVolume"])))
    usable.sort(key=lambda pair: pair[1], reverse=True)

    candidates: list[InstrumentCandidate] = []
    for symbol, _volume in usable[:limit]:
        base = symbol[: -len("USDT")]
        candidates.append(
            InstrumentCandidate(
                symbol=f"BINANCE:{symbol}",
                asset_class="crypto",
                base_ccy=base,
                quote_ccy="USDT",
                lot_size=None,
                sources=(
                    SourceCandidate("binance", symbol, 10, True),
                    _yahoo_source(f"{base}-USD"),
                ),
            )
        )
    return candidates


def yahoo_candidates(
    symbols: list[str], *, asset_class: str, fx: bool = False
) -> list[InstrumentCandidate]:
    candidates: list[InstrumentCandidate] = []
    with httpx.Client(timeout=20.0, headers=UA) as client:
        for symbol in symbols:
            try:
                response = client.get(
                    f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                    params={"range": "5d", "interval": "1d"},
                )
            except httpx.HTTPError:
                continue
            if response.status_code != 200:
                continue
            result = response.json().get("chart", {}).get("result")
            if not result:
                continue
            sources: tuple[SourceCandidate, ...]
            if fx:
                base, quote = symbol.replace("=X", "")[:3], symbol.replace("=X", "")[3:]
                sources = (
                    SourceCandidate("mt5", f"{base}{quote}", 10, True),
                    _yahoo_source(symbol),
                )
            else:
                base, quote = "USD", "USD"
                sources = (_yahoo_source(symbol, priority=10),)
            candidates.append(
                InstrumentCandidate(
                    symbol=f"YF:{symbol}",
                    asset_class=asset_class,
                    base_ccy=base,
                    quote_ccy=quote,
                    lot_size=1.0,
                    sources=sources,
                )
            )
    return candidates


def register(
    candidates: list[InstrumentCandidate],
    repository: InstrumentRepository,
    *,
    dry_run: bool = False,
) -> tuple[int, int]:
    created = 0
    sources = 0
    for candidate in candidates:
        if dry_run:
            created += 1
            sources += len(candidate.sources)
            continue
        instrument_id = repository.upsert_instrument(
            symbol=candidate.symbol,
            asset_class=candidate.asset_class,
            base_ccy=candidate.base_ccy,
            quote_ccy=candidate.quote_ccy,
            lot_size=candidate.lot_size,
            timezone="UTC",
        )
        for source in candidate.sources:
            repository.upsert_source(
                instrument_id=instrument_id,
                provider=source.provider,
                provider_symbol=source.provider_symbol,
                priority=source.priority,
                is_primary=source.is_primary,
                history_from=None,
                capabilities=CAPABILITIES[source.provider],
            )
            sources += 1
        created += 1
    return created, sources


def build_candidates(
    args: argparse.Namespace, *, moex_verify_tls: bool
) -> list[InstrumentCandidate]:
    candidates: list[InstrumentCandidate] = []
    if args.moex > 0:
        candidates.extend(moex_candidates(args.moex, verify_tls=moex_verify_tls))
    if args.binance > 0:
        candidates.extend(binance_candidates(args.binance))
    if args.us > 0:
        candidates.extend(yahoo_candidates(US_TICKERS[: args.us], asset_class="us_stocks"))
    if args.fx > 0:
        candidates.extend(yahoo_candidates(FX_PAIRS[: args.fx], asset_class="forex", fx=True))
    return candidates


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Register the M2 instrument universe.")
    parser.add_argument("--moex", type=int, default=60)
    parser.add_argument("--binance", type=int, default=35)
    parser.add_argument("--us", type=int, default=24)
    parser.add_argument("--fx", type=int, default=10)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    settings = Settings()
    candidates = build_candidates(args, moex_verify_tls=settings.moex_verify_tls)
    by_class: dict[str, int] = {}
    for candidate in candidates:
        by_class[candidate.asset_class] = by_class.get(candidate.asset_class, 0) + 1
    print(f"discovered {len(candidates)} instruments: {by_class}")

    if args.dry_run:
        for candidate in candidates[:10]:
            print(" ", candidate.symbol, [source.provider for source in candidate.sources])
        print("dry run: nothing written")
        return 0

    engine = create_db_engine(settings.database_path)
    try:
        apply_migrations(engine)
        repository = InstrumentRepository(engine)
        created, sources = register(candidates, repository)
        print(f"registered {created} instruments with {sources} sources")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
