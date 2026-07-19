"""§6.5 claude importer DB 集成测试（需要 PostgreSQL）。"""
from __future__ import annotations

import json
import os
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.legacy_guard import install_legacy_guard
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
        s.execute(text(
            "TRUNCATE raw_evidence, source_event, memory_item RESTART IDENTITY"
        ))
        s.commit()


def _conv(conv_id: str = "conv-1", with_attachment: bool = False) -> dict:
    messages = [
        {
            "uuid": f"{conv_id}-m1",
            "text": "问题",
            "sender": "human",
            "created_at": "2026-01-01T00:00:00+00:00",
        },
        {
            "uuid": f"{conv_id}-m2",
            "text": "回答",
            "sender": "assistant",
            "created_at": "2026-01-01T00:01:00+00:00",
        },
    ]
    if with_attachment:
        messages.append({
            "uuid": f"{conv_id}-m3",
            "text": "",
            "sender": "human",
            "created_at": "2026-01-01T00:02:00+00:00",
            "attachments": [{"file_name": "notes.txt"}],
        })
    return {
        "uuid": conv_id,
        "name": f"conversation {conv_id}",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:02:00+00:00",
        "chat_messages": messages,
    }


def _make_zip(tmp_path: Path, conversations: list[dict], name: str = "claude-export.zip") -> Path:
    zip_path = tmp_path / name
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("conversations.json", json.dumps(conversations, ensure_ascii=False))
        zf.writestr("users.json", json.dumps([{"id": "test-user"}]))
    return zip_path


class TestClaudeIngest:
    def test_single_conversation_creates_three_layers(self, session, tmp_path):
        from app.cli.import_cmd import import_claude
        zip_path = _make_zip(tmp_path, [_conv()])
        summary = import_claude(
            zip_path,
            db_url=os.environ["PCE_TEST_DATABASE_URL"],
            export_date=date(2026, 7, 1),
        )
        assert summary.activities_total == 1
        assert summary.turns_total == 2
        assert summary.raw_evidence_created == 1
        assert summary.source_events_upserted == 2
        assert summary.memory_items_upserted == 1

        re = session.scalars(select(RawEvidence)).one()
        mi = session.scalars(select(MemoryItem)).one()
        assert re.source_system == "claude"
        assert re.source_id == "claude:conv:conv-1"
        assert mi.title == "conversation conv-1"
        assert len(mi.source_event_ids) == 2
        assert mi.metadata_["turn_count"] == 2

    def test_same_cutoff_repeat_is_idempotent(self, session, tmp_path):
        from app.cli.import_cmd import import_claude
        db_url = os.environ["PCE_TEST_DATABASE_URL"]
        zip_path = _make_zip(tmp_path, [_conv()])
        import_claude(zip_path, db_url=db_url, export_date=date(2026, 7, 1))
        summary2 = import_claude(zip_path, db_url=db_url, export_date=date(2026, 7, 1))

        assert summary2.raw_evidence_skipped_same_cutoff == 1
        assert session.scalar(func.count(RawEvidence.id)) == 1
        assert session.scalar(func.count(SourceEvent.id)) == 2
        assert session.scalar(func.count(MemoryItem.id)) == 1

    def test_different_cutoff_accumulates_snapshots(self, session, tmp_path):
        from app.cli.import_cmd import import_claude
        db_url = os.environ["PCE_TEST_DATABASE_URL"]
        zip_path = _make_zip(tmp_path, [_conv()])
        import_claude(zip_path, db_url=db_url, export_date=date(2026, 7, 1))
        import_claude(zip_path, db_url=db_url, export_date=date(2026, 7, 15))

        assert session.scalar(func.count(RawEvidence.id)) == 2
        assert session.scalar(func.count(SourceEvent.id)) == 2
        assert session.scalar(func.count(MemoryItem.id)) == 1
        mi = session.scalars(select(MemoryItem)).one()
        assert mi.evidence_cutoff_date == datetime(2026, 7, 15, tzinfo=UTC)

    def test_attachment_turn_becomes_refs(self, session, tmp_path):
        from app.cli.import_cmd import import_claude
        zip_path = _make_zip(tmp_path, [_conv(with_attachment=True)])
        import_claude(
            zip_path,
            db_url=os.environ["PCE_TEST_DATABASE_URL"],
            export_date=date(2026, 7, 1),
        )
        se = session.scalars(
            select(SourceEvent).where(SourceEvent.source_id == "claude:msg:conv-1-m3")
        ).one()
        assert se.refs == [{"type": "attachment", "href": "notes.txt"}]
        assert se.summary == "[attached 1 item(s)]"

    def test_account_label_scopes_source_id(self, session, tmp_path):
        from app.cli.import_cmd import import_claude
        zip_path = _make_zip(tmp_path, [_conv()])
        import_claude(
            zip_path,
            db_url=os.environ["PCE_TEST_DATABASE_URL"],
            account_label="personal",
            export_date=date(2026, 7, 1),
        )
        re = session.scalars(select(RawEvidence)).one()
        assert re.source_id == "account:personal:claude:conv:conv-1"
        assert re.metadata_["account_label"] == "personal"
