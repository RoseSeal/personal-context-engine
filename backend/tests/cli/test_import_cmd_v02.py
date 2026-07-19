"""§6.5/6.6/6.7 import_cmd v0.2 DB 集成测试（需要 PostgreSQL）。"""
from __future__ import annotations

import os
import shutil
import zipfile
from datetime import UTC, datetime, date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.legacy_guard import install_legacy_guard, remove_legacy_guard
from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent

pytestmark = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "takeout"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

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
        # clean v0.2 tables; also clean v0.1 tables (DoD test inserts Conversation rows)
        s.execute(text(
            "TRUNCATE raw_evidence, source_event, memory_item, "
            "message_records, conversations, raw_archive_items RESTART IDENTITY"
        ))
        s.commit()


# ---------------------------------------------------------------------------
# TestIngest — §6.5
# ---------------------------------------------------------------------------

class TestIngest:
    def test_single_activity_creates_three_rows(self, session, tmp_path):
        from app.cli.import_cmd import import_gemini_web
        summary = import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=os.environ["PCE_TEST_DATABASE_URL"],
            export_date=date(2026, 5, 15),
        )
        assert summary.activities_total == 1
        assert summary.raw_evidence_created == 1
        assert summary.source_events_upserted == 1
        assert summary.memory_items_upserted == 1

        re = session.scalars(select(RawEvidence)).all()
        se = session.scalars(select(SourceEvent)).all()
        mi = session.scalars(select(MemoryItem)).all()
        assert len(re) == 1
        assert len(se) == 1
        assert len(mi) == 1
        assert re[0].source_system == se[0].source_system == mi[0].source_system == "gemini_web"
        assert re[0].source_id == se[0].source_id == mi[0].source_id
        assert re[0].raw_format == "html"

    def test_same_cutoff_repeated_import_skips_raw_evidence(self, session, tmp_path):
        from app.cli.import_cmd import import_gemini_web
        db_url = os.environ["PCE_TEST_DATABASE_URL"]
        export_date = date(2026, 5, 15)
        import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=db_url,
            export_date=export_date,
        )
        summary2 = import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=db_url,
            export_date=export_date,
        )
        assert summary2.raw_evidence_skipped_same_cutoff == summary2.activities_total
        assert session.scalar(func.count(RawEvidence.id)) == 1
        assert session.scalar(func.count(SourceEvent.id)) == 1

    def test_different_cutoff_accumulates_raw_evidence(self, session, tmp_path):
        from app.cli.import_cmd import import_gemini_web
        db_url = os.environ["PCE_TEST_DATABASE_URL"]
        import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=db_url,
            export_date=date(2026, 5, 15),
        )
        import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=db_url,
            export_date=date(2026, 6, 1),
        )
        re_count = session.scalar(func.count(RawEvidence.id))
        se_count = session.scalar(func.count(SourceEvent.id))
        mi_count = session.scalar(func.count(MemoryItem.id))
        assert re_count == 2    # two snapshots with different cutoffs
        assert se_count == 1    # upserted into same row
        assert mi_count == 1    # upserted into same row

        mi = session.scalars(select(MemoryItem)).one()
        assert len(mi.raw_evidence_ids) == 2
        # evidence_cutoff_date should be the newer one (GREATEST)
        assert mi.evidence_cutoff_date == datetime(2026, 6, 1, tzinfo=UTC)

    def test_null_cutoff_does_not_overwrite_existing_cutoff(self, session, tmp_path):
        from app.cli.import_cmd import import_gemini_web
        db_url = os.environ["PCE_TEST_DATABASE_URL"]
        import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=db_url,
            export_date=date(2026, 5, 15),
        )
        # Second import without --export-date → NULL cutoff
        import_gemini_web(
            FIXTURES / "no_manifest_takeout.zip",
            db_url=db_url,
        )
        mi = session.scalars(select(MemoryItem)).one()
        # NULL should NOT overwrite the non-NULL cutoff
        assert mi.evidence_cutoff_date is not None

    def test_dry_run_does_not_write(self, session, tmp_path):
        from app.cli.import_cmd import import_gemini_web
        summary = import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=os.environ["PCE_TEST_DATABASE_URL"],
            dry_run=True,
            export_date=date(2026, 5, 15),
        )
        assert summary.dry_run is True
        assert session.scalar(func.count(RawEvidence.id)) == 0

    def test_large_fragment_stored_as_raw_ref(self, session, tmp_path):
        from app.cli.import_cmd import import_gemini_web
        # Build a zip with a large HTML activity (> 64KB)
        padding = "X" * (65 * 1024)
        big_html = (
            '<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">'
            '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">'
            f"Prompted {padding}<br>"
            "2026年5月15日 12:00:00 GMT+08:00<br>"
            "</div></div>"
        )
        big_zip = tmp_path / "big_takeout.zip"
        with zipfile.ZipFile(big_zip, "w") as zf:
            zf.writestr(
                "Takeout/My Activity/Gemini Apps/My Activity.html",
                big_html.encode("utf-8"),
            )
        raw_ref_root = tmp_path / "raw_ref"

        from unittest.mock import patch
        from app.core.config import settings
        import app.storage.raw_ref as rr_mod

        original_default_root = rr_mod._default_root
        rr_mod._default_root = lambda: raw_ref_root
        try:
            summary = import_gemini_web(
                big_zip,
                db_url=os.environ["PCE_TEST_DATABASE_URL"],
                export_date=date(2026, 5, 15),
            )
        finally:
            rr_mod._default_root = original_default_root

        re = session.scalars(select(RawEvidence)).one()
        assert re.raw_body is None
        assert re.raw_ref is not None
        assert (raw_ref_root / re.raw_ref).exists()

    def test_account_label_scopes_source_id(self, session, tmp_path):
        from app.cli.import_cmd import import_gemini_web
        import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=os.environ["PCE_TEST_DATABASE_URL"],
            account_label="personal",
            export_date=date(2026, 5, 15),
        )
        re = session.scalars(select(RawEvidence)).one()
        assert re.source_id.startswith("account:personal:")
        assert re.metadata_["account_label"] == "personal"


# ---------------------------------------------------------------------------
# TestCli — §6.6
# ---------------------------------------------------------------------------

def _make_chatgpt_zip(tmp_path, name="chatgpt-export.zip", extra_members=()):
    import json
    conv = {
        "title": "t",
        "create_time": 1700000000.0,
        "update_time": 1700000100.0,
        "conversation_id": "conv-cli",
        "current_node": "m1",
        "mapping": {
            "root": {"id": "root", "message": None, "parent": None, "children": ["m1"]},
            "m1": {
                "id": "m1",
                "message": {
                    "id": "m1",
                    "author": {"role": "user"},
                    "create_time": 1700000010.0,
                    "content": {"content_type": "text", "parts": ["hi"]},
                },
                "parent": "root",
                "children": [],
            },
        },
    }
    zip_path = tmp_path / name
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("conversations.json", json.dumps([conv]))
        zf.writestr("user.json", "{}")
        for member in extra_members:
            zf.writestr(member, "{}")
    return zip_path


def _make_claude_zip(tmp_path, name="claude-export.zip"):
    import json
    conv = {
        "uuid": "conv-cli",
        "name": "n",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
        "chat_messages": [
            {
                "uuid": "m1",
                "text": "hi",
                "sender": "human",
                "created_at": "2026-01-01T00:00:00+00:00",
            }
        ],
    }
    zip_path = tmp_path / name
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("conversations.json", json.dumps([conv]))
        zf.writestr("users.json", "[]")
    return zip_path


class TestSubcommands:
    """§6.6 CLI 子命令与平台推断。"""

    def test_chatgpt_subcommand_dry_run_no_write(self, session, tmp_path):
        from app.cli.import_cmd import main
        zip_path = _make_chatgpt_zip(tmp_path)
        exit_code = main([
            "chatgpt", "--file", str(zip_path), "--dry-run",
            "--db-url", os.environ["PCE_TEST_DATABASE_URL"],
            "--export-date", "2026-07-01",
        ])
        assert exit_code == 0
        from sqlalchemy import func as sa_func
        assert session.scalar(sa_func.count(RawEvidence.id)) == 0

    def test_claude_subcommand_writes(self, session, tmp_path):
        from app.cli.import_cmd import main
        zip_path = _make_claude_zip(tmp_path)
        exit_code = main([
            "claude", "--file", str(zip_path),
            "--db-url", os.environ["PCE_TEST_DATABASE_URL"],
            "--export-date", "2026-07-01",
        ])
        assert exit_code == 0
        re = session.scalars(select(RawEvidence)).one()
        assert re.source_system == "claude"

    def test_no_subcommand_infers_chatgpt(self, session, tmp_path):
        from app.cli.import_cmd import main
        zip_path = _make_chatgpt_zip(tmp_path)
        exit_code = main([
            "--file", str(zip_path),
            "--db-url", os.environ["PCE_TEST_DATABASE_URL"],
            "--export-date", "2026-07-01",
        ])
        assert exit_code == 0
        re = session.scalars(select(RawEvidence)).one()
        assert re.source_system == "chatgpt"

    def test_ambiguous_zip_returns_nonzero(self, tmp_path, capsys):
        from app.cli.import_cmd import main
        # 同时含 user.json 与 users.json → 歧义
        zip_path = _make_chatgpt_zip(tmp_path, extra_members=("users.json",))
        exit_code = main([
            "--file", str(zip_path),
            "--db-url", os.environ["PCE_TEST_DATABASE_URL"],
        ])
        assert exit_code != 0
        assert "subcommand" in capsys.readouterr().out

    def test_no_subcommand_no_file_returns_nonzero(self, capsys):
        from app.cli.import_cmd import main
        exit_code = main(["--db-url", os.environ["PCE_TEST_DATABASE_URL"]])
        assert exit_code != 0

    def test_default_scan_dir_per_platform(self, session, tmp_path, monkeypatch):
        import app.cli.import_cmd as cmd
        scan_dir = tmp_path / "imports" / "chatgpt"
        scan_dir.mkdir(parents=True)
        _make_chatgpt_zip(scan_dir)
        monkeypatch.setitem(cmd._PLATFORM_IMPORT_DIRS, "chatgpt", scan_dir)
        exit_code = cmd.main([
            "chatgpt", "--dry-run",
            "--db-url", os.environ["PCE_TEST_DATABASE_URL"],
            "--export-date", "2026-07-01",
        ])
        assert exit_code == 0


class TestCli:
    def test_dry_run_flag_no_db_write(self, tmp_path):
        from app.cli.import_cmd import main
        # Use a real DB URL but dry-run should not write anything
        exit_code = main([
            "--file", str(FIXTURES / "takeout-20260515T120000Z-001.zip"),
            "--dry-run",
            "--db-url", os.environ["PCE_TEST_DATABASE_URL"],
            "--export-date", "2026-05-15",
        ])
        assert exit_code == 0

    def test_json_file_returns_nonzero(self, tmp_path):
        (tmp_path / "data.json").write_text('{"foo":1}', encoding="utf-8")
        from app.cli.import_cmd import main
        exit_code = main([
            "--file", str(tmp_path / "data.json"),
            "--db-url", os.environ["PCE_TEST_DATABASE_URL"],
        ])
        assert exit_code != 0


# ---------------------------------------------------------------------------
# TestRedo — §6.7 DoD 回归
# ---------------------------------------------------------------------------

class TestRedo:
    def test_memory_item_count_gte_v01_conversations(self, session, tmp_path):
        """DoD #5: 重导后 memory_item 条目数 >= v0.1 conversations 条目数。"""
        from app.cli.import_cmd import import_gemini_web
        from app.models.conversation import Conversation
        from app.models.raw_archive_item import RawArchiveItem
        from sqlalchemy import text as sa_text

        db_url = os.environ["PCE_TEST_DATABASE_URL"]
        engine = create_engine(db_url)
        factory_unguarded = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        # Pre-condition: insert v0.1 RawArchiveItem + Conversation rows (no guard on this factory)
        with factory_unguarded() as s:
            s.add(RawArchiveItem(
                id="rai-redo-0",
                platform="gemini_web",
                source_type="google_takeout",
                imported_at="2026-01-01T00:00:00Z",
                checksum="redo-ck-0",
                payload={},
                metadata_={},
            ))
            s.flush()
            s.add(Conversation(
                id="c-redo-0",
                platform="gemini_web",
                source_conversation_id="src-redo-0",
                raw_archive_id="rai-redo-0",
                metadata_={},
            ))
            s.commit()

        # Run step-2 importer (the zip has 1 activity → 1 MemoryItem)
        import_gemini_web(
            FIXTURES / "takeout-20260515T120000Z-001.zip",
            db_url=db_url,
            export_date=date(2026, 5, 15),
        )

        v01_count = session.scalar(sa_text(
            "SELECT count(*) FROM conversations WHERE platform='gemini_web'"
        ))
        v02_count = session.scalar(sa_text(
            "SELECT count(*) FROM memory_item WHERE source_system='gemini_web'"
        ))
        assert v02_count >= v01_count, (
            f"DoD #5 violated: memory_item={v02_count} < conversations={v01_count}"
        )
