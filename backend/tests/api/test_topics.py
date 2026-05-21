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
from app.models.raw_archive_item import RawArchiveItem
from app.models.topic import Topic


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
def test_list_topics_returns_counts_sorted_by_count(client: TestClient, db_session: Session):
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_topic(db_session, "coding", "编程开发")
    _add_topic(db_session, "career", "求职与职业")
    _add_conversation(db_session, "conv-1", ["coding"], now)
    _add_conversation(db_session, "conv-2", ["coding"], now - timedelta(minutes=1))
    _add_conversation(db_session, "conv-3", ["career"], now - timedelta(minutes=2))
    db_session.commit()

    response = client.get("/topics")

    assert response.status_code == 200
    topics = response.json()["topics"]
    assert [topic["id"] for topic in topics] == ["coding", "career"]
    assert [topic["conversation_count"] for topic in topics] == [2, 1]


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
def test_list_topic_conversations_filters_and_paginates(client: TestClient, db_session: Session):
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_topic(db_session, "coding", "编程开发")
    _add_conversation(db_session, "conv-1", ["coding"], now)
    _add_conversation(db_session, "conv-2", ["coding"], now - timedelta(minutes=1))
    _add_conversation(db_session, "conv-3", [], now - timedelta(minutes=2))
    db_session.commit()

    response = client.get("/topics/coding/conversations", params={"page": 1, "page_size": 1})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["page"] == 1
    assert body["page_size"] == 1
    assert [item["id"] for item in body["items"]] == ["conv-1"]


def test_list_topic_conversations_returns_empty_page(client: TestClient, db_session: Session):
    _add_topic(db_session, "coding", "编程开发")
    db_session.commit()

    response = client.get("/topics/coding/conversations")

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "page_size": 20}


def test_list_topic_conversations_returns_404(client: TestClient):
    response = client.get("/topics/nonexistent/conversations")

    assert response.status_code == 404
    assert response.json() == {"detail": "Topic not found"}


def _add_topic(session: Session, topic_id: str, name: str) -> None:
    session.add(
        Topic(
            id=topic_id,
            name=name,
            description=None,
            keywords=[topic_id],
        )
    )


def _add_conversation(
    session: Session,
    conversation_id: str,
    topic_ids: list[str],
    updated_at: datetime,
) -> None:
    raw_archive_id = f"raw-{conversation_id}"
    session.add(
        RawArchiveItem(
            id=raw_archive_id,
            platform="gemini_web",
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
            platform="gemini_web",
            source_conversation_id=f"source-{conversation_id}",
            title=conversation_id,
            started_at=updated_at - timedelta(minutes=1),
            updated_at=updated_at,
            raw_archive_id=raw_archive_id,
            topic_ids=topic_ids,
            metadata_={},
        )
    )
