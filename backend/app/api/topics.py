from collections import Counter
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.deps import get_db
from app.models.conversation import Conversation
from app.models.topic import Topic
from app.schemas.conversation import ConversationListResponse, ConversationSummary
from app.schemas.topic import TopicListResponse, TopicSummary

router = APIRouter()


@router.get("/topics", response_model=TopicListResponse)
def list_topics(db: Session = Depends(get_db)) -> TopicListResponse:
    topics = db.scalars(select(Topic)).all()
    topic_counts = _conversation_counts_by_topic(db)

    summaries = [
        TopicSummary(
            id=topic.id,
            name=topic.name,
            description=topic.description,
            conversation_count=topic_counts[topic.id],
        )
        for topic in topics
    ]
    summaries.sort(key=lambda topic: (-topic.conversation_count, topic.name))
    return TopicListResponse(topics=summaries)


@router.get("/topics/{topic_id}/conversations", response_model=ConversationListResponse)
def list_topic_conversations(
    topic_id: str,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    topic = db.get(Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="Topic not found")

    filter_clause = Conversation.topic_ids.contains([topic_id])
    total_query = select(func.count()).select_from(Conversation).where(filter_clause)
    total = db.scalar(total_query) or 0

    conversations_query = (
        select(Conversation)
        .where(filter_clause)
        .order_by(Conversation.updated_at.desc().nulls_last())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    conversations = db.scalars(conversations_query).all()

    return ConversationListResponse(
        items=[ConversationSummary.model_validate(conversation) for conversation in conversations],
        total=total,
        page=page,
        page_size=page_size,
    )


def _conversation_counts_by_topic(db: Session) -> Counter[str]:
    topic_ids = db.scalars(select(Conversation.topic_ids)).all()
    counts: Counter[str] = Counter()
    for ids in topic_ids:
        counts.update(ids)
    return counts
