"""Shared fixtures. Every test gets an isolated data/log directory and a fresh DB."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine

from app.core.config import Settings
from app.data.db import create_db_engine
from app.data.duckdb_query import BarQueryEngine
from app.data.migrations import apply_migrations
from app.data.parquet_store import ParquetStore
from app.main import create_app
from app.repositories.users import UserRepository
from tests.support import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD, TEST_SECRET_KEY, login


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        secret_key=SecretStr(TEST_SECRET_KEY),
        admin_email=TEST_ADMIN_EMAIL,
        admin_password=SecretStr(TEST_ADMIN_PASSWORD),
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        access_token_ttl_minutes=60,
        worker_heartbeat_ttl_seconds=30,
        status_broadcast_seconds=0.5,
    )


@pytest.fixture()
def engine(settings: Settings) -> Iterator[Engine]:
    settings.ensure_directories()
    db_engine = create_db_engine(settings.database_path)
    apply_migrations(db_engine)
    try:
        yield db_engine
    finally:
        db_engine.dispose()


@pytest.fixture()
def users(engine: Engine) -> UserRepository:
    return UserRepository(engine)


@pytest.fixture()
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth_headers(client: TestClient) -> dict[str, str]:
    return login(client)


@pytest.fixture()
def store(settings: Settings) -> ParquetStore:
    settings.ensure_directories()
    return ParquetStore(settings.data_dir)


@pytest.fixture()
def bar_engine(store: ParquetStore) -> Iterator[BarQueryEngine]:
    query_engine = BarQueryEngine(store)
    try:
        yield query_engine
    finally:
        query_engine.close()
