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


db_required = pytest.mark.skipif(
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
@db_required
def test_search_matches_title_case_insensitively(client: TestClient, db_session: Session):
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_conversation(db_session, "conv-title", "Learning Python", now)
    db_session.commit()

    response = client.get("/search", params={"q": "python"})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["results"][0]["conversation_id"] == "conv-title"
    assert body["results"][0]["match_type"] == "title"
    assert body["results"][0]["snippet"] is None
    assert body["results"][0]["message_id"] is None


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
@db_required
def test_search_matches_content_and_returns_snippet(client: TestClient, db_session: Session):
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_conversation(db_session, "conv-content", None, now)
    db_session.add(
        _message(
            "msg-content",
            "conv-content",
            "assistant",
            "Please explain Python decorators with examples.",
            now,
        )
    )
    db_session.commit()

    response = client.get("/search", params={"q": "Python"})

    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["conversation_id"] == "conv-content"
    assert result["match_type"] == "content"
    assert "Python" in result["snippet"]
    assert result["message_id"] == "msg-content"


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
@db_required
def test_search_returns_one_content_result_per_conversation(client: TestClient, db_session: Session):
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_conversation(db_session, "conv-content-dedupe", None, now)
    db_session.add_all(
        [
            _message("msg-1", "conv-content-dedupe", "user", "Python first", now),
            _message("msg-2", "conv-content-dedupe", "assistant", "Python second", now),
        ]
    )
    db_session.commit()

    response = client.get("/search", params={"q": "Python"})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["results"][0]["conversation_id"] == "conv-content-dedupe"
    assert body["results"][0]["message_id"] == "msg-1"


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
@db_required
def test_search_prefers_title_match_over_content_match(client: TestClient, db_session: Session):
    now = datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    _add_conversation(db_session, "conv-both", "Python title", now)
    db_session.add(_message("msg-both", "conv-both", "user", "Python content", now))
    db_session.commit()

    response = client.get("/search", params={"q": "Python"})

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["results"][0]["conversation_id"] == "conv-both"
    assert body["results"][0]["match_type"] == "title"


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
@db_required
def test_search_returns_empty_results(client: TestClient, db_session: Session):
    _add_conversation(db_session, "conv-none", "No match", datetime(2026, 5, 17, tzinfo=UTC))
    db_session.commit()

    response = client.get("/search", params={"q": "zzz不存在关键词"})

    assert response.status_code == 200
    assert response.json() == {"query": "zzz不存在关键词", "results": [], "total": 0}


@db_required
def test_search_rejects_blank_query(client: TestClient):
    empty_response = client.get("/search", params={"q": ""})
    whitespace_response = client.get("/search", params={"q": " "})

    assert empty_response.status_code == 422
    assert empty_response.json() == {"detail": "Search query must not be blank"}
    assert whitespace_response.status_code == 422
    assert whitespace_response.json() == {"detail": "Search query must not be blank"}


def test_search_rejects_blank_query_without_database():
    with TestClient(app) as client:
        response = client.get("/search", params={"q": " "})

    assert response.status_code == 422
    assert response.json() == {"detail": "Search query must not be blank"}


def _add_conversation(
    session: Session,
    conversation_id: str,
    title: str | None,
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
            title=title,
            started_at=updated_at - timedelta(minutes=1),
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
) -> MessageRecord:
    return MessageRecord(
        id=message_id,
        conversation_id=conversation_id,
        role=role,
        content=content,
        timestamp=timestamp,
        source_message_id=message_id,
        topic_ids=[],
        importance=None,
        metadata_={},
    )
