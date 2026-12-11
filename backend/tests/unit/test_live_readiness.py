from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import Engine

from app.core.config import Settings
from app.repositories.audit import AuditRepository
from app.repositories.live import LiveRepository
from app.repositories.paper import PaperRepository
from app.services.live import LiveTradingService
from tests.unit.test_live_service import FakeBroker


@pytest.fixture()
def live_service(settings: Settings, engine: Engine) -> tuple[LiveTradingService, FakeBroker]:
    broker = FakeBroker()
    settings.live_trading_enabled = True
    service = LiveTradingService(
        broker=broker,
        settings=settings,
        limits=PaperRepository(engine),
        orders=LiveRepository(engine),
        audit=AuditRepository(engine),
    )
    return service, broker


def test_readiness_requires_recent_backup(
    live_service: tuple[LiveTradingService, FakeBroker], tmp_path: Path
) -> None:
    service, _broker = live_service
    service._backup_dir = tmp_path / "backups"
    result = service.readiness()
    assert "ready" in result
    assert any(check["id"] == "backup_recent" for check in result["checks"])
    assert "backup_recent" in result["blockers"]

    (tmp_path / "backups" / "20260101-000000").mkdir(parents=True)
    result = service.readiness()
    assert result["ready"] is True
    assert "backup_recent" not in result["blockers"]


class TbankFakeBroker(FakeBroker):
    name = "tbank"


def test_readiness_warns_on_tbank_production(
    live_service: tuple[LiveTradingService, FakeBroker], settings: Settings
) -> None:
    service, _broker = live_service
    service._broker = TbankFakeBroker()
    settings.tbank_sandbox = False

    result = service.readiness()

    assert result["environment"] == "production"
    assert "tbank_sandbox" in result["warnings"]
    assert "demo_environment" in result["warnings"]
    assert "tbank_sandbox" not in result["blockers"]
    detail = next(check["detail"] for check in result["checks"] if check["id"] == "tbank_sandbox")
    assert "QUANTDESK_TBANK_SANDBOX=false" in detail


def test_readiness_accepts_tbank_sandbox(
    live_service: tuple[LiveTradingService, FakeBroker], settings: Settings
) -> None:
    service, _broker = live_service
    service._broker = TbankFakeBroker()
    settings.tbank_sandbox = True

    result = service.readiness()

    assert result["environment"] == "sandbox"
    assert "tbank_sandbox" not in result["warnings"]
    assert "demo_environment" not in result["warnings"]
