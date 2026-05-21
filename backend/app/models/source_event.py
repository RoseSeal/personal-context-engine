"""SourceEvent — 解析后的业务事件层，聚合一条或多条 RawEvidence。

字段语义：
  occurred_at  源头真实发生时间；importer 提取。
  captured_at  PCE 写入主库时间；DB server-side now()。
  topic_ids    step-6 写入实际值；step-1 初始为空数组。

开放枚举推荐值（不在 DB 层 CHECK，仅文档与 enums.py 登记）：
  kind: conversation_turn / gemini_activity / reading_signal / work_journal_event
  source_system: gemini_web / chatgpt / claude / did / console_tasks / pce
"""

from sqlalchemy import DateTime, Index, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from app.db.base import Base


class SourceEvent(Base):
    __tablename__ = "source_event"
    __table_args__ = (
        UniqueConstraint("source_system", "source_id", name="uq_source_event_system_id"),
        Index("ix_source_event_kind", "kind"),
        Index("ix_source_event_occurred_at", "occurred_at"),
        Index("ix_source_event_captured_at", "captured_at"),
        Index("ix_source_event_raw_evidence_ids", "raw_evidence_ids", postgresql_using="gin"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    raw_evidence_ids: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    source_system: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str | None] = mapped_column(Text, nullable=True)
    project: Mapped[str | None] = mapped_column(Text, nullable=True)
    topic_ids: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    occurred_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=True)
    captured_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    entities: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'"))
    refs: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'"))
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, server_default=text("'{}'"))
