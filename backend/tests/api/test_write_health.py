"""§6.4 GET /write/_health 探活测试（无需数据库、无需 token）。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import settings
from app.main import app


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


class TestWriteHealth:
    def test_token_not_configured_reports_disabled(self, client, monkeypatch):
        monkeypatch.setattr(settings, "write_token", None)
        monkeypatch.setattr(settings, "write_endpoints_enabled", True)
        assert client.get("/write/_health").json() == {"enabled": False}

    def test_kill_switch_reports_disabled(self, client, monkeypatch):
        monkeypatch.setattr(settings, "write_token", SecretStr("tok"))
        monkeypatch.setattr(settings, "write_endpoints_enabled", False)
        assert client.get("/write/_health").json() == {"enabled": False}

    def test_configured_and_enabled_reports_enabled(self, client, write_token):
        assert client.get("/write/_health").json() == {"enabled": True}

    def test_health_requires_no_token(self, client, write_token):
        # 不带 Authorization 头也应 200
        assert client.get("/write/_health").status_code == 200
