from dataclasses import dataclass, field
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


@dataclass(frozen=True)
class ParsedTurn:
    """v0.2 单条 conversation turn（ChatGPT / Claude importer 中间体）。

    source_id 跨 ParsedConversationV2 全局唯一（平台 message id 派生）。
    role 严格 "user" | "assistant"；其他角色在解析层跳过。
    """

    source_id: str
    occurred_at: datetime | None
    role: str
    content: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class ParsedConversationV2:
    """v0.2 conversation 粒度中间体；由 MemoryItem 聚合多轮。

    raw_payload 是该 conversation 在导出 JSON 中对应 dict 的
    json.dumps(..., ensure_ascii=False, sort_keys=True) UTF-8 bytes，
    保证跨次导出 checksum 稳定（step-3 §8）。
    """

    source_id: str
    title: str | None
    started_at: datetime | None
    updated_at: datetime | None
    turns: list[ParsedTurn]
    raw_payload: bytes
    raw_format: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class ParsedActivity:
    """v0.2 单条 Gemini Web Takeout activity，对应一条 user prompt + 可选 assistant 响应。

    字段语义：
      source_id           稳定 hash；同一 activity 跨次导出保持一致（含 account_label 前缀时）。
      occurred_at         activity 时间戳；UTC。
      user_content        用户 prompt 正文（已剥 Prompted 前缀、attachment 行等）。
      assistant_content   助手响应正文；纯生成图或无响应时为 None。
      raw_html_fragment   outer-cell 子树的稳定 UTF-8 字节串，用于 RawEvidence payload。
      attachments         资源 href/src 去重列表。
      generated_image_count  生成图数量（来自 "N generated images." 行）。
      attached_file_count    用户上传文件数（来自 "Attached N files." 行）。
      metadata            importer 附加字段：activity_index、account_label 等。
    """

    source_id: str
    occurred_at: datetime
    user_content: str
    assistant_content: str | None
    raw_html_fragment: bytes
    attachments: list[str]
    generated_image_count: int
    attached_file_count: int
    metadata: dict[str, Any]
