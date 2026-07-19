"""v0.2 Topic 只读端点。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.deps import get_db
from app.models.memory_item import MemoryItem
from app.models.topic import Topic
from app.schemas.topic import (
    MemoryTopicListResponse,
    MemoryTopicSummary,
    TopicMemoryItemHit,
    TopicMemoryItemsResponse,
)

router = APIRouter()


@router.get("/memory/topics", response_model=MemoryTopicListResponse)
def list_memory_topics(
    db: Annotated[Session, Depends(get_db)],
) -> MemoryTopicListResponse:
    """返回全部 Topic 及其关联的 MemoryItem 数量。"""
    unnested_topic_id = func.unnest(MemoryItem.topic_ids).label("topic_id")
    memory_item_count = func.count().label("memory_item_count")

    count_rows = db.execute(
        select(unnested_topic_id, memory_item_count)
        .select_from(MemoryItem)
        .group_by(unnested_topic_id)
    ).all()
    counts_by_topic_id = {
        row.topic_id: row.memory_item_count for row in count_rows
    }

    topics = db.scalars(select(Topic)).all()
    summaries = [
        MemoryTopicSummary(
            id=topic.id,
            name=topic.name,
            description=topic.description,
            memory_item_count=counts_by_topic_id.get(topic.id, 0),
        )
        for topic in topics
    ]
    summaries.sort(key=lambda topic: (-topic.memory_item_count, topic.name))

    return MemoryTopicListResponse(topics=summaries)


@router.get(
    "/memory/topics/{topic_id}/items",
    response_model=TopicMemoryItemsResponse,
)
def list_topic_memory_items(
    topic_id: str,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TopicMemoryItemsResponse:
    """返回指定 Topic 关联的 MemoryItem。"""
    if db.get(Topic, topic_id) is None:
        raise HTTPException(status_code=404, detail="Topic not found")

    topic_filter = MemoryItem.topic_ids.contains([topic_id])
    total = db.scalar(
        select(func.count()).select_from(MemoryItem).where(topic_filter)
    )
    memory_items = db.scalars(
        select(MemoryItem)
        .where(topic_filter)
        .order_by(
            MemoryItem.occurred_at.desc().nulls_last(),
            MemoryItem.updated_at.desc(),
            MemoryItem.id.asc(),
        )
        .limit(limit)
        .offset(offset)
    ).all()

    items = [
        TopicMemoryItemHit(
            memory_item_id=memory_item.id,
            memory_type=memory_item.memory_type,
            title=memory_item.title,
            snippet=(
                memory_item.summary[:200]
                if memory_item.summary is not None
                else None
            ),
            occurred_at=memory_item.occurred_at,
            source_system=memory_item.source_system,
            source_id=memory_item.source_id,
            privacy_class=memory_item.privacy_class,
        )
        for memory_item in memory_items
    ]

    return TopicMemoryItemsResponse(
        items=items,
        total=total or 0,
        limit=limit,
        offset=offset,
    )

