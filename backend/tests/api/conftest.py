"""Memory API 测试共享 fixture 与三层数据构造 helper。"""

import os
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.db.deps import get_db
from app.main import app
from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent

db_required = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)

TEST_WRITE_TOKEN = "test-write-token"


@pytest.fixture()
def write_token(monkeypatch) -> str:
    """启用写入端点并返回测试 token。"""
    from pydantic import SecretStr

    from app.core.config import settings

    monkeypatch.setattr(settings, "write_token", SecretStr(TEST_WRITE_TOKEN))
    monkeypatch.setattr(settings, "write_endpoints_enabled", True)
    return TEST_WRITE_TOKEN


@pytest.fixture()
def auth_headers(write_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {write_token}"}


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


def make_raw_evidence(
    db: Session,
    *,
    id: str,
    source_type: str = "ai_conversation",
    source_system: str = "chatgpt",
    source_id: str | None = None,
    privacy_class: str = "personal",
    raw_body: str | None = "body",
    raw_ref: str | None = None,
    is_reference_only: bool | None = None,
    raw_format: str = "text",
    size_bytes: int = 4,
    checksum: str = "sha256:deadbeef",
    schema_version: str = "1",
    captured_at: datetime | None = None,
    occurred_at: datetime | None = None,
    evidence_cutoff_date: datetime | None = None,
    **kwargs: Any,
) -> RawEvidence:
    if source_id is None:
        source_id = id
    if is_reference_only is None:
        is_reference_only = raw_ref is not None
    if raw_ref is not None:
        raw_body = None
        is_reference_only = True
    elif raw_body is None and not is_reference_only:
        raw_body = "body"
    obj = RawEvidence(
        id=id,
        source_type=source_type,
        source_system=source_system,
        source_id=source_id,
        privacy_class=privacy_class,
        raw_body=raw_body,
        raw_ref=raw_ref,
        is_reference_only=is_reference_only,
        raw_format=raw_format,
        size_bytes=size_bytes,
        checksum=checksum if checksum != "sha256:deadbeef" else f"sha256:{id}",
        schema_version=schema_version,
        occurred_at=occurred_at,
        evidence_cutoff_date=evidence_cutoff_date,
        **kwargs,
    )
    if captured_at is not None:
        obj.captured_at = captured_at
    db.add(obj)
    db.flush()
    return obj


def make_source_event(
    db: Session,
    *,
    id: str,
    kind: str = "conversation_turn",
    source_system: str = "chatgpt",
    source_id: str | None = None,
    raw_evidence_ids: list[str] | None = None,
    actor: str | None = None,
    project: str | None = None,
    summary: str | None = None,
    occurred_at: datetime | None = None,
    captured_at: datetime | None = None,
    refs: list | None = None,
    **kwargs: Any,
) -> SourceEvent:
    if source_id is None:
        source_id = id
    obj = SourceEvent(
        id=id,
        kind=kind,
        source_system=source_system,
        source_id=source_id,
        raw_evidence_ids=raw_evidence_ids if raw_evidence_ids is not None else [],
        actor=actor,
        project=project,
        summary=summary,
        occurred_at=occurred_at,
        refs=refs if refs is not None else [],
        **kwargs,
    )
    if captured_at is not None:
        obj.captured_at = captured_at
    db.add(obj)
    db.flush()
    return obj


def make_memory_item(
    db: Session,
    *,
    id: str,
    memory_type: str = "conversation",
    source_system: str = "chatgpt",
    source_id: str | None = None,
    title: str | None = None,
    content: str | None = None,
    summary: str | None = None,
    privacy_class: str = "personal",
    raw_evidence_ids: list[str] | None = None,
    source_event_ids: list[str] | None = None,
    topic_ids: list[str] | None = None,
    project_ids: list[str] | None = None,
    importance: float | None = None,
    occurred_at: datetime | None = None,
    evidence_cutoff_date: datetime | None = None,
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
    metadata: dict | None = None,
    **kwargs: Any,
) -> MemoryItem:
    if source_id is None:
        source_id = id
    obj = MemoryItem(
        id=id,
        memory_type=memory_type,
        source_system=source_system,
        source_id=source_id,
        title=title,
        content=content,
        summary=summary,
        privacy_class=privacy_class,
        raw_evidence_ids=raw_evidence_ids if raw_evidence_ids is not None else [],
        source_event_ids=source_event_ids if source_event_ids is not None else [],
        topic_ids=topic_ids if topic_ids is not None else [],
        project_ids=project_ids if project_ids is not None else [],
        importance=importance,
        occurred_at=occurred_at,
        evidence_cutoff_date=evidence_cutoff_date,
        **kwargs,
    )
    if metadata is not None:
        obj.metadata_ = metadata
    if created_at is not None:
        obj.created_at = created_at
    if updated_at is not None:
        obj.updated_at = updated_at
    db.add(obj)
    db.flush()
    return obj
