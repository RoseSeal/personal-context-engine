import json
import zipfile
from datetime import UTC

import pytest

from app.ingest.base import ParseError
from app.ingest.gemini_web import GeminiWebParser


def _write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def _sample_payload():
    return [
        {
            "conversationId": "conv-1",
            "title": "Parser test",
            "time": "2024-01-15T10:30:00.000Z",
            "messages": [
                {
                    "messageId": "msg-1",
                    "author": "user",
                    "content": [{"text": "hello"}, {"text": "world"}],
                    "timestamp": "2024-01-15T10:30:00.000Z",
                    "extra": "kept",
                },
                {
                    "messageId": "msg-2",
                    "author": "model",
                    "content": [{"text": "assistant reply"}],
                    "timestamp": "2024-01-15T10:31:00.000Z",
                },
            ],
            "conversationExtra": "kept",
        }
    ]


def test_parse_json_maps_conversations_and_messages(tmp_path):
    source = tmp_path / "gemini.json"
    _write_json(source, _sample_payload())

    result = GeminiWebParser().parse(source)

    assert result.source_filename == "gemini.json"
    assert result.raw_payload == _sample_payload()
    assert len(result.conversations) == 1

    conversation = result.conversations[0]
    assert conversation.source_conversation_id == "conv-1"
    assert conversation.title == "Parser test"
    assert conversation.started_at.isoformat() == "2024-01-15T10:30:00+00:00"
    assert conversation.updated_at.isoformat() == "2024-01-15T10:31:00+00:00"
    assert conversation.metadata == {"conversationExtra": "kept"}

    assert len(conversation.messages) == 2
    assert conversation.messages[0].source_message_id == "msg-1"
    assert conversation.messages[0].role == "user"
    assert conversation.messages[0].content == "hello\nworld"
    assert conversation.messages[0].timestamp.tzinfo == UTC
    assert conversation.messages[0].metadata == {"extra": "kept"}
    assert conversation.messages[1].role == "assistant"
    assert conversation.messages[1].content == "assistant reply"


def test_parse_json_scopes_source_ids_with_account_label(tmp_path):
    source = tmp_path / "gemini.json"
    _write_json(source, _sample_payload())

    conversation = GeminiWebParser(account_label="gemini-secondary").parse(source).conversations[0]

    assert conversation.source_conversation_id == "account:gemini-secondary:conv-1"
    assert conversation.metadata["account_label"] == "gemini-secondary"
    assert conversation.messages[0].metadata["account_label"] == "gemini-secondary"


def test_parse_generates_deterministic_ids_without_source_conversation_id(tmp_path):
    payload = [
        {
            "title": "Synthetic ID",
            "messages": [
                {"author": "user", "content": [{"text": "same input"}]},
                {"author": "model", "content": [{"text": "same output"}]},
            ],
        }
    ]
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    _write_json(first, payload)
    _write_json(second, payload)

    first_conversation = GeminiWebParser().parse(first).conversations[0]
    second_conversation = GeminiWebParser().parse(second).conversations[0]

    assert first_conversation.source_conversation_id == second_conversation.source_conversation_id
    assert first_conversation.source_conversation_id.startswith("gemini_web:synthetic:")
    assert first_conversation.messages[0].source_message_id == (
        f"{first_conversation.source_conversation_id}:0"
    )


def test_parse_zip_selects_gemini_apps_json(tmp_path):
    payload = _sample_payload()
    archive_path = tmp_path / "Takeout.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("Takeout/Gemini Apps/My Activity.json", json.dumps(payload))

    result = GeminiWebParser().parse(archive_path)

    assert result.source_filename == "Takeout/Gemini Apps/My Activity.json"
    assert len(result.conversations) == 1


def test_parse_takeout_html_maps_activity_entry(tmp_path):
    source = tmp_path / "My Activity.html"
    source.write_text(
        """
        <html><body><div class="mdl-grid">
          <div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">
            <div class="mdl-grid">
              <div class="header-cell mdl-cell mdl-cell--12-col">
                <p class="mdl-typography--title">Gemini Apps<br></p>
              </div>
              <div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">
                Prompted&nbsp;hello html<br>
                Attached 1 file.<br>
                - &nbsp;<a href="image_fixture.png">image_fixture.png</a><br>
                2026年1月25日 18:29:54 GMT+08:00<br>
                <p>assistant html reply</p>
              </div>
              <div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1 mdl-typography--text-right">
                <img src="image_fixture.png" class="image-preview"><br>
              </div>
              <div class="content-cell mdl-cell mdl-cell--12-col mdl-typography--caption">caption</div>
            </div>
          </div>
        </div></body></html>
        """,
        encoding="utf-8",
    )

    result = GeminiWebParser().parse(source)

    assert result.source_filename == "My Activity.html"
    assert result.raw_payload.startswith("\n        <html>")
    assert len(result.conversations) == 1

    conversation = result.conversations[0]
    assert conversation.source_conversation_id.startswith("gemini_web:activity:")
    assert conversation.started_at.isoformat() == "2026-01-25T10:29:54+00:00"
    assert conversation.metadata["export_format"] == "google_takeout_html"
    assert conversation.metadata["attachments"] == ["image_fixture.png"]

    assert len(conversation.messages) == 2
    assert conversation.messages[0].source_message_id == (
        f"{conversation.source_conversation_id}:user"
    )
    assert conversation.messages[0].role == "user"
    assert conversation.messages[0].content == "hello html"
    assert conversation.messages[0].metadata["attached_file_count"] == 1
    assert conversation.messages[1].source_message_id == (
        f"{conversation.source_conversation_id}:assistant"
    )
    assert conversation.messages[1].role == "assistant"
    assert conversation.messages[1].content == "assistant html reply"


def test_parse_takeout_html_scopes_activity_ids_with_account_label(tmp_path):
    source = tmp_path / "My Activity.html"
    source.write_text(
        """
        <div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">
          <div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">
            Prompted&nbsp;html account input<br>
            2026年1月25日 18:29:54 GMT+08:00<br>
            <p>html account output</p>
          </div>
        </div>
        """,
        encoding="utf-8",
    )

    conversation = GeminiWebParser(account_label="gemini-secondary").parse(source).conversations[0]

    assert conversation.source_conversation_id.startswith("account:gemini-secondary:gemini_web:activity:")
    assert conversation.metadata["account_label"] == "gemini-secondary"
    assert conversation.messages[0].source_message_id.startswith(
        "account:gemini-secondary:gemini_web:activity:"
    )
    assert conversation.messages[0].metadata["account_label"] == "gemini-secondary"


def test_parse_takeout_html_accepts_english_timestamp(tmp_path):
    source = tmp_path / "MyActivity.html"
    source.write_text(
        """
        <div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">
          <div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">
            Prompted&nbsp;english timestamp input<br>
            Apr 5, 2026, 11:57:47 AM GMT+08:00<br>
            <p>english timestamp output</p>
          </div>
        </div>
        """,
        encoding="utf-8",
    )

    conversation = GeminiWebParser().parse(source).conversations[0]

    assert conversation.started_at.isoformat() == "2026-04-05T03:57:47+00:00"
    assert conversation.messages[0].content == "english timestamp input"
    assert conversation.messages[1].content == "english timestamp output"


def test_parse_directory_selects_gemini_apps_html(tmp_path):
    source_dir = tmp_path / "Takeout"
    gemini_dir = source_dir / "我的活动" / "Gemini Apps"
    gemini_dir.mkdir(parents=True)
    (gemini_dir / "我的活动记录.html").write_text(
        """
        <div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">
          <div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">
            Prompted&nbsp;directory input<br>
            2026年1月25日 18:29:54 GMT+08:00<br>
            <p>directory reply</p>
          </div>
        </div>
        """,
        encoding="utf-8",
    )

    result = GeminiWebParser().parse(source_dir)

    assert result.source_filename == "我的活动/Gemini Apps/我的活动记录.html"
    assert len(result.conversations) == 1
    assert result.conversations[0].messages[0].content == "directory input"


def test_parse_directory_ignores_takeout_report_html(tmp_path):
    source_dir = tmp_path / "Takeout"
    gemini_dir = source_dir / "My Activity" / "Gemini Apps"
    gemini_dir.mkdir(parents=True)
    (gemini_dir / "MyActivity.html").write_text(
        """
        <div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">
          <div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">
            Prompted&nbsp;directory report input<br>
            2026年1月25日 18:29:54 GMT+08:00<br>
            <p>directory report reply</p>
          </div>
        </div>
        """,
        encoding="utf-8",
    )
    (gemini_dir / "report-fixture.html").write_text("<html>report</html>", encoding="utf-8")

    result = GeminiWebParser().parse(source_dir)

    assert result.source_filename == "My Activity/Gemini Apps/MyActivity.html"
    assert len(result.conversations) == 1
    assert result.conversations[0].messages[0].content == "directory report input"


def test_parse_invalid_root_raises_parse_error(tmp_path):
    source = tmp_path / "bad.json"
    _write_json(source, {"unexpected": []})

    with pytest.raises(ParseError, match="expected list at root"):
        GeminiWebParser().parse(source)


def test_parse_unknown_role_raises_parse_error(tmp_path):
    source = tmp_path / "bad-role.json"
    _write_json(source, [{"messages": [{"author": "system", "content": [{"text": "x"}]}]}])

    with pytest.raises(ParseError, match="unsupported message role"):
        GeminiWebParser().parse(source)
