"""Application factory.

Start it with a factory so importing this module never requires a configured
environment (tests and CI import it with their own settings):

    uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress

from brokers.bybit import BybitBroker, BybitCredentials
from brokers.bybit_ws import BybitPrivateStream, BybitStreamCredentials
from brokers.tbank import TbankBroker, TbankCredentials
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from app.api.router import api_router
from app.api.routes import health, ws
from app.core.clock import utc_now
from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.metrics import registry, timer
from app.data.db import create_db_engine
from app.data.duckdb_query import BarQueryEngine
from app.data.migrations import apply_migrations
from app.data.parquet_store import ParquetStore
from app.data.providers.base import ProviderError
from app.data.providers.registry import ProviderRegistry
from app.repositories.audit import AuditRepository
from app.repositories.ingest_runs import IngestRunRepository
from app.repositories.instruments import InstrumentRepository
from app.repositories.live import LiveRepository
from app.repositories.locks import LockRepository
from app.repositories.paper import PaperRepository
from app.repositories.runs import RunRepository
from app.repositories.signals import SignalRepository
from app.repositories.strategies import StrategyRepository
from app.repositories.users import UserRepository
from app.services.auth import AdminBootstrapService
from app.services.backtest import BacktestRequestError, BacktestRunNotFoundError, BacktestService
from app.services.hub import ConnectionManager, status_broadcaster
from app.services.live import (
    LiveArmError,
    LiveRiskBlockedError,
    LiveTradingDisabledError,
    LiveTradingError,
    LiveTradingService,
)
from app.services.market_data import (
    IngestionFailedError,
    InstrumentNotFoundError,
    MarketDataService,
    TimeframeNotSupportedError,
)
from app.services.notifications import build_notifier
from app.services.optimization import (
    OptimizationNotFoundError,
    OptimizationRequestError,
)
from app.services.optimization_factory import build_optimization_service
from app.services.paper import (
    PaperRiskBlockedError,
    PaperTradingError,
    PaperTradingService,
)
from app.services.realtime import (
    BybitMarketStream,
    Mt5MarketStream,
    RealtimeMarketStream,
)
from app.services.screener import ScreenerService, UnknownStrategyError
from app.services.status import StatusService
from engine.execution import ExecutionBroker
from sdk.indicators import IndicatorError

logger = logging.getLogger(__name__)

DESCRIPTION = """
Self-hosted платформа алготрейдинга: данные → сигналы → бэктест → paper → live.

Этап M3: бэктест. Данные (MOEX ISS, Yahoo, Binance, MT5-мост), bronze/silver, DuckDB,
14 индикаторов, пять стратегий, скринер и журнал сигналов, event-driven бэктест с
издержками, эквити, сделками, историей прогонов и сравнением.

Live-торговля отсутствует и не может быть включена: `live_trading_enabled=false`.
"""

OPENAPI_TAGS = [
    {"name": "system", "description": "Проверки живости, готовности и статус процессов."},
    {"name": "auth", "description": "JWT-аутентификация единственного администратора."},
    {
        "name": "market",
        "description": "Провайдеры, инструменты, глубина истории, бары и загрузка данных.",
    },
    {
        "name": "signals",
        "description": "Стратегии, скринер, журнал сигналов и каналы уведомлений.",
    },
    {
        "name": "backtests",
        "description": "Event-driven бэктест: запуск, отчёт, история, сравнение, CSV.",
    },
]


def _error_response(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": message})


def _handle_instrument_not_found(_request: Request, exc: Exception) -> Response:
    return _error_response(status.HTTP_404_NOT_FOUND, str(exc))


def _handle_not_found(_request: Request, exc: Exception) -> Response:
    return _error_response(status.HTTP_404_NOT_FOUND, str(exc))


def _handle_forbidden(_request: Request, exc: Exception) -> Response:
    return _error_response(status.HTTP_403_FORBIDDEN, str(exc))


def _handle_live_risk_blocked(_request: Request, exc: Exception) -> Response:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "detail": "risk limit blocked the live order",
            "reasons": list(getattr(exc, "reasons", ())),
        },
    )


def _handle_risk_blocked(_request: Request, exc: Exception) -> Response:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "detail": "risk limit blocked the order",
            "order_id": getattr(exc, "order_id", None),
            "reasons": list(getattr(exc, "reasons", ())),
        },
    )


def _handle_unsupported(_request: Request, exc: Exception) -> Response:
    return _error_response(status.HTTP_400_BAD_REQUEST, str(exc))


def _handle_provider_failure(_request: Request, exc: Exception) -> Response:
    return _error_response(status.HTTP_502_BAD_GATEWAY, str(exc))


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings if settings is not None else Settings()
    configure_logging(resolved)
    resolved.ensure_directories()
    os.environ["QUANTDESK_DATA_DIR"] = str(resolved.data_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_db_engine(resolved.database_path)
        applied = apply_migrations(engine)
        if applied:
            logger.info("migrations applied", extra={"versions": applied})

        admin = AdminBootstrapService(UserRepository(engine)).ensure_admin(
            email=resolved.admin_email,
            password=resolved.admin_password.get_secret_value(),
        )
        logger.info("admin ready", extra={"user_id": admin.id, "email": admin.email})

        status_service = StatusService(
            settings=resolved,
            locks=LockRepository(engine),
            started_at=utc_now(),
        )
        hub = ConnectionManager()
        stop_event = asyncio.Event()
        broadcaster = asyncio.create_task(
            status_broadcaster(
                hub,
                status_service,
                interval_seconds=resolved.status_broadcast_seconds,
                stop_event=stop_event,
            ),
            name="status-broadcaster",
        )

        # -- market data (M1) ------------------------------------------------
        if not resolved.moex_verify_tls:
            logger.warning(
                "MOEX TLS verification is disabled (QUANTDESK_MOEX_VERIFY_TLS=false);"
                " use it for local diagnostics only"
            )
        store = ParquetStore(resolved.data_dir)
        bar_engine = BarQueryEngine(store)
        provider_registry = ProviderRegistry(resolved)
        market_service = MarketDataService(
            store=store,
            bar_engine=bar_engine,
            registry=provider_registry,
            instruments=InstrumentRepository(engine),
            ingest_runs=IngestRunRepository(engine),
            default_days=resolved.ingest_default_days,
            max_bars=resolved.max_bars_per_request,
        )
        realtime_tasks: list[asyncio.Task[None]] = []
        if resolved.realtime_enabled and resolved.env != "test":
            stream_class = (
                BybitMarketStream if resolved.realtime_provider == "bybit" else RealtimeMarketStream
            )
            realtime_tasks.append(
                asyncio.create_task(
                    stream_class(
                        store=store,
                        instruments=InstrumentRepository(engine),
                        hub=hub,
                    ).run(stop_event),
                    name="realtime-crypto",
                )
            )
        if resolved.mt5_realtime_enabled and resolved.env != "test":
            realtime_tasks.append(
                asyncio.create_task(
                    Mt5MarketStream(
                        store=store,
                        instruments=InstrumentRepository(engine),
                        hub=hub,
                        bridge_url=resolved.mt5_bridge_url,
                        interval_seconds=resolved.mt5_realtime_seconds,
                    ).run(stop_event),
                    name="realtime-mt5",
                )
            )
        notifier = build_notifier(resolved)
        screener_service = ScreenerService(
            bar_engine=bar_engine,
            instruments=InstrumentRepository(engine),
            strategies=StrategyRepository(engine),
            signals=SignalRepository(engine),
            notifier=notifier,
            cooldown_hours=resolved.screener_cooldown_hours,
            signal_ttl_hours=resolved.screener_signal_ttl_hours,
            max_bars=resolved.screener_max_bars,
        )
        enqueue = None
        if resolved.env != "test":
            from app.services.optimization_queue import run_optimization_job

            enqueue = run_optimization_job
        optimization_service = build_optimization_service(resolved, engine, enqueue=enqueue)
        live_broker: ExecutionBroker | None = None
        if resolved.live_broker == "mt5":
            from brokers.mt5 import Mt5Broker, Mt5Credentials

            live_broker = Mt5Broker(
                Mt5Credentials(
                    base_url=resolved.mt5_bridge_url,
                    symbol_prefix=resolved.mt5_symbol_prefix,
                    symbol_suffix=resolved.mt5_symbol_suffix,
                    contract_size=resolved.mt5_contract_size,
                )
            )
        elif resolved.live_broker == "tbank" and resolved.tbank_token is not None:
            live_broker = TbankBroker(
                TbankCredentials(
                    token=resolved.tbank_token.get_secret_value(),
                    sandbox=resolved.tbank_sandbox,
                    verify_tls=resolved.tbank_verify_tls,
                    timeout=resolved.tbank_timeout_seconds,
                    account_id=resolved.tbank_account_id,
                )
            )
        elif resolved.bybit_api_key is not None and resolved.bybit_api_secret is not None:
            live_broker = BybitBroker(
                BybitCredentials(
                    api_key=resolved.bybit_api_key.get_secret_value(),
                    api_secret=resolved.bybit_api_secret.get_secret_value(),
                    testnet=resolved.bybit_testnet,
                    recv_window_ms=resolved.bybit_recv_window_ms,
                ),
                category=resolved.bybit_category,
                timeout=resolved.bybit_timeout_seconds,
            )
        live_stream = None
        if resolved.bybit_api_key is not None and resolved.bybit_api_secret is not None:
            live_stream = BybitPrivateStream(
                BybitStreamCredentials(
                    api_key=resolved.bybit_api_key.get_secret_value(),
                    api_secret=resolved.bybit_api_secret.get_secret_value(),
                    testnet=resolved.bybit_testnet,
                )
            )
        live_service = LiveTradingService(
            broker=live_broker,
            settings=resolved,
            limits=PaperRepository(engine),
            orders=LiveRepository(engine),
            audit=AuditRepository(engine),
            stream=live_stream,
            backup_dir=resolved.data_dir.parent / "backups",
        )
        paper_service = PaperTradingService(
            store=store,
            bars=bar_engine,
            paper=PaperRepository(engine),
            instruments=InstrumentRepository(engine),
            audit=AuditRepository(engine),
            commission_bps=resolved.paper_commission_bps,
            allow_shorts=resolved.paper_allow_shorts,
        )
        backtest_service = BacktestService(
            store=store,
            engine=engine,
            runs=RunRepository(engine),
            strategies=StrategyRepository(engine),
            instruments=InstrumentRepository(engine),
            report_dir=resolved.data_dir / "reports",
        )

        app.state.engine = engine
        app.state.status_service = status_service
        app.state.hub = hub
        app.state.bar_engine = bar_engine
        app.state.provider_registry = provider_registry
        app.state.market_service = market_service
        app.state.notifier = notifier
        app.state.screener_service = screener_service
        app.state.backtest_service = backtest_service
        app.state.optimization_service = optimization_service
        app.state.paper_service = paper_service
        app.state.live_service = live_service
        logger.info(
            "application started",
            extra={"env": resolved.env, "db": resolved.database_path.name},
        )
        logger.info(
            "notification channel ready",
            extra={"channel": notifier.primary_channel, "channels": notifier.channel_names},
        )
        try:
            yield
        finally:
            stop_event.set()
            broadcaster.cancel()
            for task in realtime_tasks:
                task.cancel()
            with suppress(asyncio.CancelledError):
                await broadcaster
            for task in realtime_tasks:
                with suppress(asyncio.CancelledError):
                    await task
            notifier.close()
            bar_engine.close()
            provider_registry.close()
            engine.dispose()
            logger.info("application stopped")

    app = FastAPI(
        title=resolved.app_name,
        version=resolved.version,
        description=DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    app.state.settings = resolved

    app.add_exception_handler(InstrumentNotFoundError, _handle_instrument_not_found)
    app.add_exception_handler(TimeframeNotSupportedError, _handle_unsupported)
    app.add_exception_handler(IndicatorError, _handle_unsupported)
    app.add_exception_handler(UnknownStrategyError, _handle_unsupported)
    app.add_exception_handler(BacktestRequestError, _handle_unsupported)
    app.add_exception_handler(BacktestRunNotFoundError, _handle_not_found)
    app.add_exception_handler(OptimizationRequestError, _handle_unsupported)
    app.add_exception_handler(OptimizationNotFoundError, _handle_not_found)
    app.add_exception_handler(PaperTradingError, _handle_unsupported)
    app.add_exception_handler(PaperRiskBlockedError, _handle_risk_blocked)
    app.add_exception_handler(LiveTradingDisabledError, _handle_forbidden)
    app.add_exception_handler(LiveArmError, _handle_unsupported)
    app.add_exception_handler(LiveRiskBlockedError, _handle_live_risk_blocked)
    app.add_exception_handler(LiveTradingError, _handle_unsupported)
    app.add_exception_handler(IngestionFailedError, _handle_provider_failure)
    app.add_exception_handler(ProviderError, _handle_provider_failure)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def metrics_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = timer()
        response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", None) or request.url.path
        registry.observe(
            method=request.method,
            path=path,
            status=response.status_code,
            seconds=timer() - started,
        )
        return response

    @app.get("/metrics", tags=["system"], include_in_schema=False)
    def metrics() -> Response:
        return Response(content=registry.render(), media_type="text/plain; version=0.0.4")

    @app.get("/", tags=["system"], summary="Service fingerprint")
    def root() -> dict[str, str]:
        return {
            "name": resolved.app_name,
            "version": resolved.version,
            "environment": resolved.env,
            "docs": "/docs",
            "openapi": "/openapi.json",
            "health": "/healthz",
        }

    app.include_router(health.router)
    app.include_router(api_router)
    app.include_router(ws.router)
    return app
