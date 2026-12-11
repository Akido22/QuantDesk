from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import REPO_ROOT, Settings

SECRET = SecretStr("x" * 32)


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "secret_key": SECRET,
        "admin_email": "admin@quantdesk.test",
        "admin_password": SecretStr("admin-password"),
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_defaults_point_into_the_repo(tmp_path: Path) -> None:
    settings = make_settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    assert settings.database_path == tmp_path / "data" / "quantdesk.db"
    assert settings.database_url.startswith("sqlite+pysqlite:///")
    assert "\\" not in settings.database_url
    assert settings.huey_db_path == tmp_path / "data" / "huey.db"


def test_relative_paths_resolve_against_repo_root() -> None:
    settings = make_settings(data_dir="data", log_dir="logs")
    assert settings.data_dir == REPO_ROOT / "data"
    assert settings.log_dir == REPO_ROOT / "logs"


def test_explicit_db_path_wins(tmp_path: Path) -> None:
    settings = make_settings(db_path=tmp_path / "custom.db")
    assert settings.database_path == tmp_path / "custom.db"


def test_env_is_lowercased_and_trimmed() -> None:
    settings = make_settings(admin_email="  Admin@QuantDesk.TEST ")
    assert settings.admin_email == "admin@quantdesk.test"


def test_short_secret_key_is_rejected() -> None:
    with pytest.raises(ValidationError, match="QUANTDESK_SECRET_KEY"):
        make_settings(secret_key=SecretStr("too-short"))


def test_short_admin_password_is_rejected() -> None:
    with pytest.raises(ValidationError, match="QUANTDESK_ADMIN_PASSWORD"):
        make_settings(admin_password=SecretStr("short"))


@pytest.mark.parametrize("broken", ["no-at-sign", "@nolocal", "nolocal@"])
def test_invalid_admin_email_is_rejected(broken: str) -> None:
    with pytest.raises(ValidationError, match="QUANTDESK_ADMIN_EMAIL"):
        make_settings(admin_email=broken)


def test_cors_origins_are_split_and_trimmed() -> None:
    settings = make_settings(cors_origins="http://localhost:5173, http://127.0.0.1:5173 ,")
    assert settings.cors_origin_list == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_ensure_directories_creates_storage_layers(tmp_path: Path) -> None:
    settings = make_settings(data_dir=tmp_path / "data", log_dir=tmp_path / "logs")
    settings.ensure_directories()
    assert (tmp_path / "data" / "bronze").is_dir()
    assert (tmp_path / "data" / "silver").is_dir()
    assert (tmp_path / "logs").is_dir()


def test_secrets_are_not_rendered_in_repr() -> None:
    settings = make_settings()
    assert SECRET.get_secret_value() not in repr(settings)
    assert "admin-password" not in repr(settings)


def test_backup_defaults_are_safe() -> None:
    settings = make_settings()
    assert settings.backup_enabled is True
    assert settings.backup_interval_hours == 24
    assert settings.backup_keep == 7


@pytest.mark.parametrize("hours", [1, 12, 24])
def test_backup_interval_accepts_its_bounds(hours: int) -> None:
    settings = make_settings(backup_interval_hours=hours)
    assert settings.backup_interval_hours == hours


@pytest.mark.parametrize("hours", [0, 25, -1])
def test_backup_interval_rejects_out_of_bounds(hours: int) -> None:
    with pytest.raises(ValidationError, match="backup_interval_hours"):
        make_settings(backup_interval_hours=hours)


@pytest.mark.parametrize("keep", [1, 90])
def test_backup_keep_accepts_its_bounds(keep: int) -> None:
    settings = make_settings(backup_keep=keep)
    assert settings.backup_keep == keep


@pytest.mark.parametrize("keep", [0, 91])
def test_backup_keep_rejects_out_of_bounds(keep: int) -> None:
    with pytest.raises(ValidationError, match="backup_keep"):
        make_settings(backup_keep=keep)


def test_backup_can_be_disabled() -> None:
    settings = make_settings(backup_enabled=False)
    assert settings.backup_enabled is False
