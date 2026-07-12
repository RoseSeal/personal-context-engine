"""GET /memory/timeline 集成测试。"""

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


def test_empty_timeline(client: TestClient) -> None:
    resp = client.get("/memory/timeline")
    assert resp.status_code == 200
    body = resp.json()
    assert body["events"] == []
    assert body["total"] == 0
    assert body["limit"] == 20
    assert body["offset"] == 0


def test_default_sort_occurred_at_desc_nulls_last(
    client: TestClient, db_session: Session
) -> None:
    t0 = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)
    t1 = datetime(2024, 1, 2, 12, 0, tzinfo=UTC)
    cap_early = datetime(2024, 1, 1, 10, 0, tzinfo=UTC)
    cap_late = datetime(2024, 1, 1, 14, 0, tzinfo=UTC)

    make_source_event(
        db_session, id="se-null-early", occurred_at=None, captured_at=cap_early
    )
    make_source_event(
        db_session, id="se-null-late", occurred_at=None, captured_at=cap_late
    )
    make_source_event(db_session, id="se-old", occurred_at=t0, captured_at=cap_early)
    make_source_event(db_session, id="se-new", occurred_at=t1, captured_at=cap_early)
    db_session.commit()

    resp = client.get("/memory/timeline")
    assert resp.status_code == 200
    ids = [e["source_event_id"] for e in resp.json()["events"]]
    # occurred_at DESC NULLS LAST；null 内部 captured_at DESC
    assert ids == ["se-new", "se-old", "se-null-late", "se-null-early"]


def test_filter_source_system(client: TestClient, db_session: Session) -> None:
    make_source_event(
        db_session, id="se-a", source_system="chatgpt", source_id="a"
    )
    make_source_event(
        db_session, id="se-b", source_system="claude", source_id="b"
    )
    db_session.commit()

    resp = client.get("/memory/timeline", params={"source_system": "claude"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["events"][0]["source_event_id"] == "se-b"


def test_filter_kind(client: TestClient, db_session: Session) -> None:
    make_source_event(
        db_session, id="se-a", kind="conversation_turn", source_id="a"
    )
    make_source_event(
        db_session, id="se-b", kind="gemini_activity", source_id="b"
    )
    db_session.commit()

    resp = client.get("/memory/timeline", params={"kind": "gemini_activity"})
    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    assert resp.json()["events"][0]["source_event_id"] == "se-b"


def test_filter_project(client: TestClient, db_session: Session) -> None:
    make_source_event(db_session, id="se-a", project="pce", source_id="a")
    make_source_event(db_session, id="se-b", project="other", source_id="b")
    db_session.commit()

    resp = client.get("/memory/timeline", params={"project": "pce"})
    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    assert resp.json()["events"][0]["source_event_id"] == "se-a"


def test_filter_privacy_class_derived(
    client: TestClient, db_session: Session
) -> None:
    make_raw_evidence(
        db_session, id="re-public", privacy_class="public", source_id="rp"
    )
    make_raw_evidence(
        db_session, id="re-secret", privacy_class="secret", source_id="rs"
    )
    make_source_event(
        db_session,
        id="se-public",
        raw_evidence_ids=["re-public"],
        source_id="sp",
    )
    make_source_event(
        db_session,
        id="se-secret",
        raw_evidence_ids=["re-secret"],
        source_id="ss",
    )
    make_source_event(
        db_session, id="se-empty", raw_evidence_ids=[], source_id="se"
    )
    db_session.commit()

    resp = client.get("/memory/timeline", params={"privacy_class": "secret"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["events"][0]["source_event_id"] == "se-secret"
    assert body["events"][0]["privacy_class"] == "secret"

    # 空 raw_evidence_ids 派生 NULL，任何 privacy_class 过滤都不命中
    resp2 = client.get("/memory/timeline", params={"privacy_class": "public"})
    ids = {e["source_event_id"] for e in resp2.json()["events"]}
    assert "se-empty" not in ids


def test_privacy_class_max_strictness(
    client: TestClient, db_session: Session
) -> None:
    make_raw_evidence(
        db_session, id="re-personal", privacy_class="personal", source_id="rp"
    )
    make_raw_evidence(
        db_session, id="re-sensitive", privacy_class="sensitive", source_id="rs"
    )
    make_source_event(
        db_session,
        id="se-mixed",
        raw_evidence_ids=["re-personal", "re-sensitive"],
        source_id="sm",
    )
    db_session.commit()

    resp = client.get("/memory/timeline")
    assert resp.status_code == 200
    assert resp.json()["events"][0]["privacy_class"] == "sensitive"

    resp2 = client.get("/memory/timeline", params={"privacy_class": "sensitive"})
    assert resp2.json()["total"] == 1
    resp3 = client.get("/memory/timeline", params={"privacy_class": "personal"})
    assert resp3.json()["total"] == 0


def test_time_filter_excludes_null_occurred_at(
    client: TestClient, db_session: Session
) -> None:
    t_mid = datetime(2024, 6, 15, 12, 0, tzinfo=UTC)
    t_early = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)
    make_source_event(
        db_session, id="se-null", occurred_at=None, source_id="n"
    )
    make_source_event(
        db_session, id="se-in", occurred_at=t_mid, source_id="i"
    )
    make_source_event(
        db_session, id="se-out", occurred_at=t_early, source_id="o"
    )
    db_session.commit()

    resp = client.get(
        "/memory/timeline",
        params={
            "occurred_from": "2024-06-01T00:00:00Z",
            "occurred_to": "2024-06-30T23:59:59Z",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["events"][0]["source_event_id"] == "se-in"


def test_memory_item_id_lookup(
    client: TestClient, db_session: Session
) -> None:
    make_source_event(db_session, id="se-owned", source_id="o")
    make_source_event(db_session, id="se-orphan", source_id="r")
    make_source_event(db_session, id="se-shared", source_id="s")
    # 两条 MemoryItem 同时聚合 se-shared，id 更小者优先
    make_memory_item(
        db_session,
        id="mi-b",
        source_event_ids=["se-shared"],
        source_id="mb",
    )
    make_memory_item(
        db_session,
        id="mi-a",
        source_event_ids=["se-shared", "se-owned"],
        source_id="ma",
    )
    db_session.commit()

    resp = client.get("/memory/timeline")
    assert resp.status_code == 200
    by_id = {e["source_event_id"]: e for e in resp.json()["events"]}
    assert by_id["se-orphan"]["memory_item_id"] is None
    assert by_id["se-owned"]["memory_item_id"] == "mi-a"
    assert by_id["se-shared"]["memory_item_id"] == "mi-a"  # 最小 id


def test_pagination_stability(client: TestClient, db_session: Session) -> None:
    same_time = datetime(2024, 3, 1, 12, 0, tzinfo=UTC)
    cap = datetime(2024, 3, 1, 10, 0, tzinfo=UTC)
    for i in range(5):
        make_source_event(
            db_session,
            id=f"se-{i}",
            source_id=f"s{i}",
            occurred_at=same_time,
            captured_at=cap,
        )
    db_session.commit()

    page1 = client.get("/memory/timeline", params={"limit": 2, "offset": 0}).json()
    page2 = client.get("/memory/timeline", params={"limit": 2, "offset": 2}).json()
    page3 = client.get("/memory/timeline", params={"limit": 2, "offset": 4}).json()

    all_ids = (
        [e["source_event_id"] for e in page1["events"]]
        + [e["source_event_id"] for e in page2["events"]]
        + [e["source_event_id"] for e in page3["events"]]
    )
    assert page1["total"] == 5
    assert len(all_ids) == 5
    assert len(set(all_ids)) == 5  # 不重复
    # 同 occurred_at + captured_at 时 id ASC
    assert all_ids == ["se-0", "se-1", "se-2", "se-3", "se-4"]
