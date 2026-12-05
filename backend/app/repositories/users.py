"""Users. In M0 there is exactly one `admin`, provisioned from `.env`."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import RowMapping

from app.repositories.base import BaseRepository

_SELECT_USER = "SELECT id, email, role, is_active, password_hash FROM users"


@dataclass(frozen=True, slots=True)
class UserRecord:
    id: int
    email: str
    role: str
    is_active: bool
    password_hash: str


class UserRepository(BaseRepository):
    def get_by_email(self, email: str) -> UserRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    f"{_SELECT_USER} WHERE email = ?",
                    (email.strip().lower(),),
                )
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def get_by_id(self, user_id: int) -> UserRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(f"{_SELECT_USER} WHERE id = ?", (user_id,))
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def create(self, *, email: str, password_hash: str, role: str) -> UserRecord:
        normalized = email.strip().lower()
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO users (email, password_hash, role, is_active) VALUES (?, ?, ?, 1)",
                (normalized, password_hash, role),
            )
            row = (
                connection.exec_driver_sql(f"{_SELECT_USER} WHERE email = ?", (normalized,))
                .mappings()
                .one()
            )
        return _to_record(row)

    def update_password_hash(self, user_id: int, password_hash: str) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (password_hash, user_id),
            )

    def update_role_and_active(self, user_id: int, *, role: str, is_active: bool) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE users SET role = ?, is_active = ? WHERE id = ?",
                (role, int(is_active), user_id),
            )


def _to_record(row: RowMapping) -> UserRecord:
    return UserRecord(
        id=int(row["id"]),
        email=str(row["email"]),
        role=str(row["role"]),
        is_active=bool(row["is_active"]),
        password_hash=str(row["password_hash"]),
    )
