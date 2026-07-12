"""GET /memory/search 集成测试。"""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import db_required, make_memory_item

pytestmark = db_required


def test_empty_search(client: TestClient) -> None:
    resp = client.get("/memory/search", params={"q": "nothing"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["hits"] == []
    assert body["total"] == 0


def test_blank_query_422(client: TestClient) -> None:
    resp = client.get("/memory/search", params={"q": "   "})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "Search query must not be blank"


def test_match_type_title_content_summary_priority(
    client: TestClient, db_session: Session
) -> None:
    make_memory_item(
        db_session,
        id="mi-all",
        title="alpha keyword here",
        content="alpha keyword in content",
        summary="alpha keyword in summary",
        source_id="a",
    )
    make_memory_item(
        db_session,
        id="mi-content",
        title="other",
        content="beta keyword only content",
        summary=None,
        source_id="b",
    )
    make_memory_item(
        db_session,
        id="mi-summary",
        title=None,
        content=None,
        summary="gamma keyword only summary",
        source_id="c",
    )
    db_session.commit()

    resp = client.get("/memory/search", params={"q": "keyword"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 3
    by_id = {h["memory_item_id"]: h for h in body["hits"]}
    assert by_id["mi-all"]["match_type"] == "title"
    assert by_id["mi-all"]["snippet"] is None
    assert by_id["mi-content"]["match_type"] == "content"
    assert by_id["mi-content"]["snippet"] is not None
    assert by_id["mi-summary"]["match_type"] == "summary"
    assert by_id["mi-summary"]["snippet"] is not None


def test_snippet_window_and_truncation(
    client: TestClient, db_session: Session
) -> None:
    # 命中位置前后各 100，两端截断加 ...
    prefix = "A" * 150
    suffix = "B" * 150
    content = f"{prefix}HITWORD{suffix}"
    make_memory_item(
        db_session,
        id="mi-snip",
        content=content,
        title=None,
        source_id="s",
    )
    db_session.commit()

    resp = client.get("/memory/search", params={"q": "HITWORD"})
    assert resp.status_code == 200
    hit = resp.json()["hits"][0]
    assert hit["match_type"] == "content"
    snip = hit["snippet"]
    assert snip.startswith("...")
    assert snip.endswith("...")
    assert "HITWORD" in snip
    # 窗口：start = pos-100, end = pos+len(q)+100
    assert len(snip) == 3 + 100 + len("HITWORD") + 100 + 3


def test_literal_escape_percent_underscore_backslash(
    client: TestClient, db_session: Session
) -> None:
    make_memory_item(
        db_session,
        id="mi-pct",
        content="rate is 100% complete",
        title=None,
        source_id="p",
    )
    make_memory_item(
        db_session,
        id="mi-x",
        content="rate is 100x complete",
        title=None,
        source_id="x",
    )
    db_session.commit()

    resp = client.get("/memory/search", params={"q": "100%"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["hits"][0]["memory_item_id"] == "mi-pct"
    assert "100%" in body["hits"][0]["snippet"]


def test_literal_underscore_not_wildcard(
    client: TestClient, db_session: Session
) -> None:
    make_memory_item(
        db_session,
        id="mi-underscore",
        content="var snake_case here",
        title=None,
        source_id="u1",
    )
    make_memory_item(
        db_session,
        id="mi-nochar",
        content="var snakeXcase here",
        title=None,
        source_id="u2",
    )
    db_session.commit()

    resp = client.get("/memory/search", params={"q": "snake_case"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["hits"][0]["memory_item_id"] == "mi-underscore"


def test_pagination_stability(client: TestClient, db_session: Session) -> None:
    same_time = datetime(2024, 5, 1, 12, 0, tzinfo=UTC)
    for i in range(5):
        make_memory_item(
            db_session,
            id=f"mi-{i}",
            title=f"shared token {i}",
            source_id=f"s{i}",
            occurred_at=same_time,
            updated_at=same_time,
        )
    db_session.commit()

    page1 = client.get(
        "/memory/search", params={"q": "token", "limit": 2, "offset": 0}
    ).json()
    page2 = client.get(
        "/memory/search", params={"q": "token", "limit": 2, "offset": 2}
    ).json()
    page3 = client.get(
        "/memory/search", params={"q": "token", "limit": 2, "offset": 4}
    ).json()

    all_ids = (
        [h["memory_item_id"] for h in page1["hits"]]
        + [h["memory_item_id"] for h in page2["hits"]]
        + [h["memory_item_id"] for h in page3["hits"]]
    )
    assert page1["total"] == 5
    assert len(all_ids) == 5
    assert len(set(all_ids)) == 5
    assert all_ids == ["mi-0", "mi-1", "mi-2", "mi-3", "mi-4"]


def test_filter_memory_type_and_source_system(
    client: TestClient, db_session: Session
) -> None:
    make_memory_item(
        db_session,
        id="mi-1",
        title="findme",
        memory_type="conversation",
        source_system="chatgpt",
        source_id="a",
    )
    make_memory_item(
        db_session,
        id="mi-2",
        title="findme",
        memory_type="diary_entry",
        source_system="claude",
        source_id="b",
    )
    db_session.commit()

    resp = client.get(
        "/memory/search",
        params={"q": "findme", "memory_type": "diary_entry"},
    )
    assert resp.json()["total"] == 1
    assert resp.json()["hits"][0]["memory_item_id"] == "mi-2"

    resp2 = client.get(
        "/memory/search",
        params={"q": "findme", "source_system": "chatgpt"},
    )
    assert resp2.json()["total"] == 1
    assert resp2.json()["hits"][0]["memory_item_id"] == "mi-1"


def test_all_memory_types_searchable(
    client: TestClient, db_session: Session
) -> None:
    types = [
        "conversation",
        "diary_entry",
        "reading_signal",
        "work_journal",
    ]
    for i, mt in enumerate(types):
        make_memory_item(
            db_session,
            id=f"mi-{mt}",
            memory_type=mt,
            title=f"unique_{mt}_marker",
            source_system="pce",
            source_id=f"s{i}",
        )
    db_session.commit()

    for mt in types:
        resp = client.get("/memory/search", params={"q": f"unique_{mt}_marker"})
        assert resp.status_code == 200
        assert resp.json()["total"] == 1
        assert resp.json()["hits"][0]["memory_type"] == mt
