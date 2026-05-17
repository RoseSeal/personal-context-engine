from pydantic import BaseModel


class TopicSummary(BaseModel):
    id: str
    name: str
    description: str | None
    conversation_count: int


class TopicListResponse(BaseModel):
    topics: list[TopicSummary]
