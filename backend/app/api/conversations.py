from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db.deps import get_db
from app.models.conversation import Conversation
from app.models.message_record import MessageRecord
from app.schemas.conversation import (
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationSummary,
    MessageResponse,
)

router = APIRouter()


@router.get("/conversations", response_model=ConversationListResponse)
def list_conversations(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    platform: str | None = None,
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    filters = []
    if platform is not None:
        filters.append(Conversation.platform == platform)

    total_query = select(func.count()).select_from(Conversation).where(*filters)
    total = db.scalar(total_query) or 0

    conversations_query = (
        select(Conversation)
        .where(*filters)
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


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: str,
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    role_order = case(
        (MessageRecord.role == "user", 0),
        (MessageRecord.role == "assistant", 1),
        else_=2,
    )
    messages_query = (
        select(MessageRecord)
        .where(MessageRecord.conversation_id == conversation_id)
        .order_by(
            MessageRecord.timestamp.asc().nulls_last(),
            role_order.asc(),
            MessageRecord.source_message_id.asc().nulls_last(),
        )
    )
    messages = db.scalars(messages_query).all()

    return ConversationDetailResponse(
        id=conversation.id,
        platform=conversation.platform,
        source_conversation_id=conversation.source_conversation_id,
        title=conversation.title,
        started_at=conversation.started_at,
        updated_at=conversation.updated_at,
        topic_ids=conversation.topic_ids,
        metadata=conversation.metadata_,
        messages=[MessageResponse.model_validate(message) for message in messages],
    )
