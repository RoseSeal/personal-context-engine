"""create core tables

Revision ID: 0001
Revises:
Create Date: 2026-04-23

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "raw_archive_items",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.CheckConstraint(
            "platform IN ('chatgpt', 'claude', 'gemini_web', 'cli', 'manual')",
            name="ck_raw_archive_items_platform",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("checksum"),
    )

    op.create_table(
        "conversations",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("source_conversation_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_archive_id", sa.Text(), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.CheckConstraint(
            "platform IN ('chatgpt', 'claude', 'gemini_web', 'cli', 'manual')",
            name="ck_conversations_platform",
        ),
        sa.ForeignKeyConstraint(["raw_archive_id"], ["raw_archive_items.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("platform", "source_conversation_id", name="uq_conversations_platform_source_id"),
    )
    op.create_index("ix_conversations_raw_archive_id", "conversations", ["raw_archive_id"])

    op.create_table(
        "message_records",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("conversation_id", sa.Text(), nullable=False),
        sa.Column("source_message_id", sa.Text(), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("topic_ids", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("importance", sa.Double(), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_message_records_role"),
        sa.CheckConstraint(
            "importance IS NULL OR (importance >= 0 AND importance <= 1)",
            name="ck_message_records_importance",
        ),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_message_records_conversation_id", "message_records", ["conversation_id"])
    op.create_index("ix_message_records_timestamp", "message_records", ["timestamp"])
    op.create_index(
        "uq_message_records_conv_source_id",
        "message_records",
        ["conversation_id", "source_message_id"],
        unique=True,
        postgresql_where=sa.text("source_message_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_message_records_conv_source_id", table_name="message_records")
    op.drop_index("ix_message_records_timestamp", table_name="message_records")
    op.drop_index("ix_message_records_conversation_id", table_name="message_records")
    op.drop_table("message_records")
    op.drop_index("ix_conversations_raw_archive_id", table_name="conversations")
    op.drop_table("conversations")
    op.drop_table("raw_archive_items")
