"""§6.2 POST /write/reading_signal DB 集成测试（需要 PostgreSQL）。"""
from __future__ import annotations

import base64

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent

from .conftest import db_required

pytestmark = db_required


def _body(**overrides) -> dict:
    body = {
        "source_system": "did",
        "source_id": "did:signal:1",
        "occurred_at": "2026-07-10T08:00:00+00:00",
        "evidence_cutoff_date": "2026-07-19T00:00:00+00:00",
        "signal_type": "read",
        "raw_payload": '{"url": "https://example.com/article"}',
        "raw_format": "json",
        "title": "read event",
        "summary": "user read an article",
        "refs": [{"type": "source_url", "href": "https://example.com/article"}],
    }
    body.update(overrides)
    return body


class TestReadingSignalIngest:
    def test_valid_request_creates_three_layers(self, client, db_session, auth_headers):
        resp = client.post("/write/reading_signal", json=_body(), headers=auth_headers)
        assert resp.status_code == 200
        ack = resp.json()
        assert ack["raw_evidence_status"] == "created"
        assert ack["source_event_status"] == "created"
        assert ack["memory_item_status"] == "created"
        assert set(ack) == {
            "raw_evidence_id", "source_event_id", "memory_item_id",
            "raw_evidence_status", "source_event_status", "memory_item_status",
        }

        re = db_session.scalars(select(RawEvidence)).one()
        se = db_session.scalars(select(SourceEvent)).one()
        mi = db_session.scalars(select(MemoryItem)).one()
        assert re.source_type == "did_event"
        assert re.source_system == "did"
        assert se.kind == "reading_signal"
        assert se.metadata_["signal_type"] == "read"
        assert se.refs == [{"type": "source_url", "href": "https://example.com/article"}]
        assert mi.memory_type == "reading_signal"
        assert mi.title == "read event"
        assert mi.raw_evidence_ids == [ack["raw_evidence_id"]]
        assert mi.source_event_ids == [ack["source_event_id"]]

    def test_repeat_same_cutoff_is_idempotent(self, client, db_session, auth_headers):
        client.post("/write/reading_signal", json=_body(), headers=auth_headers)
        resp = client.post("/write/reading_signal", json=_body(), headers=auth_headers)
        ack = resp.json()
        assert ack["raw_evidence_status"] == "reused_same_cutoff"
        assert ack["source_event_status"] == "updated"
        assert ack["memory_item_status"] == "updated"
        assert db_session.scalar(func.count(RawEvidence.id)) == 1
        assert db_session.scalar(func.count(SourceEvent.id)) == 1
        assert db_session.scalar(func.count(MemoryItem.id)) == 1

    def test_new_cutoff_accumulates_raw_evidence(self, client, db_session, auth_headers):
        client.post("/write/reading_signal", json=_body(), headers=auth_headers)
        resp = client.post(
            "/write/reading_signal",
            json=_body(evidence_cutoff_date="2026-07-20T00:00:00+00:00"),
            headers=auth_headers,
        )
        assert resp.json()["raw_evidence_status"] == "created"
        assert db_session.scalar(func.count(RawEvidence.id)) == 2
        se = db_session.scalars(select(SourceEvent)).one()
        assert len(se.raw_evidence_ids) == 2

    def test_missing_signal_type_returns_422(self, client, auth_headers):
        body = _body()
        del body["signal_type"]
        resp = client.post("/write/reading_signal", json=body, headers=auth_headers)
        assert resp.status_code == 422
        assert any("signal_type" in err["loc"] for err in resp.json()["detail"])

    def test_binary_ref_with_utf8_encoding_returns_422(self, client, auth_headers):
        resp = client.post(
            "/write/reading_signal",
            json=_body(raw_format="binary_ref", raw_payload_encoding="utf8"),
            headers=auth_headers,
        )
        assert resp.status_code == 422
        assert any(
            "binary_ref" in err["msg"] for err in resp.json()["detail"]
        )

    def test_invalid_privacy_class_returns_422(self, client, auth_headers):
        resp = client.post(
            "/write/reading_signal", json=_body(privacy_class="x"), headers=auth_headers
        )
        assert resp.status_code == 422
        errors = resp.json()["detail"]
        assert any(
            "privacy_class" in err["loc"] and err["type"] == "literal_error"
            for err in errors
        )

    def test_ai_conversation_source_system_rejected(self, client, auth_headers):
        # §8：importer 平台不得走写入端点；Literal 校验拦截为 422
        resp = client.post(
            "/write/reading_signal", json=_body(source_system="chatgpt"), headers=auth_headers
        )
        assert resp.status_code == 422
        assert any("source_system" in err["loc"] for err in resp.json()["detail"])

    def test_malformed_json_body_rejected(self, client, auth_headers):
        resp = client.post(
            "/write/reading_signal",
            content=b"{",
            headers={**auth_headers, "Content-Type": "application/json"},
        )
        # FastAPI 默认将 JSON 解析失败归入 422（json_invalid）；见 step-5 deviation
        assert resp.status_code == 422

    def test_body_over_limit_returns_413(self, client, auth_headers, monkeypatch):
        monkeypatch.setattr(settings, "write_max_body_bytes", 128)
        resp = client.post(
            "/write/reading_signal",
            json=_body(raw_payload="X" * 4096),
            headers=auth_headers,
        )
        assert resp.status_code == 413
        assert "exceeds" in resp.json()["detail"]

    def test_large_payload_goes_to_raw_ref(
        self, client, db_session, auth_headers, tmp_path
    ):
        import app.storage.raw_ref as rr_mod
        big = base64.b64encode(("X" * (70 * 1024)).encode()).decode()
        raw_ref_root = tmp_path / "raw_ref"

        original = rr_mod._default_root
        rr_mod._default_root = lambda: raw_ref_root
        try:
            resp = client.post(
                "/write/reading_signal",
                json=_body(raw_payload=big, raw_payload_encoding="base64", raw_format="text"),
                headers=auth_headers,
            )
        finally:
            rr_mod._default_root = original

        assert resp.status_code == 200
        re = db_session.scalars(select(RawEvidence)).one()
        assert re.raw_body is None
        assert re.raw_ref is not None
        assert (raw_ref_root / re.raw_ref).exists()
        assert re.raw_ref.startswith("did/")

    def test_invalid_base64_returns_422(self, client, auth_headers):
        resp = client.post(
            "/write/reading_signal",
            json=_body(raw_payload="!!!not-base64!!!", raw_payload_encoding="base64"),
            headers=auth_headers,
        )
        assert resp.status_code == 422
