"""FastAPI dependency wiring.

Services are created once in the application lifespan and stored on `app.state`;
dependencies only adapt them for request handlers.
"""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Engine

from app.core.config import Settings
from app.core.security import TokenError, decode_access_token
from app.data.providers.registry import ProviderRegistry
from app.repositories.audit import AuditRepository
from app.repositories.instruments import InstrumentRepository
from app.repositories.locks import LockRepository
from app.repositories.providers import ProviderRepository
from app.repositories.runs import RunRepository
from app.repositories.signals import SignalRepository
from app.repositories.strategies import StrategyRepository
from app.repositories.strategy_definition_signals import (
    StrategyDefinitionSignalRepository,
)
from app.repositories.strategy_definitions import StrategyDefinitionRepository
from app.repositories.users import UserRecord, UserRepository
from app.services.backtest import BacktestService
from app.services.hub import ConnectionManager
from app.services.live import LiveTradingService
from app.services.market_data import MarketDataService
from app.services.notifications import Notifier
from app.services.optimization import OptimizationService
from app.services.paper import PaperTradingService
from app.services.screener import ScreenerService
from app.services.status import StatusService
from app.services.strategy_definitions import StrategyDefinitionService

bearer_scheme = HTTPBearer(
    auto_error=False,
    description="JWT access token issued by POST /api/v1/auth/login",
)


def unauthorized(detail: str = "not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_engine(request: Request) -> Engine:
    return cast(Engine, request.app.state.engine)


def get_status_service(request: Request) -> StatusService:
    return cast(StatusService, request.app.state.status_service)


def get_hub(request: Request) -> ConnectionManager:
    return cast(ConnectionManager, request.app.state.hub)


def get_user_repository(engine: Annotated[Engine, Depends(get_engine)]) -> UserRepository:
    return UserRepository(engine)


def get_lock_repository(engine: Annotated[Engine, Depends(get_engine)]) -> LockRepository:
    return LockRepository(engine)


def get_audit_repository(engine: Annotated[Engine, Depends(get_engine)]) -> AuditRepository:
    return AuditRepository(engine)


def get_provider_repository(engine: Annotated[Engine, Depends(get_engine)]) -> ProviderRepository:
    return ProviderRepository(engine)


def get_instrument_repository(
    engine: Annotated[Engine, Depends(get_engine)],
) -> InstrumentRepository:
    return InstrumentRepository(engine)


def get_provider_registry(request: Request) -> ProviderRegistry:
    return cast(ProviderRegistry, request.app.state.provider_registry)


def get_market_service(request: Request) -> MarketDataService:
    return cast(MarketDataService, request.app.state.market_service)


def get_signal_repository(
    engine: Annotated[Engine, Depends(get_engine)],
) -> SignalRepository:
    return SignalRepository(engine)


def get_strategy_repository(
    engine: Annotated[Engine, Depends(get_engine)],
) -> StrategyRepository:
    return StrategyRepository(engine)


def get_strategy_definition_service(request: Request) -> StrategyDefinitionService:
    engine = cast(Engine, request.app.state.engine)
    return StrategyDefinitionService(
        definitions=StrategyDefinitionRepository(engine),
        instruments=InstrumentRepository(engine),
        market=cast(MarketDataService, request.app.state.market_service),
        providers=cast(ProviderRegistry, request.app.state.provider_registry),
        signals=StrategyDefinitionSignalRepository(engine),
        paper=cast(PaperTradingService, request.app.state.paper_service),
        live=cast(LiveTradingService, request.app.state.live_service),
    )


def get_screener_service(request: Request) -> ScreenerService:
    return cast(ScreenerService, request.app.state.screener_service)


def get_notifier(request: Request) -> Notifier:
    return cast(Notifier, request.app.state.notifier)


def get_run_repository(engine: Annotated[Engine, Depends(get_engine)]) -> RunRepository:
    return RunRepository(engine)


def get_backtest_service(request: Request) -> BacktestService:
    return cast(BacktestService, request.app.state.backtest_service)


def get_optimization_service(request: Request) -> OptimizationService:
    return cast(OptimizationService, request.app.state.optimization_service)


def get_paper_service(request: Request) -> PaperTradingService:
    return cast(PaperTradingService, request.app.state.paper_service)


def get_live_service(request: Request) -> LiveTradingService:
    return cast(LiveTradingService, request.app.state.live_service)


SettingsDep = Annotated[Settings, Depends(get_settings)]
EngineDep = Annotated[Engine, Depends(get_engine)]
StatusServiceDep = Annotated[StatusService, Depends(get_status_service)]
UserRepositoryDep = Annotated[UserRepository, Depends(get_user_repository)]
AuditRepositoryDep = Annotated[AuditRepository, Depends(get_audit_repository)]
ProviderRepositoryDep = Annotated[ProviderRepository, Depends(get_provider_repository)]
InstrumentRepositoryDep = Annotated[InstrumentRepository, Depends(get_instrument_repository)]
RegistryDep = Annotated[ProviderRegistry, Depends(get_provider_registry)]
MarketServiceDep = Annotated[MarketDataService, Depends(get_market_service)]
SignalRepositoryDep = Annotated[SignalRepository, Depends(get_signal_repository)]
StrategyRepositoryDep = Annotated[StrategyRepository, Depends(get_strategy_repository)]
ScreenerServiceDep = Annotated[ScreenerService, Depends(get_screener_service)]
NotifierDep = Annotated[Notifier, Depends(get_notifier)]
RunRepositoryDep = Annotated[RunRepository, Depends(get_run_repository)]
BacktestServiceDep = Annotated[BacktestService, Depends(get_backtest_service)]
OptimizationServiceDep = Annotated[OptimizationService, Depends(get_optimization_service)]
PaperServiceDep = Annotated[PaperTradingService, Depends(get_paper_service)]
LiveServiceDep = Annotated[LiveTradingService, Depends(get_live_service)]


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: SettingsDep,
    users: UserRepositoryDep,
) -> UserRecord:
    if credentials is None or not credentials.credentials:
        raise unauthorized("missing bearer token")
    try:
        claims = decode_access_token(credentials.credentials, settings=settings)
    except TokenError as exc:
        raise unauthorized(str(exc)) from exc

    subject = claims.get("sub")
    if not isinstance(subject, (str, int)):
        raise unauthorized("token has no subject")
    try:
        user_id = int(subject)
    except (TypeError, ValueError) as exc:
        raise unauthorized("token subject is not a user id") from exc

    user = users.get_by_id(user_id)
    if user is None or not user.is_active:
        raise unauthorized("user is missing or disabled")
    return user


CurrentUser = Annotated[UserRecord, Depends(get_current_user)]


def require_admin(user: CurrentUser) -> UserRecord:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="admin role required")
    return user


CurrentAdmin = Annotated[UserRecord, Depends(require_admin)]


def require_trader(user: CurrentUser) -> UserRecord:
    if user.role not in {"trader", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="trader or admin role required"
        )
    return user


CurrentTrader = Annotated[UserRecord, Depends(require_trader)]
