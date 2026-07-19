"""§6.3 POST /write/work_journal_event DB 集成测试（需要 PostgreSQL）。"""
from __future__ import annotations

from sqlalchemy import func, select

from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent

from .conftest import db_required

pytestmark = db_required


def _body(**overrides) -> dict:
    body = {
        "source_system": "console_tasks",
        "source_id": "console:task:42:event:1",
        "occurred_at": "2026-07-18T10:00:00+00:00",
        "evidence_cutoff_date": "2026-07-19T00:00:00+00:00",
        "event_type": "task_created",
        "raw_payload": '{"task_id": 42, "title": "fix flaky test"}',
        "raw_format": "json",
        "actor": "rose",
        "project": "console",
        "title": "task_created: fix flaky test",
        "refs": [
            {"type": "task", "id": "42"},
            {"type": "proposal", "id": "p-7"},
            {"type": "artifact", "href": "console://artifact/9"},
        ],
    }
    body.update(overrides)
    return body


class TestWorkJournalEventIngest:
    def test_valid_request_creates_three_layers(self, client, db_session, auth_headers):
        resp = client.post("/write/work_journal_event", json=_body(), headers=auth_headers)
        assert resp.status_code == 200
        ack = resp.json()
        assert ack["raw_evidence_status"] == "created"

        re = db_session.scalars(select(RawEvidence)).one()
        se = db_session.scalars(select(SourceEvent)).one()
        mi = db_session.scalars(select(MemoryItem)).one()
        assert re.source_type == "task_event"
        assert re.source_system == "console_tasks"
        assert se.kind == "work_journal_event"
        assert se.metadata_["event_type"] == "task_created"
        assert se.actor == "rose"
        assert se.project == "console"
        assert mi.memory_type == "work_journal"

    def test_refs_preserved_on_source_event_not_memory_item(
        self, client, db_session, auth_headers
    ):
        client.post("/write/work_journal_event", json=_body(), headers=auth_headers)
        se = db_session.scalars(select(SourceEvent)).one()
        mi = db_session.scalars(select(MemoryItem)).one()
        assert [ref["type"] for ref in se.refs] == ["task", "proposal", "artifact"]
        # §6.3：refs 默认不回填 memory_item
        assert "refs" not in mi.metadata_

    def test_missing_event_type_returns_422(self, client, auth_headers):
        body = _body()
        del body["event_type"]
        resp = client.post("/write/work_journal_event", json=body, headers=auth_headers)
        assert resp.status_code == 422
        assert any("event_type" in err["loc"] for err in resp.json()["detail"])

    def test_empty_event_type_returns_422(self, client, auth_headers):
        resp = client.post(
            "/write/work_journal_event", json=_body(event_type=""), headers=auth_headers
        )
        assert resp.status_code == 422

    def test_free_form_event_type_accepted(self, client, db_session, auth_headers):
        resp = client.post(
            "/write/work_journal_event",
            json=_body(event_type="artifact_referenced"),
            headers=auth_headers,
        )
        assert resp.status_code == 200
        se = db_session.scalars(select(SourceEvent)).one()
        assert se.metadata_["event_type"] == "artifact_referenced"

    def test_repeat_same_cutoff_is_idempotent(self, client, db_session, auth_headers):
        client.post("/write/work_journal_event", json=_body(), headers=auth_headers)
        resp = client.post("/write/work_journal_event", json=_body(), headers=auth_headers)
        ack = resp.json()
        assert ack["raw_evidence_status"] == "reused_same_cutoff"
        assert ack["source_event_status"] == "updated"
        assert db_session.scalar(func.count(RawEvidence.id)) == 1
        assert db_session.scalar(func.count(SourceEvent.id)) == 1
        assert db_session.scalar(func.count(MemoryItem.id)) == 1

    def test_topic_hint_written_on_insert(self, client, db_session, auth_headers):
        resp = client.post(
            "/write/work_journal_event",
            json=_body(topic_ids=["t-console"], project_ids=["console"]),
            headers=auth_headers,
        )
        assert resp.status_code == 200
        mi = db_session.scalars(select(MemoryItem)).one()
        assert mi.topic_ids == ["t-console"]
        assert mi.project_ids == ["console"]
