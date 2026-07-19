from __future__ import annotations

import json
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.ingest.base import ParseError
from app.ingest.claude import ClaudeParser


def _write_json(
    tmp_path: Path,
    payload: object,
    filename: str = "conversations.json",
) -> Path:
    path = tmp_path / filename
    path.write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def _conversation(
    *,
    uuid: str = "conv-1",
    name: str = "测试会话",
    messages: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    conversation: dict[str, object] = {
        "uuid": uuid,
        "name": name,
        "created_at": "2025-01-01T00:00:00+00:00",
        "updated_at": "2025-01-03T00:00:00+00:00",
    }
    if messages is not None:
        conversation["chat_messages"] = messages
    return conversation


class TestClaudeMessageParsing:
    def test_sorts_messages_and_assigns_turn_indexes(
        self,
        tmp_path: Path,
    ) -> None:
        payload = [
            _conversation(
                messages=[
                    {
                        "uuid": "msg-late",
                        "text": "第三条",
                        "sender": "assistant",
                        "created_at": "2025-01-03T00:00:00+00:00",
                    },
                    {
                        "uuid": "msg-early",
                        "text": "第二条",
                        "sender": "human",
                        "created_at": "2025-01-01T00:00:00+00:00",
                    },
                    {
                        "uuid": "msg-undated",
                        "text": "第一条",
                        "sender": "human",
                        "created_at": None,
                    },
                ]
            )
        ]
        path = _write_json(tmp_path, payload)

        result = ClaudeParser().parse(path)
        conversation = result.conversations[0]

        assert [turn.content for turn in conversation.turns] == [
            "第一条",
            "第二条",
            "第三条",
        ]
        assert [turn.metadata["turn_index"] for turn in conversation.turns] == [
            0,
            1,
            2,
        ]
        assert conversation.started_at is None
        assert conversation.updated_at == datetime(
            2025,
            1,
            3,
            tzinfo=UTC,
        )

    def test_maps_roles_and_counts_unknown_senders(
        self,
        tmp_path: Path,
    ) -> None:
        payload = [
            _conversation(
                messages=[
                    {
                        "uuid": "msg-human",
                        "text": "问题",
                        "sender": "human",
                        "created_at": "2025-01-01T00:00:00+00:00",
                    },
                    {
                        "uuid": "msg-tool",
                        "text": "工具结果",
                        "sender": "tool",
                        "created_at": "2025-01-02T00:00:00+00:00",
                    },
                    {
                        "uuid": "msg-assistant",
                        "text": "回答",
                        "sender": "assistant",
                        "created_at": "2025-01-03T00:00:00+00:00",
                    },
                ]
            )
        ]
        path = _write_json(tmp_path, payload)

        conversation = ClaudeParser().parse(path).conversations[0]

        assert [turn.role for turn in conversation.turns] == [
            "user",
            "assistant",
        ]
        assert conversation.metadata["turn_count"] == 2
        assert conversation.metadata["skipped_sender_count"] == 1

    def test_builds_attachment_placeholder_and_preserves_items(
        self,
        tmp_path: Path,
    ) -> None:
        attachment_items = [
            {"file_name": "one.txt"},
            {"file_name": "two.png"},
        ]
        file_items = [{"file_name": "three.pdf"}]
        payload = [
            _conversation(
                messages=[
                    {
                        "uuid": "msg-attachment",
                        "text": "   ",
                        "sender": "human",
                        "created_at": "2025-01-01T00:00:00+00:00",
                        "attachments": attachment_items,
                        "files": file_items,
                    }
                ]
            )
        ]
        path = _write_json(tmp_path, payload)

        turn = ClaudeParser().parse(path).conversations[0].turns[0]

        assert turn.content == "[attached 3 item(s)]"
        assert turn.metadata["attachments"] == attachment_items + file_items

    def test_drops_empty_message_without_attachments(
        self,
        tmp_path: Path,
    ) -> None:
        payload = [
            _conversation(
                messages=[
                    {
                        "uuid": "msg-empty",
                        "text": "",
                        "sender": "human",
                        "created_at": "2025-01-01T00:00:00+00:00",
                    },
                    {
                        "uuid": "msg-kept",
                        "text": "保留",
                        "sender": "assistant",
                        "created_at": "2025-01-02T00:00:00+00:00",
                    },
                ]
            )
        ]
        path = _write_json(tmp_path, payload)

        conversation = ClaudeParser().parse(path).conversations[0]

        assert [turn.source_id for turn in conversation.turns] == [
            "claude:msg:msg-kept"
        ]
        assert conversation.metadata["turn_count"] == 1


class TestClaudeIdentityAndMetadata:
    def test_source_ids_are_stable_and_account_scoped(
        self,
        tmp_path: Path,
    ) -> None:
        payload = [
            _conversation(
                uuid="conv-stable",
                messages=[
                    {
                        "uuid": "msg-stable",
                        "text": "内容",
                        "sender": "human",
                        "created_at": "2025-01-01T00:00:00+00:00",
                    }
                ],
            )
        ]
        path = _write_json(tmp_path, payload)

        parser = ClaudeParser()
        first = parser.parse(path).conversations[0]
        second = parser.parse(path).conversations[0]
        scoped = ClaudeParser(account_label="rose").parse(path).conversations[0]

        assert first.source_id == second.source_id == "claude:conv:conv-stable"
        assert (
            first.turns[0].source_id
            == second.turns[0].source_id
            == "claude:msg:msg-stable"
        )
        assert scoped.source_id == (
            "account:rose:claude:conv:conv-stable"
        )
        assert scoped.turns[0].source_id == (
            "account:rose:claude:msg:msg-stable"
        )
        assert scoped.metadata["account_label"] == "rose"

    def test_empty_name_becomes_none(self, tmp_path: Path) -> None:
        path = _write_json(
            tmp_path,
            [_conversation(name="", messages=[])],
        )

        conversation = ClaudeParser().parse(path).conversations[0]

        assert conversation.title is None

    def test_missing_chat_messages_produces_empty_conversation(
        self,
        tmp_path: Path,
    ) -> None:
        path = _write_json(tmp_path, [_conversation(messages=None)])

        conversation = ClaudeParser().parse(path).conversations[0]

        assert conversation.turns == []
        assert conversation.started_at is None
        assert conversation.updated_at is None
        assert conversation.metadata["turn_count"] == 0

    def test_missing_conversation_uuid_raises_parse_error(
        self,
        tmp_path: Path,
    ) -> None:
        path = _write_json(
            tmp_path,
            [{"name": "缺少 UUID", "chat_messages": []}],
        )

        with pytest.raises(ParseError):
            ClaudeParser().parse(path)


class TestClaudeInputAndCutoff:
    def test_zip_uses_member_and_zip_mtime_cutoff(
        self,
        tmp_path: Path,
    ) -> None:
        zip_path = tmp_path / "claude-export.zip"
        payload = [_conversation(messages=[])]
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.writestr(
                "export/conversations.json",
                json.dumps(payload),
            )

        result = ClaudeParser().parse(zip_path)

        assert len(result.conversations) == 1
        assert result.source_filename == "export/conversations.json"
        assert result.cutoff_source == "zip_mtime"
        assert result.export_cutoff == datetime.fromtimestamp(
            zip_path.stat().st_mtime,
            tz=UTC,
        )

    def test_override_takes_precedence_over_zip_mtime(
        self,
        tmp_path: Path,
    ) -> None:
        zip_path = tmp_path / "claude-export.zip"
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.writestr("conversations.json", "[]")

        result = ClaudeParser().parse(
            zip_path,
            export_date_override=date(2025, 4, 5),
        )

        assert result.export_cutoff == datetime(2025, 4, 5, tzinfo=UTC)
        assert result.cutoff_source == "cli_override"

    def test_bare_json_without_override_has_unknown_cutoff(
        self,
        tmp_path: Path,
    ) -> None:
        path = _write_json(tmp_path, [])

        result = ClaudeParser().parse(path)

        assert result.conversations == []
        assert result.export_cutoff is None
        assert result.cutoff_source == "unknown"

    def test_reads_unique_json_from_one_level_subdirectory(
        self,
        tmp_path: Path,
    ) -> None:
        export_directory = tmp_path / "export"
        nested_directory = export_directory / "claude-data"
        nested_directory.mkdir(parents=True)
        _write_json(nested_directory, [_conversation(messages=[])])

        result = ClaudeParser().parse(export_directory)

        assert len(result.conversations) == 1
        assert result.source_filename == "conversations.json"

    def test_multiple_directory_candidates_raise_parse_error(
        self,
        tmp_path: Path,
    ) -> None:
        export_directory = tmp_path / "export"
        first_directory = export_directory / "first"
        second_directory = export_directory / "second"
        first_directory.mkdir(parents=True)
        second_directory.mkdir(parents=True)
        _write_json(first_directory, [])
        _write_json(second_directory, [])

        with pytest.raises(ParseError):
            ClaudeParser().parse(export_directory)

    def test_non_array_top_level_raises_parse_error(
        self,
        tmp_path: Path,
    ) -> None:
        path = _write_json(tmp_path, {"conversations": []})

        with pytest.raises(ParseError):
            ClaudeParser().parse(path)
