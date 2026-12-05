"""Repository base class.

All SQL lives in this package; business logic must not build queries
(`backend/AGENTS.md`, SPEC §9.9). This keeps the future PostgreSQL move local.
"""

from __future__ import annotations

from sqlalchemy import Engine


class BaseRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @property
    def engine(self) -> Engine:
        return self._engine
