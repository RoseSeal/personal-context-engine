"""§6.1 写入端点 auth dependency 测试（三层检查，无需数据库）。"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import settings
from app.main import app

BODY = {
    "source_system": "did",
    "source_id": "sig-1",
    "raw_payload": "{}",
    "raw_format": "json",
    "signal_type": "read",
}


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture()
def remote_client() -> TestClient:
    """模拟非 loopback 来源的 client。"""
    return TestClient(app, client=("203.0.113.9", 4321))


class TestLocalOnly:
    def test_non_loopback_returns_403(self, remote_client, write_token):
        resp = remote_client.post(
            "/write/reading_signal",
            json=BODY,
            headers={"Authorization": f"Bearer {write_token}"},
        )
        assert resp.status_code == 403
        assert resp.json()["detail"] == "write endpoints are local-only"

    def test_health_allows_non_loopback(self, remote_client):
        resp = remote_client.get("/write/_health")
        assert resp.status_code == 200


class TestTokenNotConfigured:
    def test_missing_token_config_returns_503(self, client, monkeypatch):
        monkeypatch.setattr(settings, "write_token", None)
        resp = client.post("/write/reading_signal", json=BODY)
        assert resp.status_code == 503
        assert resp.json()["detail"] == (
            "write endpoints disabled: PCE_WRITE_TOKEN is not configured"
        )

    def test_kill_switch_returns_503(self, client, monkeypatch):
        monkeypatch.setattr(settings, "write_token", SecretStr("tok"))
        monkeypatch.setattr(settings, "write_endpoints_enabled", False)
        resp = client.post("/write/reading_signal", json=BODY)
        assert resp.status_code == 503


class TestTokenValidation:
    def test_missing_authorization_header_returns_401(self, client, write_token):
        resp = client.post("/write/reading_signal", json=BODY)
        assert resp.status_code == 401
        assert resp.json()["detail"] == "invalid or missing write token"

    def test_malformed_authorization_header_returns_401(self, client, write_token):
        resp = client.post(
            "/write/reading_signal", json=BODY,
            headers={"Authorization": write_token},  # 缺 "Bearer " 前缀
        )
        assert resp.status_code == 401

    def test_wrong_token_returns_401(self, client, write_token):
        resp = client.post(
            "/write/reading_signal", json=BODY,
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert resp.status_code == 401

    def test_comparison_uses_compare_digest(self, client, write_token):
        with patch("app.api.auth.secrets.compare_digest", return_value=False) as cd:
            resp = client.post(
                "/write/reading_signal", json=BODY,
                headers={"Authorization": f"Bearer {write_token}"},
            )
        assert resp.status_code == 401
        cd.assert_called_once()

    def test_correct_token_passes_auth(self, client, auth_headers):
        # body 缺 signal_type → 422：证明已通过 auth 进入 schema 校验
        incomplete = {k: v for k, v in BODY.items() if k != "signal_type"}
        resp = client.post("/write/reading_signal", json=incomplete, headers=auth_headers)
        assert resp.status_code == 422
