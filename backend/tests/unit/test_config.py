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
