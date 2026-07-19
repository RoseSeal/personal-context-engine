"""§6.5 WRITE_CONTRACT.md 与端点实现的形态学一致性校验（无需数据库）。"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.main import app
from app.storage.raw_ref import TEXT_THRESHOLD_BYTES

CONTRACT_PATH = Path(__file__).resolve().parents[3] / "docs" / "WRITE_CONTRACT.md"


@pytest.fixture(scope="module")
def contract_text() -> str:
    return CONTRACT_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def openapi() -> dict:
    return app.openapi()


class TestEndpointsMatchContract:
    def test_documented_routes_exist(self, contract_text, openapi):
        documented = {
            ("post", "/write/reading_signal"),
            ("post", "/write/work_journal_event"),
            ("get", "/write/_health"),
        }
        for method, path in documented:
            assert f"/write/{path.rsplit('/', 1)[-1]}" in contract_text
            assert path in openapi["paths"], f"{path} missing from OpenAPI"
            assert method in openapi["paths"][path], f"{method} {path} missing"

    def test_documented_fields_exist_in_schema(self, openapi):
        schemas = openapi["components"]["schemas"]
        reading = schemas["ReadingSignalIngestRequest"]["properties"]
        journal = schemas["WorkJournalEventIngestRequest"]["properties"]
        common = {
            "source_system", "source_id", "occurred_at", "evidence_cutoff_date",
            "privacy_class", "consent_scope", "actor", "project", "metadata",
            "raw_payload", "raw_format", "raw_payload_encoding",
            "entities", "refs", "title", "summary", "content",
            "importance", "topic_ids", "project_ids",
        }
        assert common <= set(reading)
        assert common <= set(journal)
        assert "signal_type" in reading
        assert "event_type" in journal

        ack = schemas["IngestAck"]["properties"]
        assert set(ack) == {
            "raw_evidence_id", "source_event_id", "memory_item_id",
            "raw_evidence_status", "source_event_status", "memory_item_status",
        }


class TestContractInvariants:
    def test_text_threshold_locked_at_64kb(self, contract_text):
        assert TEXT_THRESHOLD_BYTES == 64 * 1024
        assert "64 KB" in contract_text
        # 契约声明锁定，不再是"待采样"
        assert "待起草" not in contract_text

    def test_producer_tiers(self, contract_text):
        active_section = contract_text.split("## 10.")[0]
        assert "DID" in active_section
        assert "Console Tasks" in active_section
        planned_section = contract_text.split("## 10.")[1].split("## 11.")[0]
        assert "Lazy Pet" in planned_section
        assert "ANHS" in planned_section

    def test_cors_still_get_only(self):
        # 防止 step-5 实施期误改 CORS（§4.6：写入端点对浏览器 fetch 不可达）
        cors = next(
            m for m in app.user_middleware
            if "CORSMiddleware" in str(m.cls)
        )
        assert cors.kwargs["allow_methods"] == ["GET"]

    def test_error_table_covers_all_documented_codes(self, contract_text):
        error_section = contract_text.split("## 8.")[1].split("## 9.")[0]
        for code in ("401", "403", "409", "413", "422", "503"):
            assert re.search(rf"\|\s*{code}\s*\|", error_section), (
                f"error code {code} missing from contract §8"
            )
