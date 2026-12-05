"""Authentication services: admin bootstrap + credential check."""

from __future__ import annotations

import logging

from app.core.security import dummy_password_hash, hash_password, verify_password
from app.repositories.users import UserRecord, UserRepository

logger = logging.getLogger(__name__)

ADMIN_ROLE = "admin"


class AdminBootstrapService:
    """Keeps the single admin from `.env` in sync with the `users` table.

    `.env` is the source of truth until user management exists (M5): a changed
    `QUANTDESK_ADMIN_PASSWORD` is re-hashed on the next start.
    """

    def __init__(self, users: UserRepository) -> None:
        self._users = users

    def ensure_admin(self, *, email: str, password: str) -> UserRecord:
        existing = self._users.get_by_email(email)
        if existing is None:
            record = self._users.create(
                email=email, password_hash=hash_password(password), role=ADMIN_ROLE
            )
            logger.info("admin account provisioned", extra={"user_id": record.id})
            return record

        if not verify_password(existing.password_hash, password):
            self._users.update_password_hash(existing.id, hash_password(password))
            logger.info("admin password updated from environment", extra={"user_id": existing.id})

        if existing.role != ADMIN_ROLE or not existing.is_active:
            self._users.update_role_and_active(existing.id, role=ADMIN_ROLE, is_active=True)
            logger.info("admin account role/state repaired", extra={"user_id": existing.id})

        refreshed = self._users.get_by_id(existing.id)
        if refreshed is None:  # pragma: no cover - row cannot vanish inside one startup
            msg = f"admin user {existing.id} disappeared during bootstrap"
            raise RuntimeError(msg)
        return refreshed


class AuthService:
    def __init__(self, users: UserRepository) -> None:
        self._users = users

    def authenticate(self, *, email: str, password: str) -> UserRecord | None:
        """Return the user on success, `None` on any failure.

        Unknown e-mails still pay for one Argon2 verification, so the response
        time does not reveal whether an account exists.
        """
        user = self._users.get_by_email(email)
        if user is None:
            verify_password(dummy_password_hash(), password)
            return None
        if not verify_password(user.password_hash, password):
            return None
        if not user.is_active:
            return None
        return user
