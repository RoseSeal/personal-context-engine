from datetime import datetime

from pydantic import BaseModel


class TopicSummary(BaseModel):
    id: str
    name: str
    description: str | None
    conversation_count: int


class TopicListResponse(BaseModel):
    topics: list[TopicSummary]


class MemoryTopicSummary(BaseModel):
    id: str
    name: str
    description: str | None
    memory_item_count: int


class MemoryTopicListResponse(BaseModel):
    topics: list[MemoryTopicSummary]


class TopicMemoryItemHit(BaseModel):
    memory_item_id: str
    memory_type: str
    title: str | None
    snippet: str | None
    occurred_at: datetime | None
    source_system: str
    source_id: str
    privacy_class: str


class TopicMemoryItemsResponse(BaseModel):
    items: list[TopicMemoryItemHit]
    total: int
    limit: int
    offset: int

