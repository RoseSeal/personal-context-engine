from dataclasses import dataclass
from datetime import datetime
from typing import Any


class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedMessage:
    source_message_id: str | None
    role: str
    content: str
    timestamp: datetime | None
    metadata: dict[str, Any]


@dataclass(frozen=True)
class ParsedConversation:
    source_conversation_id: str
    title: str | None
    started_at: datetime | None
    updated_at: datetime | None
    messages: list[ParsedMessage]
    metadata: dict[str, Any]


@dataclass(frozen=True)
class ParseResult:
    conversations: list[ParsedConversation]
    raw_payload: Any
    source_filename: str
