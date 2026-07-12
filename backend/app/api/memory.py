"""Memory 只读 API：timeline / search / items detail。"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import any_, case, func, nulls_last, select
from sqlalchemy.orm import Session

from app.db.deps import get_db
from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent
from app.schemas.memory import (
    MemoryItemDetail,
    MemoryItemHit,
    MemorySearchResponse,
    RawEvidenceDescriptor,
    SourceEventView,
    TimelineEvent,
    TimelineResponse,
)

router = APIRouter(prefix="/memory")

_PRIVACY_SEVERITY = case(
    (RawEvidence.privacy_class == "public", 0),
    (RawEvidence.privacy_class == "personal", 1),
    (RawEvidence.privacy_class == "sensitive", 2),
    (RawEvidence.privacy_class == "secret", 3),
    else_=None,
)


def _derived_privacy_class_subquery():
    """source_event 的有效 privacy_class：关联 raw_evidence 中最严格一档。"""
    max_severity = (
        select(func.max(_PRIVACY_SEVERITY))
        .where(RawEvidence.id == any_(SourceEvent.raw_evidence_ids))
        .correlate(SourceEvent)
        .scalar_subquery()
    )
    return case(
        (max_severity == 0, "public"),
        (max_severity == 1, "personal"),
        (max_severity == 2, "sensitive"),
        (max_severity == 3, "secret"),
        else_=None,
    )


def _escape_ilike(q: str) -> str:
    """转义 ILIKE 特殊字符，字面量匹配：先 \\ 再 % 再 _。"""
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(content: str, query: str) -> str:
    position = content.lower().find(query.lower())
    if position < 0:
        return content[:200]
    start = max(0, position - 100)
    end = min(len(content), position + len(query) + 100)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(content) else ""
    return f"{prefix}{content[start:end]}{suffix}"


@router.get("/timeline", response_model=TimelineResponse)
def get_timeline(
    db: Annotated[Session, Depends(get_db)],
    source_system: Annotated[str | None, Query()] = None,
    kind: Annotated[str | None, Query()] = None,
    project: Annotated[str | None, Query()] = None,
    privacy_class: Annotated[str | None, Query()] = None,
    occurred_from: Annotated[datetime | None, Query()] = None,
    occurred_to: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TimelineResponse:
    derived_privacy = _derived_privacy_class_subquery()

    stmt = select(SourceEvent, derived_privacy.label("derived_privacy_class"))

    if source_system is not None:
        stmt = stmt.where(SourceEvent.source_system == source_system)
    if kind is not None:
        stmt = stmt.where(SourceEvent.kind == kind)
    if project is not None:
        stmt = stmt.where(SourceEvent.project == project)
    if privacy_class is not None:
        stmt = stmt.where(derived_privacy == privacy_class)

    if occurred_from is not None or occurred_to is not None:
        stmt = stmt.where(SourceEvent.occurred_at.is_not(None))
        if occurred_from is not None:
            stmt = stmt.where(SourceEvent.occurred_at >= occurred_from)
        if occurred_to is not None:
            stmt = stmt.where(SourceEvent.occurred_at <= occurred_to)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = db.execute(count_stmt).scalar_one()

    stmt = (
        stmt.order_by(
            nulls_last(SourceEvent.occurred_at.desc()),
            SourceEvent.captured_at.desc(),
            SourceEvent.id.asc(),
        )
        .limit(limit)
        .offset(offset)
    )
    rows = db.execute(stmt).all()

    event_ids = [row[0].id for row in rows]
    memory_item_map: dict[str, str] = {}
    if event_ids:
        # joins_implicitly：unnest 与 memory_item 是隐式 LATERAL 关联，
        # 抑制 SQLAlchemy 对该模式的 cartesian product 误报。
        unnest_col = (
            func.unnest(MemoryItem.source_event_ids)
            .table_valued("event_id", joins_implicitly=True)
            .render_derived()
        )
        map_stmt = (
            select(MemoryItem.id, unnest_col.c.event_id)
            .select_from(MemoryItem, unnest_col)
            .where(unnest_col.c.event_id.in_(event_ids))
            .order_by(MemoryItem.id.asc())
        )
        for mi_id, ev_id in db.execute(map_stmt).all():
            if ev_id not in memory_item_map:
                memory_item_map[ev_id] = mi_id

    events: list[TimelineEvent] = []
    for se, derived_pc in rows:
        events.append(
            TimelineEvent(
                source_event_id=se.id,
                kind=se.kind,
                source_system=se.source_system,
                source_id=se.source_id,
                actor=se.actor,
                project=se.project,
                summary=se.summary,
                occurred_at=se.occurred_at,
                captured_at=se.captured_at,
                privacy_class=derived_pc,
                memory_item_id=memory_item_map.get(se.id),
            )
        )

    return TimelineResponse(events=events, total=total, limit=limit, offset=offset)


@router.get("/search", response_model=MemorySearchResponse)
def search_memory(
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str, Query()],
    memory_type: Annotated[str | None, Query()] = None,
    source_system: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MemorySearchResponse:
    stripped = q.strip()
    if not stripped:
        raise HTTPException(status_code=422, detail="Search query must not be blank")

    pattern = f"%{_escape_ilike(stripped)}%"

    conditions = []
    base_filters = []
    if memory_type is not None:
        base_filters.append(MemoryItem.memory_type == memory_type)
    if source_system is not None:
        base_filters.append(MemoryItem.source_system == source_system)

    title_stmt = select(MemoryItem).where(
        MemoryItem.title.ilike(pattern, escape="\\"),
        *base_filters,
    )
    content_stmt = select(MemoryItem).where(
        MemoryItem.content.ilike(pattern, escape="\\"),
        *base_filters,
    )
    summary_stmt = select(MemoryItem).where(
        MemoryItem.summary.ilike(pattern, escape="\\"),
        *base_filters,
    )

    title_rows = db.execute(title_stmt).scalars().all()
    content_rows = db.execute(content_stmt).scalars().all()
    summary_rows = db.execute(summary_stmt).scalars().all()

    # 优先级 title > content > summary，先写入者保留
    hits_by_id: dict[str, tuple[MemoryItem, Literal["title", "content", "summary"]]] = {}
    for item in title_rows:
        hits_by_id[item.id] = (item, "title")
    for item in content_rows:
        if item.id not in hits_by_id:
            hits_by_id[item.id] = (item, "content")
    for item in summary_rows:
        if item.id not in hits_by_id:
            hits_by_id[item.id] = (item, "summary")

    def sort_key(pair: tuple[MemoryItem, str]) -> tuple:
        item, _ = pair
        # None occurred_at 排在后面（NULLS LAST 语义）
        occurred = item.occurred_at
        return (
            occurred is None,
            -(occurred.timestamp() if occurred is not None else 0),
            -(item.updated_at.timestamp() if item.updated_at is not None else 0),
            item.id,
        )

    sorted_hits = sorted(hits_by_id.values(), key=sort_key)
    total = len(sorted_hits)
    page = sorted_hits[offset : offset + limit]

    results: list[MemoryItemHit] = []
    for item, match_type in page:
        if match_type == "title":
            snippet = None
        elif match_type == "content":
            snippet = _snippet(item.content or "", stripped)
        else:
            snippet = _snippet(item.summary or "", stripped)
        results.append(
            MemoryItemHit(
                memory_item_id=item.id,
                memory_type=item.memory_type,
                title=item.title,
                snippet=snippet,
                occurred_at=item.occurred_at,
                source_system=item.source_system,
                source_id=item.source_id,
                privacy_class=item.privacy_class,
                match_type=match_type,
            )
        )

    return MemorySearchResponse(hits=results, total=total, limit=limit, offset=offset)


@router.get("/items/{item_id}", response_model=MemoryItemDetail)
def get_memory_item(
    item_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> MemoryItemDetail:
    item = db.get(MemoryItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Memory item not found")

    events_by_id: dict[str, SourceEvent] = {}
    if item.source_event_ids:
        se_rows = db.execute(
            select(SourceEvent).where(SourceEvent.id.in_(item.source_event_ids))
        ).scalars().all()
        events_by_id = {se.id: se for se in se_rows}

    ordered_events: list[SourceEventView] = []
    evidence_id_set: set[str] = set(item.raw_evidence_ids or [])
    for se_id in item.source_event_ids or []:
        se = events_by_id.get(se_id)
        if se is None:
            continue
        ordered_events.append(
            SourceEventView(
                id=se.id,
                kind=se.kind,
                source_id=se.source_id,
                actor=se.actor,
                project=se.project,
                summary=se.summary,
                occurred_at=se.occurred_at,
                captured_at=se.captured_at,
                raw_evidence_ids=list(se.raw_evidence_ids or []),
                refs=list(se.refs or []),
            )
        )
        for eid in se.raw_evidence_ids or []:
            evidence_id_set.add(eid)

    evidence_list: list[RawEvidenceDescriptor] = []
    if evidence_id_set:
        re_rows = db.execute(
            select(RawEvidence)
            .where(RawEvidence.id.in_(evidence_id_set))
            .order_by(RawEvidence.id.asc())
        ).scalars().all()
        for re in re_rows:
            evidence_list.append(
                RawEvidenceDescriptor(
                    id=re.id,
                    source_type=re.source_type,
                    source_id=re.source_id,
                    captured_at=re.captured_at,
                    occurred_at=re.occurred_at,
                    evidence_cutoff_date=re.evidence_cutoff_date,
                    raw_format=re.raw_format,
                    is_reference_only=re.is_reference_only,
                    raw_ref=re.raw_ref,
                    size_bytes=re.size_bytes,
                    checksum=re.checksum,
                    privacy_class=re.privacy_class,
                )
            )

    return MemoryItemDetail(
        id=item.id,
        memory_type=item.memory_type,
        source_system=item.source_system,
        source_id=item.source_id,
        title=item.title,
        content=item.content,
        summary=item.summary,
        topic_ids=list(item.topic_ids or []),
        project_ids=list(item.project_ids or []),
        importance=item.importance,
        privacy_class=item.privacy_class,
        evidence_cutoff_date=item.evidence_cutoff_date,
        occurred_at=item.occurred_at,
        created_at=item.created_at,
        updated_at=item.updated_at,
        metadata=dict(item.metadata_ or {}),
        events=ordered_events,
        evidence=evidence_list,
    )
