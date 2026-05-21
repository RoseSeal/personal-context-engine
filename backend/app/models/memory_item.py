"""MemoryItem — 加工后的记忆层，可聚合多条 RawEvidence 与 SourceEvent。

字段语义：
  occurred_at           源头真实发生时间。
  created_at / updated_at  PCE 写入/更新时间；DB server-side now()。
  evidence_cutoff_date  取自聚合 RawEvidence 中最新 cutoff。
  topic_ids / project_ids  step-6 写入实际值；step-1 初始为空数组。

开放枚举推荐值（不在 DB 层 CHECK，仅文档与 enums.py 登记）：
  memory_type:   conversation / diary_entry / reading_signal / work_journal / personal_record
  source_system: gemini_web / chatgpt / claude / did / console_tasks / pce
"""

from sqlalchemy import CheckConstraint, DateTime, Double, Index, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from app.db.base import Base


class MemoryItem(Base):
    __tablename__ = "memory_item"
    __table_args__ = (
        UniqueConstraint("source_system", "source_id", name="uq_memory_item_system_id"),
        CheckConstraint(
            "importance IS NULL OR (importance >= 0 AND importance <= 1)",
            name="ck_memory_item_importance",
        ),
        CheckConstraint(
            "privacy_class IN ('public','personal','sensitive','secret')",
            name="ck_memory_item_privacy_class",
        ),
        Index("ix_memory_item_memory_type", "memory_type"),
        Index("ix_memory_item_occurred_at", "occurred_at"),
        Index("ix_memory_item_source", "source_system", "source_id"),
        Index("ix_memory_item_topic_ids", "topic_ids", postgresql_using="gin"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    raw_evidence_ids: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    source_event_ids: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    memory_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_system: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    topic_ids: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    project_ids: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    importance: Mapped[float | None] = mapped_column(Double, nullable=True)
    privacy_class: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_cutoff_date: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=True)
    occurred_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, server_default=text("'{}'"))
