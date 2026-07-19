"""写入端点（step-5 §4.2 / §4.4）。

POST /write/reading_signal      DID 写入 reading 事件
POST /write/work_journal_event  Console Tasks 写入 semantic work event
GET  /write/_health             探活（不要求 token / loopback）

三层落库经 v02_writer.write_three_layers；WriteResult 直接映射 IngestAck。
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth import require_write_token, write_endpoints_enabled
from app.db.deps import get_db
from app.ingest.v02_writer import (
    MemoryItemSpec,
    RawEvidenceSpec,
    SourceEventSpec,
    WriteResult,
    write_three_layers,
)
from app.schemas.write import (
    IngestAck,
    IngestEventBase,
    ReadingSignalIngestRequest,
    WorkJournalEventIngestRequest,
)

logger = logging.getLogger(__name__)

# token 依赖挂 router 级；_health 用独立无依赖 router（§4.6）
router = APIRouter(
    prefix="/write", tags=["write"], dependencies=[Depends(require_write_token)]
)
health_router = APIRouter(prefix="/write", tags=["write"])


@health_router.get("/_health")
def write_health() -> dict:
    return {"enabled": write_endpoints_enabled()}


def _ingest(
    db: Session,
    body: IngestEventBase,
    *,
    source_type: str,
    event_kind: str,
    memory_type: str,
    event_metadata_extra: dict,
) -> IngestAck:
    payload = body.payload_bytes()
    extension = "bin" if body.raw_format == "binary_ref" else body.raw_format

    event_metadata = {**body.metadata, **event_metadata_extra}

    try:
        result: WriteResult = write_three_layers(
            db,
            raw=RawEvidenceSpec(
                source_type=source_type,
                source_system=body.source_system,
                source_id=body.source_id,
                conversation_kind=None,
                occurred_at=body.occurred_at,
                evidence_cutoff_date=body.evidence_cutoff_date,
                payload=payload,
                raw_format=body.raw_format,
                extension=extension,
                privacy_class=body.privacy_class,
                consent_scope=body.consent_scope,
                metadata=body.metadata,
            ),
            events=[
                SourceEventSpec(
                    source_id=body.source_id,
                    kind=event_kind,
                    occurred_at=body.occurred_at,
                    actor=body.actor,
                    project=body.project,
                    summary=body.summary,
                    entities=body.entities,
                    refs=body.refs,
                    metadata=event_metadata,
                )
            ],
            memory=MemoryItemSpec(
                source_id=body.source_id,
                memory_type=memory_type,
                title=body.title,
                content=body.content,
                summary=body.summary,
                importance=body.importance,
                privacy_class=body.privacy_class,
                occurred_at=body.occurred_at,
                evidence_cutoff_date=body.evidence_cutoff_date,
                metadata=body.metadata,
                topic_ids=body.topic_ids,
                project_ids=body.project_ids,
            ),
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if "uq_raw_evidence" in str(exc.orig):
            raise HTTPException(
                status_code=409,
                detail="partial-unique conflict on "
                       "(source_system, source_id, evidence_cutoff_date)",
            ) from exc
        logger.exception("write ingest integrity error")
        raise HTTPException(
            status_code=500, detail="internal database error"
        ) from exc
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return IngestAck(
        raw_evidence_id=result.raw_evidence_id,
        raw_evidence_status=result.raw_evidence_status,
        source_event_id=result.source_event_ids[0],
        source_event_status=result.source_event_statuses[0],
        memory_item_id=result.memory_item_id,
        memory_item_status=result.memory_item_status,
    )


@router.post("/reading_signal", response_model=IngestAck)
def ingest_reading_signal(
    body: ReadingSignalIngestRequest,
    db: Annotated[Session, Depends(get_db)],
) -> IngestAck:
    return _ingest(
        db,
        body,
        source_type="did_event",
        event_kind="reading_signal",
        memory_type="reading_signal",
        event_metadata_extra={"signal_type": body.signal_type},
    )


@router.post("/work_journal_event", response_model=IngestAck)
def ingest_work_journal_event(
    body: WorkJournalEventIngestRequest,
    db: Annotated[Session, Depends(get_db)],
) -> IngestAck:
    return _ingest(
        db,
        body,
        source_type="task_event",
        event_kind="work_journal_event",
        memory_type="work_journal",
        event_metadata_extra={"event_type": body.event_type},
    )
