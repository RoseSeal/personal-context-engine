from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class SearchResultItem(BaseModel):
    conversation_id: str
    title: str | None
    platform: str
    started_at: datetime | None
    updated_at: datetime | None
    match_type: Literal["title", "content"]
    snippet: str | None
    message_id: str | None


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResultItem]
    total: int
