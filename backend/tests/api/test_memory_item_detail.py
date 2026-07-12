"""GET /memory/items/{id} 集成测试。"""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import (
    db_required,
    make_memory_item,
    make_raw_evidence,
    make_source_event,
)

pytestmark = db_required


def test_not_found(client: TestClient) -> None:
    resp = client.get("/memory/items/does-not-exist")
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Memory item not found"}


def test_detail_full_fields_and_metadata(
    client: TestClient, db_session: Session
) -> None:
    t_occ = datetime(2024, 4, 1, 12, 0, tzinfo=UTC)
    make_raw_evidence(
        db_session,
        id="re-1",
        privacy_class="personal",
        source_id="re1",
        raw_body='{"x": 1}',
        raw_format="json",
        size_bytes=8,
    )
    make_raw_evidence(
        db_session,
        id="re-2",
        privacy_class="public",
        source_id="re2",
        raw_body="hello",
    )
    make_raw_evidence(
        db_session,
        id="re-ref",
        privacy_class="personal",
        source_id="reref",
        raw_body=None,
        raw_ref="s3://bucket/path.bin",
        is_reference_only=True,
        raw_format="binary_ref",
        size_bytes=100,
    )
    # 数组序与时间序故意相反
    t_late = datetime(2024, 4, 3, 12, 0, tzinfo=UTC)
    t_early = datetime(2024, 4, 1, 12, 0, tzinfo=UTC)
    make_source_event(
        db_session,
        id="se-late",
        source_id="sl",
        occurred_at=t_late,
        raw_evidence_ids=["re-2"],
        summary="late event",
        refs=[{"k": "v"}],
    )
    make_source_event(
        db_session,
        id="se-early",
        source_id="se",
        occurred_at=t_early,
        raw_evidence_ids=["re-1"],
        summary="early event",
    )
    make_source_event(
        db_session,
        id="se-null",
        source_id="sn",
        occurred_at=None,
        raw_evidence_ids=[],
        summary="null time",
    )
    make_memory_item(
        db_session,
        id="mi-detail",
        memory_type="conversation",
        source_system="chatgpt",
        source_id="mid",
        title="Detail Title",
        content="full content",
        summary="short summary",
        topic_ids=["t1"],
        project_ids=["p1"],
        importance=0.8,
        privacy_class="personal",
        raw_evidence_ids=["re-1", "re-ref"],
        # 故意：late 在前、early 在中、null 在后（与时间序相反）
        source_event_ids=["se-late", "se-early", "se-null"],
        occurred_at=t_occ,
        metadata={"custom": "value", "n": 1},
    )
    db_session.commit()

    resp = client.get("/memory/items/mi-detail")
    assert resp.status_code == 200
    body = resp.json()

    assert body["id"] == "mi-detail"
    assert body["memory_type"] == "conversation"
    assert body["source_system"] == "chatgpt"
    assert body["source_id"] == "mid"
    assert body["title"] == "Detail Title"
    assert body["content"] == "full content"
    assert body["summary"] == "short summary"
    assert body["topic_ids"] == ["t1"]
    assert body["project_ids"] == ["p1"]
    assert body["importance"] == 0.8
    assert body["privacy_class"] == "personal"
    assert body["metadata"] == {"custom": "value", "n": 1}
    assert "created_at" in body
    assert "updated_at" in body

    # events 按 source_event_ids 数组原序
    event_ids = [e["id"] for e in body["events"]]
    assert event_ids == ["se-late", "se-early", "se-null"]
    assert body["events"][0]["summary"] == "late event"
    assert body["events"][0]["refs"] == [{"k": "v"}]
    assert body["events"][0]["raw_evidence_ids"] == ["re-2"]

    # evidence 并集去重，id ASC，无 raw_body
    evidence_ids = [e["id"] for e in body["evidence"]]
    assert evidence_ids == ["re-1", "re-2", "re-ref"]
    for ev in body["evidence"]:
        assert "raw_body" not in ev
    ref_ev = next(e for e in body["evidence"] if e["id"] == "re-ref")
    assert ref_ev["is_reference_only"] is True
    assert ref_ev["raw_ref"] == "s3://bucket/path.bin"
    assert ref_ev["raw_format"] == "binary_ref"


def test_events_order_not_by_time(
    client: TestClient, db_session: Session
) -> None:
    t1 = datetime(2024, 1, 1, tzinfo=UTC)
    t2 = datetime(2024, 1, 2, tzinfo=UTC)
    t3 = datetime(2024, 1, 3, tzinfo=UTC)
    make_source_event(
        db_session, id="se-1", source_id="1", occurred_at=t1
    )
    make_source_event(
        db_session, id="se-2", source_id="2", occurred_at=t2
    )
    make_source_event(
        db_session, id="se-3", source_id="3", occurred_at=t3
    )
    # 数组序：3, 1, 2（与时间升序相反）
    make_memory_item(
        db_session,
        id="mi-ord",
        source_event_ids=["se-3", "se-1", "se-2"],
        source_id="ord",
    )
    db_session.commit()

    resp = client.get("/memory/items/mi-ord")
    assert [e["id"] for e in resp.json()["events"]] == ["se-3", "se-1", "se-2"]


def test_missing_event_ids_skipped(
    client: TestClient, db_session: Session
) -> None:
    make_source_event(db_session, id="se-exist", source_id="e")
    make_memory_item(
        db_session,
        id="mi-skip",
        source_event_ids=["se-missing", "se-exist"],
        source_id="sk",
    )
    db_session.commit()

    resp = client.get("/memory/items/mi-skip")
    assert resp.status_code == 200
    assert [e["id"] for e in resp.json()["events"]] == ["se-exist"]
