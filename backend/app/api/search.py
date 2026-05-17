from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, select
from sqlalchemy.orm import Session

from app.db.deps import get_db
from app.models.conversation import Conversation
from app.models.message_record import MessageRecord
from app.schemas.search import SearchResponse, SearchResultItem

router = APIRouter()


@router.get("/search", response_model=SearchResponse)
def search(
    q: str,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
) -> SearchResponse:
    query = q.strip()
    if not query:
        raise HTTPException(status_code=422, detail="Search query must not be blank")

    pattern = f"%{query}%"
    title_results = _title_matches(db, pattern)
    content_results = _content_matches(db, pattern, query)

    merged: dict[str, SearchResultItem] = {}
    for item in title_results:
        merged[item.conversation_id] = item
    for item in content_results:
        merged.setdefault(item.conversation_id, item)

    results = sorted(
        merged.values(),
        key=lambda item: (item.updated_at is not None, item.updated_at or datetime.min),
        reverse=True,
    )
    total = len(results)
    return SearchResponse(query=query, results=results[offset : offset + limit], total=total)


def _title_matches(db: Session, pattern: str) -> list[SearchResultItem]:
    statement = (
        select(Conversation)
        .where(Conversation.title.ilike(pattern))
        .order_by(Conversation.updated_at.desc().nulls_last())
    )
    conversations = db.scalars(statement).all()
    return [
        SearchResultItem(
            conversation_id=conversation.id,
            title=conversation.title,
            platform=conversation.platform,
            started_at=conversation.started_at,
            updated_at=conversation.updated_at,
            match_type="title",
            snippet=None,
            message_id=None,
        )
        for conversation in conversations
    ]


def _content_matches(db: Session, pattern: str, query: str) -> list[SearchResultItem]:
    role_order = case(
        (MessageRecord.role == "user", 0),
        (MessageRecord.role == "assistant", 1),
        else_=2,
    )
    statement = (
        select(Conversation, MessageRecord)
        .join(MessageRecord, MessageRecord.conversation_id == Conversation.id)
        .where(MessageRecord.content.ilike(pattern))
        .distinct(Conversation.id)
        .order_by(
            Conversation.id.asc(),
            MessageRecord.timestamp.asc().nulls_last(),
            role_order.asc(),
            MessageRecord.source_message_id.asc().nulls_last(),
        )
    )
    rows = db.execute(statement).all()

    results = []
    for conversation, message in rows:
        results.append(
            SearchResultItem(
                conversation_id=conversation.id,
                title=conversation.title,
                platform=conversation.platform,
                started_at=conversation.started_at,
                updated_at=conversation.updated_at,
                match_type="content",
                snippet=_snippet(message.content, query),
                message_id=message.id,
            )
        )
    return results


def _snippet(content: str, query: str) -> str:
    position = content.lower().find(query.lower())
    if position < 0:
        return content[:200]
    start = max(0, position - 100)
    end = min(len(content), position + len(query) + 100)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(content) else ""
    return f"{prefix}{content[start:end]}{suffix}"
