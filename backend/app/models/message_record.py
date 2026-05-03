from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import CheckConstraint, DateTime, Double, ForeignKey, Index, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

_ROLE_CHECK = "role IN ('user', 'assistant')"
_IMPORTANCE_CHECK = "importance IS NULL OR (importance >= 0 AND importance <= 1)"


class MessageRecord(Base):
    __tablename__ = "message_records"
    __table_args__ = (
        CheckConstraint(_ROLE_CHECK, name="ck_message_records_role"),
        CheckConstraint(_IMPORTANCE_CHECK, name="ck_message_records_importance"),
        Index(
            "uq_message_records_conv_source_id",
            "conversation_id",
            "source_message_id",
            unique=True,
            postgresql_where=sa.text("source_message_id IS NOT NULL"),
        ),
        Index("ix_message_records_timestamp", "timestamp"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        Text, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_message_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    topic_ids: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    importance: Mapped[float | None] = mapped_column(Double, nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, server_default="{}")

    conversation: Mapped["Conversation"] = relationship("Conversation", back_populates="messages")
