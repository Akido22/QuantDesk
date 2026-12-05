from __future__ import annotations

from sqlalchemy import Engine

from app.core.security import verify_password
from app.repositories.users import UserRepository
from app.services.auth import AdminBootstrapService, AuthService


def test_admin_is_created_once(engine: Engine) -> None:
    users = UserRepository(engine)
    bootstrap = AdminBootstrapService(users)

    first = bootstrap.ensure_admin(email="admin@quantdesk.test", password="first-password")
    second = bootstrap.ensure_admin(email="admin@quantdesk.test", password="first-password")

    assert first.id == second.id
    assert second.role == "admin"
    assert verify_password(second.password_hash, "first-password")


def test_changed_env_password_is_synced(engine: Engine) -> None:
    users = UserRepository(engine)
    bootstrap = AdminBootstrapService(users)

    bootstrap.ensure_admin(email="admin@quantdesk.test", password="first-password")
    updated = bootstrap.ensure_admin(email="admin@quantdesk.test", password="second-password")

    assert verify_password(updated.password_hash, "second-password")
    assert not verify_password(updated.password_hash, "first-password")


def test_demoted_or_disabled_admin_is_repaired(engine: Engine) -> None:
    users = UserRepository(engine)
    bootstrap = AdminBootstrapService(users)
    created = bootstrap.ensure_admin(email="admin@quantdesk.test", password="first-password")
    users.update_role_and_active(created.id, role="viewer", is_active=False)

    repaired = bootstrap.ensure_admin(email="admin@quantdesk.test", password="first-password")
    assert repaired.role == "admin"
    assert repaired.is_active is True


def test_authenticate_success(engine: Engine) -> None:
    users = UserRepository(engine)
    AdminBootstrapService(users).ensure_admin(
        email="admin@quantdesk.test", password="secret-password"
    )

    user = AuthService(users).authenticate(email="Admin@QuantDesk.TEST", password="secret-password")
    assert user is not None
    assert user.email == "admin@quantdesk.test"


def test_authenticate_rejects_wrong_password(engine: Engine) -> None:
    users = UserRepository(engine)
    AdminBootstrapService(users).ensure_admin(
        email="admin@quantdesk.test", password="secret-password"
    )
    assert AuthService(users).authenticate(email="admin@quantdesk.test", password="nope") is None


def test_authenticate_rejects_unknown_email(engine: Engine) -> None:
    users = UserRepository(engine)
    auth = AuthService(users)
    assert auth.authenticate(email="ghost@quantdesk.test", password="whatever") is None


def test_authenticate_rejects_disabled_user(engine: Engine) -> None:
    users = UserRepository(engine)
    created = AdminBootstrapService(users).ensure_admin(
        email="admin@quantdesk.test", password="secret-password"
    )
    users.update_role_and_active(created.id, role="admin", is_active=False)
    assert (
        AuthService(users).authenticate(email="admin@quantdesk.test", password="secret-password")
        is None
    )
