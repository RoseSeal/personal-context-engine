import os
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.db.deps import get_db
from app.main import app
from app.models.conversation import Conversation
from app.models.message_record import MessageRecord
from app.models.raw_archive_item import RawArchiveItem


pytestmark = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(os.environ["PCE_TEST_DATABASE_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionLocal() as session:
        yield session
    Base.metadata.drop_all(engine)


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
def test_list_conversations_filters_paginates_and_sorts(client: TestClient, db_session: Session):
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_conversation(db_session, "conv-old", "gemini_web", "Old", now - timedelta(days=2))
    _add_conversation(db_session, "conv-new", "gemini_web", "New", now)
    _add_conversation(db_session, "conv-manual", "manual", "Manual", now - timedelta(days=1))
    db_session.commit()

    response = client.get("/conversations")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert [item["id"] for item in body["items"]] == ["conv-new", "conv-manual", "conv-old"]
    assert body["items"][0]["topic_ids"] == []

    response = client.get("/conversations", params={"platform": "gemini_web"})
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == ["conv-new", "conv-old"]

    page_1 = client.get("/conversations", params={"page": 1, "page_size": 2}).json()
    page_2 = client.get("/conversations", params={"page": 2, "page_size": 2}).json()
    assert len(page_1["items"]) == 2
    assert len(page_2["items"]) == 1


def test_list_conversations_returns_empty_page(client: TestClient):
    response = client.get("/conversations")

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "page_size": 20}


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
def test_get_conversation_returns_messages_in_order(client: TestClient, db_session: Session):
    timestamp = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_conversation(db_session, "conv-detail", "gemini_web", "Detail", timestamp)
    db_session.add_all(
        [
            _message("msg-3", "conv-detail", "user", "second user", timestamp + timedelta(minutes=2), "m:3"),
            _message("msg-2", "conv-detail", "assistant", "assistant reply", timestamp + timedelta(minutes=1), "m:2"),
            _message("msg-1", "conv-detail", "user", "first user", timestamp, "m:1"),
        ]
    )
    db_session.commit()

    response = client.get("/conversations/conv-detail")

    assert response.status_code == 200
    body = response.json()
    assert body["metadata"] == {}
    assert body["topic_ids"] == []
    assert [message["role"] for message in body["messages"]] == ["user", "assistant", "user"]
    assert [message["content"] for message in body["messages"]] == [
        "first user",
        "assistant reply",
        "second user",
    ]
    assert body["messages"][0]["topic_ids"] == []


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
def test_get_conversation_orders_user_before_assistant_for_same_timestamp(
    client: TestClient,
    db_session: Session,
):
    timestamp = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_conversation(db_session, "conv-html", "gemini_web", None, timestamp)
    db_session.add_all(
        [
            _message("msg-assistant", "conv-html", "assistant", "assistant", timestamp, "conv-html:assistant"),
            _message("msg-user", "conv-html", "user", "user", timestamp, "conv-html:user"),
        ]
    )
    db_session.commit()

    response = client.get("/conversations/conv-html")

    assert response.status_code == 200
    assert [message["role"] for message in response.json()["messages"]] == ["user", "assistant"]


def test_get_conversation_returns_404(client: TestClient):
    response = client.get("/conversations/missing")

    assert response.status_code == 404
    assert response.json() == {"detail": "Conversation not found"}


def _add_conversation(
    session: Session,
    conversation_id: str,
    platform: str,
    title: str | None,
    updated_at: datetime,
) -> None:
    raw_archive_id = f"raw-{conversation_id}"
    session.add(
        RawArchiveItem(
            id=raw_archive_id,
            platform=platform,
            source_type="test",
            imported_at=updated_at,
            checksum=f"checksum-{conversation_id}",
            payload={"id": conversation_id},
            metadata_={},
        )
    )
    session.add(
        Conversation(
            id=conversation_id,
            platform=platform,
            source_conversation_id=f"source-{conversation_id}",
            title=title,
            started_at=updated_at,
            updated_at=updated_at,
            raw_archive_id=raw_archive_id,
            metadata_={},
        )
    )


def _message(
    message_id: str,
    conversation_id: str,
    role: str,
    content: str,
    timestamp: datetime,
    source_message_id: str,
) -> MessageRecord:
    return MessageRecord(
        id=message_id,
        conversation_id=conversation_id,
        role=role,
        content=content,
        timestamp=timestamp,
        source_message_id=source_message_id,
        topic_ids=[],
        importance=None,
        metadata_={},
    )
