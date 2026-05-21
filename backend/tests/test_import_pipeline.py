import json
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.cli.import_cmd import import_gemini_web_file
from app.db.base import Base
from app.ingest.base import ParseError
from app.models.conversation import Conversation
from app.models.message_record import MessageRecord
from app.models.raw_archive_item import RawArchiveItem


def _payload():
    return [
        {
            "conversationId": "pipeline-conv-1",
            "title": "Pipeline test",
            "time": "2024-01-15T10:30:00.000Z",
            "messages": [
                {
                    "messageId": "pipeline-msg-1",
                    "author": "user",
                    "content": [{"text": "pipeline input"}],
                    "timestamp": "2024-01-15T10:30:00.000Z",
                },
                {
                    "messageId": "pipeline-msg-2",
                    "author": "model",
                    "content": [{"text": "pipeline output"}],
                    "timestamp": "2024-01-15T10:31:00.000Z",
                },
            ],
        }
    ]


def _write_fixture(path: Path, payload, compact: bool = False) -> None:
    if compact:
        path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    else:
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def test_import_dry_run_does_not_require_database(tmp_path):
    source = tmp_path / "gemini.json"
    _write_fixture(source, _payload())

    summary = import_gemini_web_file(source, dry_run=True)

    assert summary.raw_archive_status == "dry-run"
    assert summary.conversations_created == 1
    assert summary.messages_created == 2


def test_import_dry_run_accepts_extracted_takeout_directory(tmp_path):
    source_dir = tmp_path / "Takeout"
    gemini_dir = source_dir / "My Activity" / "Gemini Apps"
    gemini_dir.mkdir(parents=True)
    (gemini_dir / "My Activity.html").write_text(
        """
        <div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">
          <div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">
            Prompted&nbsp;pipeline html input<br>
            2026年1月25日 18:29:54 GMT+08:00<br>
            <p>pipeline html output</p>
          </div>
        </div>
        """,
        encoding="utf-8",
    )

    summary = import_gemini_web_file(source_dir, dry_run=True)

    assert summary.raw_archive_status == "dry-run"
    assert summary.conversations_created == 1
    assert summary.messages_created == 2


def test_import_dry_run_accepts_account_label(tmp_path):
    source = tmp_path / "gemini.json"
    _write_fixture(source, _payload())

    summary = import_gemini_web_file(source, dry_run=True, account_label="gemini-secondary")

    assert summary.raw_archive_status == "dry-run"
    assert summary.conversations_created == 1
    assert summary.messages_created == 2


def test_import_missing_file_raises_parse_error(tmp_path):
    source = tmp_path / "missing.json"

    with pytest.raises(ParseError, match="file not found"):
        import_gemini_web_file(source, dry_run=True)


@pytest.mark.skip(reason="v0.1 write path retired; superseded by v0.2 step-2/step-3")
@pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)
def test_import_pipeline_persists_records_and_is_idempotent(tmp_path):
    database_url = os.environ["PCE_TEST_DATABASE_URL"]
    engine = create_engine(database_url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    source = tmp_path / "gemini.json"
    rewritten_source = tmp_path / "gemini-rewritten.json"
    payload = _payload()
    _write_fixture(source, payload)
    _write_fixture(rewritten_source, payload, compact=True)

    first_summary = import_gemini_web_file(source, db_url=database_url)
    second_summary = import_gemini_web_file(source, db_url=database_url)
    rewritten_summary = import_gemini_web_file(rewritten_source, db_url=database_url)

    assert first_summary.raw_archive_status == "created"
    assert first_summary.conversations_created == 1
    assert first_summary.messages_created == 2
    assert second_summary.raw_archive_status == "already_imported"
    assert rewritten_summary.raw_archive_status == "created"
    assert rewritten_summary.conversations_created == 0
    assert rewritten_summary.conversations_skipped == 1
    assert rewritten_summary.messages_skipped == 2

    Session = sessionmaker(bind=engine)
    with Session() as session:
        raw_archives = session.scalars(select(RawArchiveItem)).all()
        conversations = session.scalars(select(Conversation)).all()
        messages = session.scalars(select(MessageRecord)).all()

    assert len(raw_archives) == 2
    assert raw_archives[0].payload == payload
    assert len(conversations) == 1
    assert conversations[0].source_conversation_id == "pipeline-conv-1"
    assert len(messages) == 2
    assert {message.role for message in messages} == {"user", "assistant"}
    assert {message.content for message in messages} == {"pipeline input", "pipeline output"}
