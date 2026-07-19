"""写入端点请求 / 响应 schema（step-5 §4.3）。

字段级校验失败一律走 FastAPI 默认 422 通道（不引入自定义 handler）。
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class IngestEventBase(BaseModel):
    source_system: str = Field(..., min_length=1)
    source_id: str = Field(..., min_length=1)
    occurred_at: datetime | None = None
    evidence_cutoff_date: datetime | None = None
    privacy_class: Literal["public", "personal", "sensitive", "secret"] = "personal"
    consent_scope: str | None = None
    actor: str | None = None
    project: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    raw_payload: str
    raw_format: Literal["json", "markdown", "html", "text", "binary_ref"]
    raw_payload_encoding: Literal["utf8", "base64"] = "utf8"
    # 服务端原样存进 SourceEvent.entities / refs
    entities: list[dict[str, Any]] = Field(default_factory=list)
    refs: list[dict[str, Any]] = Field(default_factory=list)
    # MemoryItem 派生
    title: str | None = None
    summary: str | None = None
    content: str | None = None
    importance: float | None = Field(None, ge=0, le=1)
    topic_ids: list[str] = Field(default_factory=list)
    project_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_payload_encoding(self) -> "IngestEventBase":
        if self.raw_format == "binary_ref" and self.raw_payload_encoding == "utf8":
            raise ValueError("binary_ref payload must be base64-encoded")
        if self.raw_payload_encoding == "base64":
            try:
                base64.b64decode(self.raw_payload, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ValueError("raw_payload is not valid base64") from exc
        return self

    def payload_bytes(self) -> bytes:
        if self.raw_payload_encoding == "base64":
            return base64.b64decode(self.raw_payload)
        return self.raw_payload.encode("utf-8")


class ReadingSignalIngestRequest(IngestEventBase):
    source_system: Literal["did", "console_tasks", "pce"] = "did"
    signal_type: Literal["exposure", "read", "skip", "save", "feedback"]


class WorkJournalEventIngestRequest(IngestEventBase):
    source_system: Literal["console_tasks", "pce"] = "console_tasks"
    event_type: str = Field(..., min_length=1)


class IngestAck(BaseModel):
    raw_evidence_id: str
    source_event_id: str
    memory_item_id: str
    raw_evidence_status: Literal["created", "reused_same_cutoff"]
    source_event_status: Literal["created", "updated"]
    memory_item_status: Literal["created", "updated"]
