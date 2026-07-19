"""§6.1 共享三层 writer 单元测试（需要 PostgreSQL）。"""
from __future__ import annotations

import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.legacy_guard import install_legacy_guard
from app.ingest.v02_writer import (
    MemoryItemSpec,
    RawEvidenceSpec,
    SourceEventSpec,
    WriteCounters,
    _append_unique_preserve_order,
    write_three_layers,
)
from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent

pytestmark = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)


@pytest.fixture(scope="module")
def db_engine():
    engine = create_engine(os.environ["PCE_TEST_DATABASE_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)


@pytest.fixture()
def session(db_engine):
    factory = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    install_legacy_guard(factory, db_engine)
    with factory() as s:
        yield s
        s.rollback()
        from sqlalchemy import text
        s.execute(text(
            "TRUNCATE raw_evidence, source_event, memory_item RESTART IDENTITY"
        ))
        s.commit()


CUTOFF_1 = datetime(2026, 5, 15, tzinfo=UTC)
CUTOFF_2 = datetime(2026, 6, 1, tzinfo=UTC)
OCCURRED = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)


def _specs(
    *,
    source_id: str = "test:conv:1",
    cutoff: datetime | None = CUTOFF_1,
    event_ids: tuple[str, ...] = ("test:msg:1", "test:msg:2"),
):
    raw = RawEvidenceSpec(
        source_type="ai_conversation",
        source_system="test_system",
        source_id=source_id,
        conversation_kind="chat_product",
        occurred_at=OCCURRED,
        evidence_cutoff_date=cutoff,
        payload=b'{"conversation": "payload"}',
        raw_format="json",
        extension="json",
        privacy_class="personal",
        consent_scope=None,
        metadata={"export_format": "test"},
    )
    events = [
        SourceEventSpec(
            source_id=eid,
            kind="conversation_turn",
            occurred_at=OCCURRED,
            actor="user" if i % 2 == 0 else "assistant",
            project=None,
            summary=f"turn {i}",
            entities=[],
            refs=[],
            metadata={"turn_index": i},
        )
        for i, eid in enumerate(event_ids)
    ]
    memory = MemoryItemSpec(
        source_id=source_id,
        memory_type="conversation",
        title="test conversation",
        content="### user\nhello\n\n### assistant\nworld",
        summary="hello\n→\nworld",
        importance=None,
        privacy_class="personal",
        occurred_at=OCCURRED,
        evidence_cutoff_date=cutoff,
        metadata={},
    )
    return raw, events, memory


class TestAppendUniquePreserveOrder:
    def test_appends_new_preserving_order(self):
        assert _append_unique_preserve_order(["a", "b"], ["c", "a", "d"]) == [
            "a", "b", "c", "d",
        ]

    def test_empty_existing(self):
        assert _append_unique_preserve_order([], ["b", "a"]) == ["b", "a"]


class TestWriteThreeLayers:
    def test_first_write_creates_all_rows(self, session):
        raw, events, memory = _specs()
        result = write_three_layers(session, raw=raw, events=events, memory=memory)
        session.commit()

        assert result.raw_evidence_status == "created"
        assert result.source_event_statuses == ["created", "created"]
        assert result.memory_item_status == "created"
        assert session.scalar(func.count(RawEvidence.id)) == 1
        assert session.scalar(func.count(SourceEvent.id)) == 2
        assert session.scalar(func.count(MemoryItem.id)) == 1

        mi = session.scalars(select(MemoryItem)).one()
        assert mi.raw_evidence_ids == [result.raw_evidence_id]
        assert mi.source_event_ids == result.source_event_ids

    def test_same_cutoff_rerun_is_idempotent(self, session):
        raw, events, memory = _specs()
        write_three_layers(session, raw=raw, events=events, memory=memory)
        session.commit()
        result2 = write_three_layers(session, raw=raw, events=events, memory=memory)
        session.commit()

        assert result2.raw_evidence_status == "reused_same_cutoff"
        assert result2.source_event_statuses == ["updated", "updated"]
        assert result2.memory_item_status == "updated"
        assert session.scalar(func.count(RawEvidence.id)) == 1
        assert session.scalar(func.count(SourceEvent.id)) == 2
        assert session.scalar(func.count(MemoryItem.id)) == 1

    def test_new_cutoff_accumulates_raw_evidence(self, session):
        raw1, events, memory1 = _specs(cutoff=CUTOFF_1)
        r1 = write_three_layers(session, raw=raw1, events=events, memory=memory1)
        session.commit()
        raw2, _, memory2 = _specs(cutoff=CUTOFF_2)
        r2 = write_three_layers(session, raw=raw2, events=events, memory=memory2)
        session.commit()

        assert r2.raw_evidence_status == "created"
        assert session.scalar(func.count(RawEvidence.id)) == 2
        assert session.scalar(func.count(SourceEvent.id)) == 2
        assert session.scalar(func.count(MemoryItem.id)) == 1

        mi = session.scalars(select(MemoryItem)).one()
        # 顺序保持：旧 re_id 在前，新 re_id 追加在尾
        assert mi.raw_evidence_ids == [r1.raw_evidence_id, r2.raw_evidence_id]
        assert mi.evidence_cutoff_date == CUTOFF_2

        se = session.scalars(
            select(SourceEvent).where(SourceEvent.source_id == "test:msg:1")
        ).one()
        assert se.raw_evidence_ids == [r1.raw_evidence_id, r2.raw_evidence_id]

    def test_null_cutoff_does_not_downgrade_memory_cutoff(self, session):
        raw1, events, memory1 = _specs(cutoff=CUTOFF_1)
        write_three_layers(session, raw=raw1, events=events, memory=memory1)
        session.commit()
        raw2, _, memory2 = _specs(cutoff=None)
        r2 = write_three_layers(session, raw=raw2, events=events, memory=memory2)
        session.commit()

        # NULL 与非 NULL cutoff 走不同 partial unique，RawEvidence 各留一份
        assert r2.raw_evidence_status == "created"
        assert session.scalar(func.count(RawEvidence.id)) == 2
        mi = session.scalars(select(MemoryItem)).one()
        assert mi.evidence_cutoff_date == CUTOFF_1

    def test_null_cutoff_rerun_is_idempotent(self, session):
        raw, events, memory = _specs(cutoff=None)
        write_three_layers(session, raw=raw, events=events, memory=memory)
        session.commit()
        result2 = write_three_layers(session, raw=raw, events=events, memory=memory)
        session.commit()

        assert result2.raw_evidence_status == "reused_same_cutoff"
        assert session.scalar(func.count(RawEvidence.id)) == 1

    def test_event_order_preserved_in_memory_item(self, session):
        raw, events, memory = _specs(event_ids=("test:msg:b", "test:msg:a", "test:msg:c"))
        result = write_three_layers(session, raw=raw, events=events, memory=memory)
        session.commit()

        mi = session.scalars(select(MemoryItem)).one()
        assert mi.source_event_ids == result.source_event_ids
        assert len(result.source_event_ids) == 3

        # 追加新 turn：已有顺序保持，新 turn 追加尾部
        raw2, events2, memory2 = _specs(
            cutoff=CUTOFF_2,
            event_ids=("test:msg:b", "test:msg:a", "test:msg:c", "test:msg:d"),
        )
        result2 = write_three_layers(session, raw=raw2, events=events2, memory=memory2)
        session.commit()
        mi = session.scalars(select(MemoryItem)).one()
        assert mi.source_event_ids == result2.source_event_ids
        assert mi.source_event_ids[:3] == result.source_event_ids


class TestWriteCounters:
    def test_aggregate(self, session):
        raw, events, memory = _specs()
        r1 = write_three_layers(session, raw=raw, events=events, memory=memory)
        session.commit()
        r2 = write_three_layers(session, raw=raw, events=events, memory=memory)
        session.commit()

        counters = WriteCounters.aggregate([r1, r2])
        assert counters.re_created == 1
        assert counters.re_skipped_same_cutoff == 1
        assert counters.se_created == 2
        assert counters.se_updated == 2
        assert counters.mi_created == 1
        assert counters.mi_updated == 1
