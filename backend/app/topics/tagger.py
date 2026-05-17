from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.conversation import Conversation
from app.models.message_record import MessageRecord
from app.models.topic import Topic
from app.topics.config import TOPIC_DEFINITIONS, TopicDefinition


@dataclass(frozen=True)
class TaggingResult:
    total: int
    tagged: int
    untagged: int


def match_topic_ids(full_text: str, topics: list[TopicDefinition]) -> list[str]:
    normalized = full_text.lower()
    matched = []
    for topic in topics:
        if any(keyword.lower() in normalized for keyword in topic.keywords):
            matched.append(topic.id)
    return matched


def upsert_topics(db: Session, topics: list[TopicDefinition] | None = None) -> int:
    definitions = topics or TOPIC_DEFINITIONS
    try:
        for topic in definitions:
            statement = (
                insert(Topic)
                .values(
                    id=topic.id,
                    name=topic.name,
                    description=topic.description,
                    keywords=topic.keywords,
                )
                .on_conflict_do_update(
                    index_elements=[Topic.id],
                    set_={
                        "name": topic.name,
                        "description": topic.description,
                        "keywords": topic.keywords,
                    },
                )
            )
            db.execute(statement)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return len(definitions)


def tag_conversations(db: Session, dry_run: bool = False) -> TaggingResult:
    try:
        topic_definitions = _topic_definitions_for_tagging(db, dry_run)
        conversations = db.scalars(select(Conversation)).all()

        tagged = 0
        untagged = 0
        for conversation in conversations:
            message_contents = db.scalars(
                select(MessageRecord.content).where(MessageRecord.conversation_id == conversation.id)
            ).all()
            full_text = " ".join([conversation.title or "", *message_contents])
            matched_ids = match_topic_ids(full_text, topic_definitions)
            if matched_ids:
                tagged += 1
            else:
                untagged += 1

            if dry_run:
                continue

            db.execute(
                update(Conversation)
                .where(Conversation.id == conversation.id)
                .values(topic_ids=matched_ids)
            )
            db.execute(
                update(MessageRecord)
                .where(MessageRecord.conversation_id == conversation.id)
                .values(topic_ids=matched_ids)
            )

        if not dry_run:
            db.commit()

        return TaggingResult(total=len(conversations), tagged=tagged, untagged=untagged)
    except Exception:
        db.rollback()
        raise


def _topic_definitions_for_tagging(db: Session, dry_run: bool) -> list[TopicDefinition]:
    if dry_run:
        return TOPIC_DEFINITIONS

    topics = db.scalars(select(Topic).order_by(Topic.id.asc())).all()
    return [
        TopicDefinition(
            id=topic.id,
            name=topic.name,
            description=topic.description,
            keywords=topic.keywords,
        )
        for topic in topics
    ]
