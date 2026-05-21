"""v0.2 schema: add raw_evidence, source_event, memory_item

Revision ID: 0003
Revises: 0002
Create Date: 2026-05-21

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "raw_evidence",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("source_system", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("conversation_kind", sa.Text(), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evidence_cutoff_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_format", sa.Text(), nullable=False),
        sa.Column("is_reference_only", sa.Boolean(), nullable=False),
        sa.Column("raw_body", sa.Text(), nullable=True),
        sa.Column("raw_ref", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Text(), nullable=False),
        sa.Column("privacy_class", sa.Text(), nullable=False),
        sa.Column("consent_scope", sa.Text(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'")),
        sa.CheckConstraint("(raw_body IS NULL) <> (raw_ref IS NULL)", name="ck_raw_evidence_body_xor_ref"),
        sa.CheckConstraint("is_reference_only = (raw_ref IS NOT NULL)", name="ck_raw_evidence_ref_flag_consistent"),
        sa.CheckConstraint("raw_format IN ('json','markdown','html','text','binary_ref')", name="ck_raw_evidence_raw_format"),
        sa.CheckConstraint("privacy_class IN ('public','personal','sensitive','secret')", name="ck_raw_evidence_privacy_class"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("checksum", name="uq_raw_evidence_checksum"),
    )
    op.create_index("ix_raw_evidence_source", "raw_evidence", ["source_system", "source_id"])
    op.create_index("ix_raw_evidence_captured_at", "raw_evidence", ["captured_at"])
    # 两个 partial unique index 共同替代普通复合唯一约束：
    # PostgreSQL 普通 UNIQUE 允许多条 (sys, id, NULL) 并存，需用 partial index 保证 NULL cutoff 也幂等。
    op.create_index(
        "uq_raw_evidence_system_id_cutoff",
        "raw_evidence",
        ["source_system", "source_id", "evidence_cutoff_date"],
        unique=True,
        postgresql_where=sa.text("evidence_cutoff_date IS NOT NULL"),
    )
    op.create_index(
        "uq_raw_evidence_system_id_null_cutoff",
        "raw_evidence",
        ["source_system", "source_id"],
        unique=True,
        postgresql_where=sa.text("evidence_cutoff_date IS NULL"),
    )
    op.create_index("ix_raw_evidence_occurred_at", "raw_evidence", ["occurred_at"])

    op.create_table(
        "source_event",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("raw_evidence_ids", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("source_system", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=True),
        sa.Column("project", sa.Text(), nullable=True),
        sa.Column("topic_ids", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("entities", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("refs", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_system", "source_id", name="uq_source_event_system_id"),
    )
    op.create_index("ix_source_event_kind", "source_event", ["kind"])
    op.create_index("ix_source_event_occurred_at", "source_event", ["occurred_at"])
    op.create_index("ix_source_event_captured_at", "source_event", ["captured_at"])
    op.create_index("ix_source_event_raw_evidence_ids", "source_event", ["raw_evidence_ids"], postgresql_using="gin")

    op.create_table(
        "memory_item",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("raw_evidence_ids", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("source_event_ids", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("memory_type", sa.Text(), nullable=False),
        sa.Column("source_system", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("topic_ids", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("project_ids", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("importance", sa.Double(), nullable=True),
        sa.Column("privacy_class", sa.Text(), nullable=False),
        sa.Column("evidence_cutoff_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'")),
        sa.CheckConstraint(
            "importance IS NULL OR (importance >= 0 AND importance <= 1)",
            name="ck_memory_item_importance",
        ),
        sa.CheckConstraint(
            "privacy_class IN ('public','personal','sensitive','secret')",
            name="ck_memory_item_privacy_class",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_system", "source_id", name="uq_memory_item_system_id"),
    )
    op.create_index("ix_memory_item_memory_type", "memory_item", ["memory_type"])
    op.create_index("ix_memory_item_occurred_at", "memory_item", ["occurred_at"])
    op.create_index("ix_memory_item_source", "memory_item", ["source_system", "source_id"])
    op.create_index("ix_memory_item_topic_ids", "memory_item", ["topic_ids"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_memory_item_topic_ids", table_name="memory_item")
    op.drop_index("ix_memory_item_source", table_name="memory_item")
    op.drop_index("ix_memory_item_occurred_at", table_name="memory_item")
    op.drop_index("ix_memory_item_memory_type", table_name="memory_item")
    op.drop_table("memory_item")

    op.drop_index("ix_source_event_raw_evidence_ids", table_name="source_event")
    op.drop_index("ix_source_event_captured_at", table_name="source_event")
    op.drop_index("ix_source_event_occurred_at", table_name="source_event")
    op.drop_index("ix_source_event_kind", table_name="source_event")
    op.drop_table("source_event")

    op.drop_index("uq_raw_evidence_system_id_null_cutoff", table_name="raw_evidence")
    op.drop_index("uq_raw_evidence_system_id_cutoff", table_name="raw_evidence")
    op.drop_index("ix_raw_evidence_occurred_at", table_name="raw_evidence")
    op.drop_index("ix_raw_evidence_captured_at", table_name="raw_evidence")
    op.drop_index("ix_raw_evidence_source", table_name="raw_evidence")
    op.drop_table("raw_evidence")
