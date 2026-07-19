"""§6.5 chatgpt importer DB 集成测试（需要 PostgreSQL）。"""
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


def _conv(conv_id: str = "conv-1", user_text: str = "hello", assistant_text: str = "world") -> dict:
    root = f"{conv_id}-root"
    m1 = f"{conv_id}-m1"
    m2 = f"{conv_id}-m2"
    return {
        "title": f"title of {conv_id}",
        "create_time": 1700000000.0,
        "update_time": 1700000100.0,
        "conversation_id": conv_id,
        "current_node": m2,
        "mapping": {
            root: {"id": root, "message": None, "parent": None, "children": [m1]},
            m1: {
                "id": m1,
                "message": {
                    "id": m1,
                    "author": {"role": "user"},
                    "create_time": 1700000010.0,
                    "content": {"content_type": "text", "parts": [user_text]},
                },
                "parent": root,
                "children": [m2],
            },
            m2: {
                "id": m2,
                "message": {
                    "id": m2,
                    "author": {"role": "assistant"},
                    "create_time": 1700000020.0,
                    "content": {"content_type": "text", "parts": [assistant_text]},
                },
                "parent": m1,
                "children": [],
            },
        },
    }


def _make_zip(tmp_path: Path, conversations: list[dict], name: str = "chatgpt-export.zip") -> Path:
    zip_path = tmp_path / name
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("conversations.json", json.dumps(conversations, ensure_ascii=False))
        zf.writestr("user.json", json.dumps({"id": "test-user"}))
    return zip_path


class TestChatgptIngest:
    def test_single_conversation_creates_three_layers(self, session, tmp_path):
        from app.cli.import_cmd import import_chatgpt
        zip_path = _make_zip(tmp_path, [_conv()])
        summary = import_chatgpt(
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
        se = session.scalars(select(SourceEvent)).all()
        mi = session.scalars(select(MemoryItem)).one()
        assert re.source_system == "chatgpt"
        assert re.source_id == "chatgpt:conv:conv-1"
        assert re.raw_format == "json"
        assert re.conversation_kind == "chat_product"
        assert {e.kind for e in se} == {"conversation_turn"}
        assert {e.source_id for e in se} == {"chatgpt:msg:conv-1-m1", "chatgpt:msg:conv-1-m2"}
        assert mi.memory_type == "conversation"
        assert len(mi.source_event_ids) == 2
        # source_event_ids 顺序与 turn 顺序一致（user 先于 assistant）
        se_by_id = {e.id: e for e in se}
        assert [se_by_id[i].source_id for i in mi.source_event_ids] == [
            "chatgpt:msg:conv-1-m1", "chatgpt:msg:conv-1-m2",
        ]
        # §6.5: platform 导出时间落 MemoryItem.metadata
        assert "platform_export_create_time" in mi.metadata_
        assert "platform_export_update_time" in mi.metadata_
        assert mi.metadata_["turn_count"] == 2
        assert mi.metadata_["first_role"] == "user"
        assert mi.metadata_["last_role"] == "assistant"

    def test_same_cutoff_repeat_is_idempotent(self, session, tmp_path):
        from app.cli.import_cmd import import_chatgpt
        db_url = os.environ["PCE_TEST_DATABASE_URL"]
        zip_path = _make_zip(tmp_path, [_conv()])
        import_chatgpt(zip_path, db_url=db_url, export_date=date(2026, 7, 1))
        summary2 = import_chatgpt(zip_path, db_url=db_url, export_date=date(2026, 7, 1))

        assert summary2.raw_evidence_skipped_same_cutoff == summary2.activities_total
        assert summary2.source_events_upserted == summary2.turns_total
        assert summary2.memory_items_upserted == summary2.activities_total
        assert session.scalar(func.count(RawEvidence.id)) == 1
        assert session.scalar(func.count(SourceEvent.id)) == 2
        assert session.scalar(func.count(MemoryItem.id)) == 1

    def test_different_cutoff_accumulates_snapshots(self, session, tmp_path):
        from app.cli.import_cmd import import_chatgpt
        db_url = os.environ["PCE_TEST_DATABASE_URL"]
        zip_path = _make_zip(tmp_path, [_conv()])
        import_chatgpt(zip_path, db_url=db_url, export_date=date(2026, 7, 1))
        import_chatgpt(zip_path, db_url=db_url, export_date=date(2026, 7, 15))

        assert session.scalar(func.count(RawEvidence.id)) == 2
        assert session.scalar(func.count(SourceEvent.id)) == 2
        assert session.scalar(func.count(MemoryItem.id)) == 1

        mi = session.scalars(select(MemoryItem)).one()
        assert len(mi.raw_evidence_ids) == 2
        assert len(mi.source_event_ids) == 2
        assert mi.evidence_cutoff_date == datetime(2026, 7, 15, tzinfo=UTC)
        se = session.scalars(select(SourceEvent)).first()
        assert len(se.raw_evidence_ids) == 2

    def test_two_conversations_stay_independent(self, session, tmp_path):
        from app.cli.import_cmd import import_chatgpt
        zip_path = _make_zip(tmp_path, [_conv("conv-a"), _conv("conv-b")])
        summary = import_chatgpt(
            zip_path,
            db_url=os.environ["PCE_TEST_DATABASE_URL"],
            export_date=date(2026, 7, 1),
        )
        assert summary.activities_total == 2
        assert summary.turns_total == 4

        mis = session.scalars(select(MemoryItem)).all()
        assert len(mis) == 2
        se_by_id = {}
        for e in session.scalars(select(SourceEvent)).all():
            se_by_id[e.id] = e
        for mi in mis:
            conv_key = mi.source_id.removeprefix("chatgpt:conv:")
            for se_id in mi.source_event_ids:
                assert se_by_id[se_id].source_id.startswith(f"chatgpt:msg:{conv_key}-")

    def test_large_conversation_goes_to_raw_ref(self, session, tmp_path):
        from app.cli.import_cmd import import_chatgpt
        import app.storage.raw_ref as rr_mod
        big_text = "X" * (70 * 1024)
        zip_path = _make_zip(tmp_path, [_conv(user_text=big_text)])
        raw_ref_root = tmp_path / "raw_ref"

        original_default_root = rr_mod._default_root
        rr_mod._default_root = lambda: raw_ref_root
        try:
            import_chatgpt(
                zip_path,
                db_url=os.environ["PCE_TEST_DATABASE_URL"],
                export_date=date(2026, 7, 1),
            )
        finally:
            rr_mod._default_root = original_default_root

        re = session.scalars(select(RawEvidence)).one()
        assert re.raw_body is None
        assert re.raw_ref is not None
        assert (raw_ref_root / re.raw_ref).exists()

    def test_cli_override_beats_zip_mtime(self, session, tmp_path):
        from app.cli.import_cmd import import_chatgpt
        zip_path = _make_zip(tmp_path, [_conv()])
        import_chatgpt(
            zip_path,
            db_url=os.environ["PCE_TEST_DATABASE_URL"],
            export_date=date(2026, 7, 2),
        )
        re = session.scalars(select(RawEvidence)).one()
        assert re.evidence_cutoff_date == datetime(2026, 7, 2, tzinfo=UTC)
        assert re.metadata_["cutoff_source"] == "cli_override"
