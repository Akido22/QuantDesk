"""HTTP request/response models. They define the OpenAPI contract (FR-13)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.repositories.users import UserRecord
from app.services.status import ComponentStatus, OverallState, StatusReport

__all__ = [
    "ComponentStatus",
    "HealthzResponse",
    "LoginRequest",
    "OverallState",
    "StatusReport",
    "TokenResponse",
    "UserPublic",
]


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320, examples=["admin@quantdesk.local"])
    password: str = Field(min_length=1, max_length=256, examples=["change-me"])


class UserPublic(BaseModel):
    id: int
    email: str
    role: Literal["viewer", "trader", "admin"]

    @classmethod
    def from_record(cls, record: UserRecord) -> UserPublic:
        role: Literal["viewer", "trader", "admin"]
        if record.role == "admin":
            role = "admin"
        elif record.role == "trader":
            role = "trader"
        else:
            role = "viewer"
        return cls(id=record.id, email=record.email, role=role)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Access token lifetime in seconds")
    user: UserPublic


class HealthzResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    env: str
