from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    platform: str
    source_conversation_id: str
    title: str | None
    started_at: datetime | None
    updated_at: datetime | None
    topic_ids: list[str]


class ConversationListResponse(BaseModel):
    items: list[ConversationSummary]
    total: int
    page: int
    page_size: int


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    timestamp: datetime | None
    source_message_id: str | None
    topic_ids: list[str]


class ConversationDetailResponse(BaseModel):
    id: str
    platform: str
    source_conversation_id: str
    title: str | None
    started_at: datetime | None
    updated_at: datetime | None
    topic_ids: list[str]
    metadata: dict[str, Any]
    messages: list[MessageResponse]
