"""RawEvidence — 原始证据层，保存未经解析的 payload 或其磁盘引用。

字段语义：
  occurred_at       源头真实发生时间；由 importer 从原始 payload 提取；不可被其他字段回填。
  captured_at       PCE 写入主库时间；DB server-side now()；importer 不得覆盖。
  evidence_cutoff_date  平台导出文件的导出时间；importer 从 manifest/文件名提取；缺失落 null。

开放枚举推荐值（不在 DB 层 CHECK，仅文档与 enums.py 登记）：
  source_type:   ai_conversation / mb_payload / lp_episode / did_event / task_event / diary
  source_system: gemini_web / chatgpt / claude / did / console_tasks / pce
"""

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Index, Text
from sqlalchemy import DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from app.db.base import Base


class RawEvidence(Base):
    __tablename__ = "raw_evidence"
    __table_args__ = (
        # 两个 partial unique index 替代普通复合 UNIQUE：
        # PostgreSQL 普通 UNIQUE 将 NULL 视为不等，需 partial index 保证 NULL cutoff 也幂等。
        Index("uq_raw_evidence_system_id_cutoff", "source_system", "source_id", "evidence_cutoff_date",
              unique=True, postgresql_where=text("evidence_cutoff_date IS NOT NULL")),
        Index("uq_raw_evidence_system_id_null_cutoff", "source_system", "source_id",
              unique=True, postgresql_where=text("evidence_cutoff_date IS NULL")),
        # checksum 不再承担 UNIQUE 约束（migration 0004 已放宽）；仅保留非唯一索引供内容查询。
        Index("ix_raw_evidence_checksum", "checksum"),
        CheckConstraint("(raw_body IS NULL) <> (raw_ref IS NULL)", name="ck_raw_evidence_body_xor_ref"),
        CheckConstraint("is_reference_only = (raw_ref IS NOT NULL)", name="ck_raw_evidence_ref_flag_consistent"),
        CheckConstraint("raw_format IN ('json','markdown','html','text','binary_ref')", name="ck_raw_evidence_raw_format"),
        CheckConstraint("privacy_class IN ('public','personal','sensitive','secret')", name="ck_raw_evidence_privacy_class"),
        Index("ix_raw_evidence_source", "source_system", "source_id"),
        Index("ix_raw_evidence_captured_at", "captured_at"),
        Index("ix_raw_evidence_occurred_at", "occurred_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_system: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[str] = mapped_column(Text, nullable=False)
    conversation_kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    captured_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    occurred_at: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=True)
    evidence_cutoff_date: Mapped[object] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_format: Mapped[str] = mapped_column(Text, nullable=False)
    is_reference_only: Mapped[bool] = mapped_column(Boolean, nullable=False)
    raw_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    schema_version: Mapped[str] = mapped_column(Text, nullable=False)
    privacy_class: Mapped[str] = mapped_column(Text, nullable=False)
    consent_scope: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, server_default=text("'{}'"))
