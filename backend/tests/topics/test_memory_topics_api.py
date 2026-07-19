"""v0.2 Topic 只读端点集成测试。"""

import os
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.topic import Topic
from ..api.conftest import make_memory_item

pytestmark = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)


def add_topic(
    db_session: Session,
    *,
    topic_id: str,
    name: str,
    description: str | None = None,
) -> Topic:
    """创建并刷新 Topic 测试数据。"""
    topic = Topic(
        id=topic_id,
        name=name,
        description=description,
        keywords=[],
    )
    db_session.add(topic)
    db_session.flush()
    return topic


def test_list_memory_topics_returns_counts_and_expected_order(
    client: TestClient,
    db_session: Session,
) -> None:
    add_topic(
        db_session,
        topic_id="topic-alpha",
        name="Alpha",
        description="高频主题",
    )
    add_topic(db_session, topic_id="topic-charlie", name="Charlie")
    add_topic(db_session, topic_id="topic-bravo", name="Bravo")

    make_memory_item(
        db_session,
        id="memory-alpha-1",
        topic_ids=["topic-alpha"],
    )
    make_memory_item(
        db_session,
        id="memory-alpha-2",
        topic_ids=["topic-alpha"],
    )
    db_session.flush()

    response = client.get("/memory/topics")

    assert response.status_code == 200
    assert response.json() == {
        "topics": [
            {
                "id": "topic-alpha",
                "name": "Alpha",
                "description": "高频主题",
                "memory_item_count": 2,
            },
            {
                "id": "topic-bravo",
                "name": "Bravo",
                "description": None,
                "memory_item_count": 0,
            },
            {
                "id": "topic-charlie",
                "name": "Charlie",
                "description": None,
                "memory_item_count": 0,
            },
        ]
    }


def test_list_topic_items_returns_complete_fields_and_snippets(
    client: TestClient,
    db_session: Session,
) -> None:
    add_topic(db_session, topic_id="topic-api", name="API")
    occurred_at = datetime(2026, 7, 20, 10, 30, tzinfo=UTC)
    long_summary = "摘" * 201

    make_memory_item(
        db_session,
        id="memory-with-summary",
        memory_type="conversation",
        source_system="chatgpt",
        source_id="source-with-summary",
        title="带摘要条目",
        summary=long_summary,
        topic_ids=["topic-api"],
        occurred_at=occurred_at,
        privacy_class="sensitive",
    )
    make_memory_item(
        db_session,
        id="memory-without-summary",
        memory_type="note",
        source_system="notion",
        source_id="source-without-summary",
        title=None,
        summary=None,
        topic_ids=["topic-api"],
        occurred_at=occurred_at - timedelta(hours=1),
        privacy_class="public",
    )
    db_session.flush()

    response = client.get("/memory/topics/topic-api/items")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["limit"] == 20
    assert body["offset"] == 0
    assert body["items"] == [
        {
            "memory_item_id": "memory-with-summary",
            "memory_type": "conversation",
            "title": "带摘要条目",
            "snippet": "摘" * 200,
            "occurred_at": occurred_at.isoformat().replace("+00:00", "Z"),
            "source_system": "chatgpt",
            "source_id": "source-with-summary",
            "privacy_class": "sensitive",
        },
        {
            "memory_item_id": "memory-without-summary",
            "memory_type": "note",
            "title": None,
            "snippet": None,
            "occurred_at": (occurred_at - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
            "source_system": "notion",
            "source_id": "source-without-summary",
            "privacy_class": "public",
        },
    ]


def test_list_topic_items_orders_occurred_at_descending_and_null_last(
    client: TestClient,
    db_session: Session,
) -> None:
    add_topic(db_session, topic_id="topic-order", name="排序")
    base_time = datetime(2026, 7, 20, 8, 0, tzinfo=UTC)

    make_memory_item(
        db_session,
        id="memory-older",
        topic_ids=["topic-order"],
        occurred_at=base_time,
        updated_at=base_time + timedelta(hours=3),
    )
    make_memory_item(
        db_session,
        id="memory-newer",
        topic_ids=["topic-order"],
        occurred_at=base_time + timedelta(hours=1),
        updated_at=base_time + timedelta(hours=1),
    )
    make_memory_item(
        db_session,
        id="memory-without-occurred-at",
        topic_ids=["topic-order"],
        occurred_at=None,
        updated_at=base_time + timedelta(hours=4),
    )
    db_session.flush()

    response = client.get("/memory/topics/topic-order/items")

    assert response.status_code == 200
    assert [
        item["memory_item_id"] for item in response.json()["items"]
    ] == [
        "memory-newer",
        "memory-older",
        "memory-without-occurred-at",
    ]


def test_list_topic_items_paginates_without_changing_total(
    client: TestClient,
    db_session: Session,
) -> None:
    add_topic(db_session, topic_id="topic-page", name="分页")
    base_time = datetime(2026, 7, 20, 8, 0, tzinfo=UTC)

    make_memory_item(
        db_session,
        id="memory-page-1",
        topic_ids=["topic-page"],
        occurred_at=base_time + timedelta(hours=1),
    )
    make_memory_item(
        db_session,
        id="memory-page-2",
        topic_ids=["topic-page"],
        occurred_at=base_time,
    )
    db_session.flush()

    first_response = client.get(
        "/memory/topics/topic-page/items",
        params={"limit": 1, "offset": 0},
    )
    second_response = client.get(
        "/memory/topics/topic-page/items",
        params={"limit": 1, "offset": 1},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    first_body = first_response.json()
    second_body = second_response.json()
    assert first_body["total"] == 2
    assert second_body["total"] == 2
    assert first_body["limit"] == second_body["limit"] == 1
    assert first_body["offset"] == 0
    assert second_body["offset"] == 1
    assert first_body["items"][0]["memory_item_id"] != (
        second_body["items"][0]["memory_item_id"]
    )


def test_list_topic_items_returns_404_for_unknown_topic(
    client: TestClient,
) -> None:
    response = client.get("/memory/topics/topic-missing/items")

    assert response.status_code == 404
    assert response.json() == {"detail": "Topic not found"}


def test_list_topic_items_returns_empty_result_for_topic_without_items(
    client: TestClient,
    db_session: Session,
) -> None:
    add_topic(db_session, topic_id="topic-empty", name="空主题")

    response = client.get("/memory/topics/topic-empty/items")

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "total": 0,
        "limit": 20,
        "offset": 0,
    }


def test_list_topic_items_rejects_zero_limit(
    client: TestClient,
    db_session: Session,
) -> None:
    add_topic(db_session, topic_id="topic-limit", name="参数校验")

    response = client.get(
        "/memory/topics/topic-limit/items",
        params={"limit": 0},
    )

    assert response.status_code == 422
