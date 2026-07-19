"""PCE 的独立 stdio MCP 适配服务器。"""

from __future__ import annotations

import json
import os
from typing import Annotated, Any

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import Field

PCE_BASE_URL = os.getenv("PCE_BASE_URL", "http://127.0.0.1:8000")
PCE_WRITE_TOKEN = os.getenv("PCE_WRITE_TOKEN")

mcp = FastMCP("pce-memory")

_http_client: httpx.AsyncClient | None = None


def _get_http_client() -> httpx.AsyncClient:
    """创建或复用模块级 HTTP 客户端。"""
    global _http_client

    if _http_client is None:
        _http_client = httpx.AsyncClient(
            base_url=PCE_BASE_URL,
            timeout=10.0,
        )
    return _http_client


def _json_response(payload: Any) -> str:
    """将响应对象序列化为紧凑 JSON 字符串。"""
    return json.dumps(payload, ensure_ascii=False)


def _unreachable_error(client: httpx.AsyncClient) -> str:
    """生成 PCE 服务不可达错误。"""
    base_url = str(client.base_url).rstrip("/")
    return _json_response(
        {
            "error": (
                f"PCE server unreachable at {base_url}; "
                "start it with: uvicorn app.main:app"
            )
        }
    )


def _invalid_request_error(response: httpx.Response) -> str:
    """生成请求参数校验错误。"""
    payload = response.json()
    detail = payload.get("detail") if isinstance(payload, dict) else payload
    return _json_response({"error": "invalid request", "detail": detail})


def _http_status_error(status_code: int) -> str:
    """生成通用 HTTP 状态错误。"""
    return _json_response({"error": f"PCE returned HTTP {status_code}"})


async def search_memory(
    client: httpx.AsyncClient,
    *,
    q: str,
    memory_type: str | None = None,
    source_system: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> str:
    """通过 REST API 搜索记忆。"""
    params: dict[str, str | int] = {
        "q": q,
        "limit": limit,
        "offset": offset,
    }
    if memory_type is not None:
        params["memory_type"] = memory_type
    if source_system is not None:
        params["source_system"] = source_system

    try:
        response = await client.get("/memory/search", params=params)
    except httpx.HTTPError:
        return _unreachable_error(client)

    if response.status_code == 422:
        return _invalid_request_error(response)
    if not response.is_success:
        return _http_status_error(response.status_code)

    return _json_response(response.json())


async def get_timeline(
    client: httpx.AsyncClient,
    *,
    source_system: str | None = None,
    kind: str | None = None,
    project: str | None = None,
    occurred_from: str | None = None,
    occurred_to: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> str:
    """通过 REST API 获取记忆时间线。"""
    params: dict[str, str | int] = {
        "limit": limit,
        "offset": offset,
    }
    optional_params = {
        "source_system": source_system,
        "kind": kind,
        "project": project,
        "occurred_from": occurred_from,
        "occurred_to": occurred_to,
    }
    params.update(
        {
            key: value
            for key, value in optional_params.items()
            if value is not None
        }
    )

    try:
        response = await client.get("/memory/timeline", params=params)
    except httpx.HTTPError:
        return _unreachable_error(client)

    if response.status_code == 422:
        return _invalid_request_error(response)
    if not response.is_success:
        return _http_status_error(response.status_code)

    return _json_response(response.json())


async def get_memory_item(
    client: httpx.AsyncClient,
    *,
    memory_item_id: str,
) -> str:
    """通过 REST API 获取单条记忆及其溯源信息。"""
    try:
        response = await client.get(f"/memory/items/{memory_item_id}")
    except httpx.HTTPError:
        return _unreachable_error(client)

    if response.status_code == 404:
        return _json_response(
            {"error": f"memory item not found: {memory_item_id}"}
        )
    if response.status_code == 422:
        return _invalid_request_error(response)
    if not response.is_success:
        return _http_status_error(response.status_code)

    payload = response.json()
    content = payload.get("content") if isinstance(payload, dict) else None
    if isinstance(content, str) and len(content) > 8000:
        payload["content"] = (
            f"{content[:8000]}"
            f"...[truncated, full length {len(content)} chars]"
        )

    return _json_response(payload)


async def post_work_journal_event(
    client: httpx.AsyncClient,
    *,
    write_token: str | None,
    source_id: str,
    event_type: str,
    raw_payload: str,
    summary: str | None = None,
    title: str | None = None,
    content: str | None = None,
    project: str | None = None,
    actor: str | None = None,
    occurred_at: str | None = None,
) -> str:
    """通过 REST API 写入工作日志事件。"""
    if not write_token:
        return _json_response(
            {
                "error": (
                    "PCE_WRITE_TOKEN is not configured; "
                    "write tools are disabled"
                )
            }
        )

    body: dict[str, Any] = {
        "source_system": "pce",
        "source_id": source_id,
        "event_type": event_type,
        "raw_payload": raw_payload,
        "raw_format": "json",
    }
    optional_fields = {
        "summary": summary,
        "title": title,
        "content": content,
        "project": project,
        "actor": actor,
        "occurred_at": occurred_at,
    }
    body.update(
        {
            key: value
            for key, value in optional_fields.items()
            if value is not None
        }
    )

    try:
        response = await client.post(
            "/write/work_journal_event",
            headers={"Authorization": f"Bearer {write_token}"},
            json=body,
        )
    except httpx.HTTPError:
        return _unreachable_error(client)

    if response.status_code == 401:
        return _json_response({"error": "write token rejected (401)"})
    if response.status_code == 503:
        return _json_response(
            {"error": "write endpoints disabled on PCE server (503)"}
        )
    if response.status_code == 422:
        return _invalid_request_error(response)
    if not response.is_success:
        return _http_status_error(response.status_code)

    return _json_response(response.json())


@mcp.tool()
async def memory_search(
    q: str,
    memory_type: str | None = None,
    source_system: str | None = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> str:
    """Search the user's personal memory (imported AI conversations and life events) by keyword. Case-insensitive substring match over title/content/summary."""
    return await search_memory(
        _get_http_client(),
        q=q,
        memory_type=memory_type,
        source_system=source_system,
        limit=limit,
        offset=offset,
    )


@mcp.tool()
async def memory_timeline(
    source_system: str | None = None,
    kind: str | None = None,
    project: str | None = None,
    occurred_from: str | None = None,
    occurred_to: str | None = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> str:
    """Browse the user's memory timeline of source events (conversations, activities, reading/work signals), newest first."""
    return await get_timeline(
        _get_http_client(),
        source_system=source_system,
        kind=kind,
        project=project,
        occurred_from=occurred_from,
        occurred_to=occurred_to,
        limit=limit,
        offset=offset,
    )


@mcp.tool()
async def memory_item_detail(memory_item_id: str) -> str:
    """Fetch one memory item with its full provenance chain: aggregated source events (in authoritative playback order) and raw evidence descriptors."""
    return await get_memory_item(
        _get_http_client(),
        memory_item_id=memory_item_id,
    )


@mcp.tool()
async def write_work_journal_event(
    source_id: str,
    event_type: str,
    raw_payload: str,
    summary: str | None = None,
    title: str | None = None,
    content: str | None = None,
    project: str | None = None,
    actor: str | None = None,
    occurred_at: str | None = None,
) -> str:
    """Record a semantic work journal event into the user's memory (requires PCE_WRITE_TOKEN)."""
    return await post_work_journal_event(
        _get_http_client(),
        write_token=PCE_WRITE_TOKEN,
        source_id=source_id,
        event_type=event_type,
        raw_payload=raw_payload,
        summary=summary,
        title=title,
        content=content,
        project=project,
        actor=actor,
        occurred_at=occurred_at,
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
