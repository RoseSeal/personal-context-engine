"""MCP 适配层集成测试:经 ASGITransport 直连 FastAPI app(需要 PostgreSQL)。

单元测试(MockTransport)验证参数透传与错误映射;本文件验证与真实
memory API / write API 的端到端一致性。
"""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import settings
from app.main import app
from app.mcp.server import (
    get_memory_item,
    get_timeline,
    post_work_journal_event,
    search_memory,
)

from ..api.conftest import (
    TEST_WRITE_TOKEN,
    make_memory_item,
    make_raw_evidence,
    make_source_event,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)


@pytest.fixture()
def asgi_client(db_session):
    """指向真实 app 的 AsyncClient;get_db 依赖覆盖到测试 session。"""
    from app.db.deps import get_db

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    )
    yield client
    app.dependency_overrides.clear()


@pytest.fixture()
def seeded(db_session):
    re = make_raw_evidence(db_session, id="re-mcp-1", source_system="gemini_web")
    se = make_source_event(
        db_session,
        id="se-mcp-1",
        kind="gemini_activity",
        source_system="gemini_web",
        raw_evidence_ids=["re-mcp-1"],
        summary="asked about spring boot testing",
        occurred_at=datetime(2026, 5, 1, tzinfo=UTC),
    )
    mi = make_memory_item(
        db_session,
        id="mi-mcp-1",
        source_system="gemini_web",
        title="spring boot testing",
        content="how to test spring boot apps" + "x" * 9000,
        summary="testing question",
        raw_evidence_ids=["re-mcp-1"],
        source_event_ids=["se-mcp-1"],
        occurred_at=datetime(2026, 5, 1, tzinfo=UTC),
    )
    db_session.commit()
    return mi


@pytest.mark.asyncio
async def test_search_hits_real_api(asgi_client, seeded):
    result = json.loads(await search_memory(asgi_client, q="spring boot"))
    assert result["total"] == 1
    assert result["hits"][0]["memory_item_id"] == "mi-mcp-1"
    assert result["hits"][0]["match_type"] == "title"


@pytest.mark.asyncio
async def test_timeline_returns_real_events(asgi_client, seeded):
    result = json.loads(await get_timeline(asgi_client, kind="gemini_activity"))
    assert result["total"] == 1
    assert result["events"][0]["source_event_id"] == "se-mcp-1"
    assert result["events"][0]["memory_item_id"] == "mi-mcp-1"


@pytest.mark.asyncio
async def test_detail_truncates_long_content(asgi_client, seeded):
    result = json.loads(
        await get_memory_item(asgi_client, memory_item_id="mi-mcp-1")
    )
    assert result["id"] == "mi-mcp-1"
    assert len(result["events"]) == 1
    assert result["evidence"][0]["id"] == "re-mcp-1"
    assert "[truncated, full length" in result["content"]
    assert len(result["content"]) < 9100


@pytest.mark.asyncio
async def test_detail_not_found_maps_to_error(asgi_client, seeded):
    result = json.loads(await get_memory_item(asgi_client, memory_item_id="nope"))
    assert "error" in result
    assert "not found" in result["error"]


@pytest.mark.asyncio
async def test_write_work_journal_end_to_end(asgi_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "write_token", SecretStr(TEST_WRITE_TOKEN))
    monkeypatch.setattr(settings, "write_endpoints_enabled", True)
    result = json.loads(
        await post_work_journal_event(
            asgi_client,
            write_token=TEST_WRITE_TOKEN,
            source_id="mcp:e2e:1",
            event_type="task_created",
            raw_payload='{"task": 1}',
            title="e2e event",
        )
    )
    assert result["raw_evidence_status"] == "created"
    from sqlalchemy import select

    from app.models.memory_item import MemoryItem
    mi = db_session.scalars(
        select(MemoryItem).where(MemoryItem.source_id == "mcp:e2e:1")
    ).one()
    assert mi.memory_type == "work_journal"


@pytest.mark.asyncio
async def test_write_rejected_with_wrong_token(asgi_client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "write_token", SecretStr(TEST_WRITE_TOKEN))
    monkeypatch.setattr(settings, "write_endpoints_enabled", True)
    result = json.loads(
        await post_work_journal_event(
            asgi_client,
            write_token="wrong",
            source_id="mcp:e2e:2",
            event_type="task_created",
            raw_payload="{}",
        )
    )
    assert "error" in result
    assert "401" in result["error"]
