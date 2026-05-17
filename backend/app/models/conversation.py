from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

_PLATFORM_CHECK = "platform IN ('chatgpt', 'claude', 'gemini_web', 'cli', 'manual')"


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(_PLATFORM_CHECK, name="ck_conversations_platform"),
        UniqueConstraint("platform", "source_conversation_id", name="uq_conversations_platform_source_id"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    source_conversation_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_archive_id: Mapped[str] = mapped_column(
        Text, ForeignKey("raw_archive_items.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    topic_ids: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, server_default="{}")

    messages: Mapped[list] = relationship("MessageRecord", back_populates="conversation")
