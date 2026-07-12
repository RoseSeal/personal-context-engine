"""Memory 只读 API 响应模型（v0.2）。

不复用 v0.1 schema；字段由 API 层显式构造，不用 from_attributes。
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class TimelineEvent(BaseModel):
    source_event_id: str
    kind: str
    source_system: str
    source_id: str
    actor: str | None
    project: str | None
    summary: str | None
    occurred_at: datetime | None
    captured_at: datetime
    privacy_class: str | None
    memory_item_id: str | None


class TimelineResponse(BaseModel):
    events: list[TimelineEvent]
    total: int
    limit: int
    offset: int


class MemoryItemHit(BaseModel):
    memory_item_id: str
    memory_type: str
    title: str | None
    snippet: str | None
    occurred_at: datetime | None
    source_system: str
    source_id: str
    privacy_class: str
    match_type: Literal["title", "content", "summary"]


class MemorySearchResponse(BaseModel):
    hits: list[MemoryItemHit]
    total: int
    limit: int
    offset: int


class SourceEventView(BaseModel):
    id: str
    kind: str
    source_id: str
    actor: str | None
    project: str | None
    summary: str | None
    occurred_at: datetime | None
    captured_at: datetime
    raw_evidence_ids: list[str]
    refs: list[Any]


class RawEvidenceDescriptor(BaseModel):
    id: str
    source_type: str
    source_id: str
    captured_at: datetime
    occurred_at: datetime | None
    evidence_cutoff_date: datetime | None
    raw_format: str
    is_reference_only: bool
    raw_ref: str | None
    size_bytes: int
    checksum: str
    privacy_class: str


class MemoryItemDetail(BaseModel):
    id: str
    memory_type: str
    source_system: str
    source_id: str
    title: str | None
    content: str | None
    summary: str | None
    topic_ids: list[str]
    project_ids: list[str]
    importance: float | None
    privacy_class: str
    evidence_cutoff_date: datetime | None
    occurred_at: datetime | None
    created_at: datetime
    updated_at: datetime
    metadata: dict[str, Any]
    events: list[SourceEventView]
    evidence: list[RawEvidenceDescriptor]
