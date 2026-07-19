"""PCE MCP 适配服务器测试。"""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest

from app.mcp.server import (
    get_memory_item,
    get_timeline,
    post_work_journal_event,
    search_memory,
)


def make_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://test",
    )


@pytest.mark.asyncio
async def test_search_memory_passes_parameters_and_returns_response() -> None:
    payload = {
        "hits": [
            {
                "memory_item_id": "memory-1",
                "memory_type": "conversation",
                "title": "测试记忆",
                "snippet": "匹配内容",
                "occurred_at": "2026-07-20T10:00:00Z",
                "source_system": "chatgpt",
                "source_id": "chat-1",
                "privacy_class": "private",
                "match_type": "content",
            }
        ],
        "total": 1,
        "limit": 10,
        "offset": 0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/memory/search"
        assert request.url.params["q"] == "测试"
        assert request.url.params["limit"] == "10"
        assert request.url.params["offset"] == "0"
        assert "memory_type" not in request.url.params
        assert "source_system" not in request.url.params
        return httpx.Response(200, json=payload)

    async with make_client(handler) as client:
        result = await search_memory(
            client,
            q="测试",
            memory_type=None,
            source_system=None,
            limit=10,
            offset=0,
        )

    assert json.loads(result) == payload


@pytest.mark.asyncio
async def test_get_timeline_passes_parameters_and_normalizes_422() -> None:
    detail = [
        {
            "type": "datetime_parsing",
            "loc": ["query", "occurred_from"],
            "msg": "Input should be a valid datetime",
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/memory/timeline"
        assert request.url.params["source_system"] == "gemini_web"
        assert request.url.params["kind"] == "conversation_turn"
        assert request.url.params["occurred_from"] == "not-a-date"
        assert request.url.params["limit"] == "20"
        assert request.url.params["offset"] == "5"
        assert "project" not in request.url.params
        assert "occurred_to" not in request.url.params
        return httpx.Response(422, json={"detail": detail})

    async with make_client(handler) as client:
        result = await get_timeline(
            client,
            source_system="gemini_web",
            kind="conversation_turn",
            project=None,
            occurred_from="not-a-date",
            occurred_to=None,
            limit=20,
            offset=5,
        )

    assert json.loads(result) == {
        "error": "invalid request",
        "detail": detail,
    }


@pytest.mark.asyncio
async def test_get_memory_item_returns_normal_response() -> None:
    payload = {
        "memory_item_id": "memory-1",
        "memory_type": "conversation",
        "title": "完整记忆",
        "content": "正文",
        "events": [],
        "evidence": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/memory/items/memory-1"
        return httpx.Response(200, json=payload)

    async with make_client(handler) as client:
        result = await get_memory_item(
            client,
            memory_item_id="memory-1",
        )

    assert json.loads(result) == payload


@pytest.mark.asyncio
async def test_get_memory_item_normalizes_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/memory/items/missing-item"
        return httpx.Response(404, json={"detail": "Not Found"})

    async with make_client(handler) as client:
        result = await get_memory_item(
            client,
            memory_item_id="missing-item",
        )

    assert json.loads(result) == {
        "error": "memory item not found: missing-item"
    }


@pytest.mark.asyncio
async def test_get_memory_item_truncates_long_content() -> None:
    content = "记" * 8001
    payload = {
        "memory_item_id": "memory-long",
        "content": content,
        "events": [],
        "evidence": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with make_client(handler) as client:
        result = await get_memory_item(
            client,
            memory_item_id="memory-long",
        )

    decoded = json.loads(result)
    assert decoded["content"] == (
        f"{content[:8000]}"
        "...[truncated, full length 8001 chars]"
    )
    assert "[truncated, full length" in decoded["content"]
    assert decoded["events"] == []
    assert decoded["evidence"] == []


@pytest.mark.asyncio
async def test_post_work_journal_event_without_token_skips_request() -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        raise AssertionError("request must not be sent without a write token")

    async with make_client(handler) as client:
        result = await post_work_journal_event(
            client,
            write_token=None,
            source_id="console:task:42:event:1",
            event_type="task_created",
            raw_payload='{"task_id":42}',
        )

    assert called is False
    assert json.loads(result) == {
        "error": (
            "PCE_WRITE_TOKEN is not configured; "
            "write tools are disabled"
        )
    }


@pytest.mark.asyncio
async def test_post_work_journal_event_sends_body_and_returns_ack() -> None:
    ack = {
        "source_event_id": "event-1",
        "memory_item_id": "memory-1",
        "status": "accepted",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/write/work_journal_event"
        assert request.headers["Authorization"] == "Bearer secret-token"

        body = json.loads(request.content)
        assert body == {
            "source_system": "pce",
            "source_id": "console:task:42:event:1",
            "event_type": "proposal_accepted",
            "raw_payload": '{"proposal_id":7}',
            "raw_format": "json",
            "summary": "Proposal accepted",
            "project": "personal-context-engine",
        }
        assert "title" not in body
        assert "content" not in body
        assert "actor" not in body
        assert "occurred_at" not in body

        return httpx.Response(200, json=ack)

    async with make_client(handler) as client:
        result = await post_work_journal_event(
            client,
            write_token="secret-token",
            source_id="console:task:42:event:1",
            event_type="proposal_accepted",
            raw_payload='{"proposal_id":7}',
            summary="Proposal accepted",
            title=None,
            content=None,
            project="personal-context-engine",
            actor=None,
            occurred_at=None,
        )

    assert json.loads(result) == ack


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "expected_error"),
    [
        (401, "write token rejected (401)"),
        (503, "write endpoints disabled on PCE server (503)"),
    ],
)
async def test_post_work_journal_event_normalizes_write_errors(
    status_code: int,
    expected_error: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"detail": "error"})

    async with make_client(handler) as client:
        result = await post_work_journal_event(
            client,
            write_token="secret-token",
            source_id="console:task:42:event:1",
            event_type="task_created",
            raw_payload="{}",
        )

    assert json.loads(result) == {"error": expected_error}


@pytest.mark.asyncio
async def test_connection_failure_returns_unreachable_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with make_client(handler) as client:
        result = await search_memory(client, q="anything")

    error = json.loads(result)
    assert error == {
        "error": (
            "PCE server unreachable at http://test; "
            "start it with: uvicorn app.main:app"
        )
    }
