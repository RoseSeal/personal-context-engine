"""v02_writer — 三层（RawEvidence / SourceEvent / MemoryItem）共享写入器。

step-3 §4.1 自 import_cmd.py 抽出；gemini_web / chatgpt / claude importer
与 step-5 写入端点共享。事务边界由调用方管理：本模块不 commit / rollback。

数组合并（raw_evidence_ids / source_event_ids）由应用层
_append_unique_preserve_order 完成——保持既有顺序、末尾追加新元素；
严禁下推为 array(SELECT DISTINCT unnest(...)) 之类无序 SQL（step-3 §8）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Literal
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent
from app.storage.raw_ref import write_raw


@dataclass(frozen=True)
class RawEvidenceSpec:
    source_type: str
    source_system: str
    source_id: str
    conversation_kind: str | None
    occurred_at: datetime | None
    evidence_cutoff_date: datetime | None
    payload: bytes
    raw_format: str
    extension: str | None
    privacy_class: str
    consent_scope: str | None
    metadata: dict[str, Any]


@dataclass(frozen=True)
class SourceEventSpec:
    source_id: str
    kind: str
    occurred_at: datetime | None
    actor: str | None
    project: str | None
    summary: str | None
    entities: list[dict[str, Any]]
    refs: list[dict[str, Any]]
    metadata: dict[str, Any]


@dataclass(frozen=True)
class MemoryItemSpec:
    source_id: str
    memory_type: str
    title: str | None
    content: str | None
    summary: str | None
    importance: float | None
    privacy_class: str
    occurred_at: datetime | None
    evidence_cutoff_date: datetime | None
    metadata: dict[str, Any]
    # step-5 写入端点的客户端 hint；仅首次 insert 落值，upsert 更新路径不覆盖
    # 既有标注（实际 topic 标注由 step-6 pce-tag 负责）。
    topic_ids: list[str] = field(default_factory=list)
    project_ids: list[str] = field(default_factory=list)


RawEvidenceStatus = Literal["created", "reused_same_cutoff"]
SourceEventStatus = Literal["created", "updated"]
MemoryItemStatus = Literal["created", "updated"]


@dataclass(frozen=True)
class WriteResult:
    raw_evidence_id: str
    raw_evidence_status: RawEvidenceStatus
    source_event_ids: list[str]                     # 与入参 events 顺序一致
    source_event_statuses: list[SourceEventStatus]  # 与 source_event_ids 平行
    memory_item_id: str
    memory_item_status: MemoryItemStatus


@dataclass(frozen=True)
class WriteCounters:
    re_created: int
    re_skipped_same_cutoff: int
    se_created: int
    se_updated: int
    mi_created: int
    mi_updated: int

    @classmethod
    def aggregate(cls, results: Iterable[WriteResult]) -> "WriteCounters":
        re_created = re_skipped = se_created = se_updated = mi_created = mi_updated = 0
        for result in results:
            if result.raw_evidence_status == "created":
                re_created += 1
            else:
                re_skipped += 1
            for status in result.source_event_statuses:
                if status == "created":
                    se_created += 1
                else:
                    se_updated += 1
            if result.memory_item_status == "created":
                mi_created += 1
            else:
                mi_updated += 1
        return cls(
            re_created=re_created,
            re_skipped_same_cutoff=re_skipped,
            se_created=se_created,
            se_updated=se_updated,
            mi_created=mi_created,
            mi_updated=mi_updated,
        )


def _append_unique_preserve_order(existing: list[str], new: list[str]) -> list[str]:
    """existing 原始顺序 + new 中不在 existing 内的元素（按 new 输入顺序追加）。"""
    seen = set(existing)
    merged = list(existing)
    for item in new:
        if item not in seen:
            seen.add(item)
            merged.append(item)
    return merged


def find_existing_raw_evidence(
    session,
    *,
    source_system: str,
    source_id: str,
    evidence_cutoff_date: datetime | None,
) -> str | None:
    """按 (source_system, source_id, cutoff) 查 RawEvidence；返回已有行 id 或 None。"""
    condition = (
        (RawEvidence.source_system == source_system)
        & (RawEvidence.source_id == source_id)
    )
    if evidence_cutoff_date is None:
        condition &= RawEvidence.evidence_cutoff_date.is_(None)
    else:
        condition &= RawEvidence.evidence_cutoff_date == evidence_cutoff_date
    return session.scalar(select(RawEvidence.id).where(condition))


def build_summary(user_content: str, assistant_content: str | None) -> str:
    """首条 user / assistant 内容截断拼接（step-2 §4.6 迁移至此）。"""
    user_head = user_content[:200]
    assistant_head = (assistant_content or "")[:200]
    if not assistant_head:
        return user_head
    return f"{user_head}\n→\n{assistant_head}"


def write_three_layers(
    session,
    *,
    raw: RawEvidenceSpec,
    events: list[SourceEventSpec],
    memory: MemoryItemSpec,
) -> WriteResult:
    """一条 RawEvidence + N 条 SourceEvent + 一条 MemoryItem 的三层 upsert。

    幂等语义：RawEvidence 按 (source_system, source_id, cutoff) 保留快照；
    SourceEvent / MemoryItem 按 (source_system, source_id) upsert 到最新入参。
    """
    blob = write_raw(
        source_system=raw.source_system,
        payload=raw.payload,
        raw_format=raw.raw_format,
        extension=raw.extension,
        root=None,
    )

    existing_re_id = find_existing_raw_evidence(
        session,
        source_system=raw.source_system,
        source_id=raw.source_id,
        evidence_cutoff_date=raw.evidence_cutoff_date,
    )
    raw_evidence_status: RawEvidenceStatus
    if existing_re_id is not None:
        re_id = existing_re_id
        raw_evidence_status = "reused_same_cutoff"
    else:
        re_id = str(uuid4())
        session.execute(
            pg_insert(RawEvidence).values(
                id=re_id,
                source_type=raw.source_type,
                source_system=raw.source_system,
                source_id=raw.source_id,
                conversation_kind=raw.conversation_kind,
                occurred_at=raw.occurred_at,
                evidence_cutoff_date=raw.evidence_cutoff_date,
                raw_format=blob.raw_format,
                is_reference_only=blob.is_reference_only,
                raw_body=blob.raw_body,
                raw_ref=blob.raw_ref,
                size_bytes=blob.size_bytes,
                checksum=blob.checksum,
                schema_version="v0.2",
                privacy_class=raw.privacy_class,
                consent_scope=raw.consent_scope,
                metadata_=raw.metadata,
            )
        )
        raw_evidence_status = "created"

    source_event_ids: list[str] = []
    source_event_statuses: list[SourceEventStatus] = []
    for event in events:
        existing_se = session.execute(
            select(SourceEvent.id, SourceEvent.raw_evidence_ids).where(
                (SourceEvent.source_system == raw.source_system)
                & (SourceEvent.source_id == event.source_id)
            )
        ).one_or_none()
        if existing_se is not None:
            se_id = existing_se.id
            merged_re_ids = _append_unique_preserve_order(
                list(existing_se.raw_evidence_ids), [re_id]
            )
            se_status: SourceEventStatus = "updated"
        else:
            se_id = str(uuid4())
            merged_re_ids = [re_id]
            se_status = "created"

        session.execute(
            pg_insert(SourceEvent)
            .values(
                id=se_id,
                raw_evidence_ids=merged_re_ids,
                kind=event.kind,
                source_system=raw.source_system,
                source_id=event.source_id,
                actor=event.actor,
                project=event.project,
                topic_ids=[],
                occurred_at=event.occurred_at,
                summary=event.summary,
                entities=event.entities,
                refs=event.refs,
                metadata_=event.metadata,
            )
            .on_conflict_do_update(
                index_elements=["source_system", "source_id"],
                set_={
                    "raw_evidence_ids": merged_re_ids,
                    "occurred_at": event.occurred_at,
                    "captured_at": sa.text("now()"),
                    "summary": event.summary,
                    "entities": event.entities,
                    "refs": event.refs,
                    "metadata": event.metadata,   # DB column name, not Python attr
                    "actor": event.actor,
                    "project": event.project,
                },
            )
        )
        source_event_ids.append(se_id)
        source_event_statuses.append(se_status)

    existing_mi = session.execute(
        select(
            MemoryItem.id,
            MemoryItem.raw_evidence_ids,
            MemoryItem.source_event_ids,
            MemoryItem.evidence_cutoff_date,
        ).where(
            (MemoryItem.source_system == raw.source_system)
            & (MemoryItem.source_id == memory.source_id)
        )
    ).one_or_none()
    if existing_mi is not None:
        mi_id = existing_mi.id
        merged_mi_re_ids = _append_unique_preserve_order(
            list(existing_mi.raw_evidence_ids), [re_id]
        )
        merged_mi_se_ids = _append_unique_preserve_order(
            list(existing_mi.source_event_ids), source_event_ids
        )
        # GREATEST 语义：NULL 视为最小，不回退已有 cutoff
        cutoff_candidates = [
            value
            for value in (existing_mi.evidence_cutoff_date, memory.evidence_cutoff_date)
            if value is not None
        ]
        merged_cutoff = max(cutoff_candidates) if cutoff_candidates else None
        mi_status: MemoryItemStatus = "updated"
    else:
        mi_id = str(uuid4())
        merged_mi_re_ids = [re_id]
        merged_mi_se_ids = list(source_event_ids)
        merged_cutoff = memory.evidence_cutoff_date
        mi_status = "created"

    session.execute(
        pg_insert(MemoryItem)
        .values(
            id=mi_id,
            raw_evidence_ids=merged_mi_re_ids,
            source_event_ids=merged_mi_se_ids,
            memory_type=memory.memory_type,
            source_system=raw.source_system,
            source_id=memory.source_id,
            title=memory.title,
            content=memory.content,
            summary=memory.summary,
            topic_ids=list(memory.topic_ids),
            project_ids=list(memory.project_ids),
            importance=memory.importance,
            privacy_class=memory.privacy_class,
            evidence_cutoff_date=merged_cutoff,
            occurred_at=memory.occurred_at,
            metadata_=memory.metadata,
        )
        .on_conflict_do_update(
            index_elements=["source_system", "source_id"],
            set_={
                "raw_evidence_ids": merged_mi_re_ids,
                "source_event_ids": merged_mi_se_ids,
                "evidence_cutoff_date": merged_cutoff,
                "updated_at": sa.text("now()"),
                "title": memory.title,
                "content": memory.content,
                "summary": memory.summary,
                "occurred_at": memory.occurred_at,
                "metadata": memory.metadata,   # DB column name, not Python attr
            },
        )
    )

    return WriteResult(
        raw_evidence_id=re_id,
        raw_evidence_status=raw_evidence_status,
        source_event_ids=source_event_ids,
        source_event_statuses=source_event_statuses,
        memory_item_id=mi_id,
        memory_item_status=mi_status,
    )
