"""JWT authentication for the single admin account from `.env` (SPEC §13 M0)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import (
    AuditRepositoryDep,
    CurrentUser,
    SettingsDep,
    UserRepositoryDep,
    unauthorized,
)
from app.api.schemas import LoginRequest, TokenResponse, UserPublic
from app.core.security import create_access_token
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Exchange e-mail and password for an access token",
    responses={401: {"description": "Unknown e-mail, wrong password or disabled account"}},
)
def login(
    payload: LoginRequest,
    settings: SettingsDep,
    users: UserRepositoryDep,
    audit: AuditRepositoryDep,
) -> TokenResponse:
    user = AuthService(users).authenticate(email=payload.email, password=payload.password)
    if user is None:
        # Failed attempts are audited: brute-force detection lives in the audit log.
        audit.record(
            actor=payload.email.strip().lower(),
            action="auth.login.failed",
            entity="user",
        )
        raise unauthorized("invalid e-mail or password")

    token = create_access_token(settings=settings, subject=str(user.id), role=user.role)
    audit.record(
        actor=user.email,
        action="auth.login.succeeded",
        entity="user",
        entity_id=str(user.id),
    )
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_ttl_minutes * 60,
        user=UserPublic.from_record(user),
    )


@router.get(
    "/me",
    response_model=UserPublic,
    summary="Current user",
    responses={401: {"description": "Missing, invalid or expired token"}},
)
def me(user: CurrentUser) -> UserPublic:
    return UserPublic.from_record(user)
