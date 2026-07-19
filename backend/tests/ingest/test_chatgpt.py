from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from zipfile import ZipFile

import pytest

from app.ingest.base import ParseError
from app.ingest.chatgpt import ChatgptParser


def _message(
    message_id: str,
    role: str,
    parts: list[object],
    *,
    create_time: float | None = None,
    content_type: str = "text",
) -> dict[str, object]:
    return {
        "id": message_id,
        "author": {"role": role},
        "create_time": create_time,
        "content": {
            "content_type": content_type,
            "parts": parts,
        },
    }


def _node(
    node_id: str,
    parent: str | None,
    message: dict[str, object] | None,
    *,
    children: list[str] | None = None,
) -> dict[str, object]:
    return {
        "id": node_id,
        "message": message,
        "parent": parent,
        "children": children or [],
    }


def _conversation(
    *,
    conversation_id: str = "conversation-1",
    current_node: str = "message-1",
    mapping: dict[str, dict[str, object]] | None = None,
) -> dict[str, object]:
    if mapping is None:
        mapping = {
            "root": _node("root", None, None, children=["message-1"]),
            "message-1": _node(
                "message-1",
                "root",
                _message(
                    "message-1",
                    "user",
                    ["Hello"],
                    create_time=1_700_000_010.0,
                ),
            ),
        }

    return {
        "title": "Test conversation",
        "create_time": 1_700_000_000.0,
        "update_time": 1_700_000_100.0,
        "conversation_id": conversation_id,
        "current_node": current_node,
        "mapping": mapping,
    }


def _write_json(path: Path, payload: object) -> Path:
    path.write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


class TestMainChain:
    def test_reconstructs_main_chain_and_counts_edit_branch(
        self,
        tmp_path: Path,
    ) -> None:
        mapping = {
            "root": _node(
                "root",
                None,
                None,
                children=["user-1"],
            ),
            "user-1": _node(
                "user-1",
                "root",
                _message(
                    "user-1",
                    "user",
                    ["First question"],
                    create_time=1_700_000_010.0,
                ),
                children=["assistant-1", "assistant-edited"],
            ),
            "assistant-1": _node(
                "assistant-1",
                "user-1",
                _message(
                    "assistant-1",
                    "assistant",
                    ["First answer"],
                    create_time=1_700_000_020.0,
                ),
                children=["user-2"],
            ),
            "assistant-edited": _node(
                "assistant-edited",
                "user-1",
                _message(
                    "assistant-edited",
                    "assistant",
                    ["Edited answer"],
                    create_time=1_700_000_025.0,
                ),
            ),
            "user-2": _node(
                "user-2",
                "assistant-1",
                _message(
                    "user-2",
                    "user",
                    ["Follow-up"],
                    create_time=1_700_000_030.0,
                ),
            ),
        }
        source = _write_json(
            tmp_path / "conversations.json",
            [
                _conversation(
                    current_node="user-2",
                    mapping=mapping,
                )
            ],
        )

        result = ChatgptParser().parse(source)

        assert len(result.conversations) == 1
        parsed = result.conversations[0]
        assert [turn.content for turn in parsed.turns] == [
            "First question",
            "First answer",
            "Follow-up",
        ]
        assert [turn.role for turn in parsed.turns] == [
            "user",
            "assistant",
            "user",
        ]
        assert parsed.metadata["turn_count"] == 3
        assert parsed.metadata["branch_count"] == 1
        assert parsed.started_at == datetime.fromtimestamp(
            1_700_000_010.0,
            tz=UTC,
        )
        assert parsed.updated_at == datetime.fromtimestamp(
            1_700_000_030.0,
            tz=UTC,
        )
        assert parsed.metadata["platform_export_create_time"] == (
            "2023-11-14T22:13:20+00:00"
        )
        assert parsed.metadata["platform_export_update_time"] == (
            "2023-11-14T22:15:00+00:00"
        )

    def test_skips_system_and_tool_roles(
        self,
        tmp_path: Path,
    ) -> None:
        mapping = {
            "root": _node("root", None, None),
            "system-1": _node(
                "system-1",
                "root",
                _message("system-1", "system", ["Instructions"]),
            ),
            "tool-1": _node(
                "tool-1",
                "system-1",
                _message("tool-1", "tool", ["Tool output"]),
            ),
            "user-1": _node(
                "user-1",
                "tool-1",
                _message("user-1", "user", ["Visible"]),
            ),
        }
        source = _write_json(
            tmp_path / "conversations.json",
            [
                _conversation(
                    current_node="user-1",
                    mapping=mapping,
                )
            ],
        )

        parsed = ChatgptParser().parse(source).conversations[0]

        assert [turn.content for turn in parsed.turns] == ["Visible"]
        assert parsed.metadata["skipped_role_count"] == 2
        assert parsed.metadata["branch_count"] == 0

    def test_discards_blank_messages(
        self,
        tmp_path: Path,
    ) -> None:
        mapping = {
            "root": _node("root", None, None),
            "blank": _node(
                "blank",
                "root",
                _message("blank", "user", [""]),
            ),
            "assistant-1": _node(
                "assistant-1",
                "blank",
                _message("assistant-1", "assistant", ["Answer"]),
            ),
        }
        source = _write_json(
            tmp_path / "conversations.json",
            [
                _conversation(
                    current_node="assistant-1",
                    mapping=mapping,
                )
            ],
        )

        parsed = ChatgptParser().parse(source).conversations[0]

        assert [turn.content for turn in parsed.turns] == ["Answer"]
        assert parsed.turns[0].metadata["turn_index"] == 0
        assert parsed.metadata["turn_count"] == 1
        assert parsed.metadata["skipped_role_count"] == 0


class TestContent:
    def test_parses_multimodal_text_parts(
        self,
        tmp_path: Path,
    ) -> None:
        mapping = {
            "root": _node("root", None, None),
            "message-1": _node(
                "message-1",
                "root",
                _message(
                    "message-1",
                    "user",
                    [
                        "Describe this",
                        {"asset_pointer": "file-service://image-1"},
                        ["nested", "content"],
                    ],
                    content_type="multimodal_text",
                ),
            ),
        }
        source = _write_json(
            tmp_path / "conversations.json",
            [_conversation(mapping=mapping)],
        )

        turn = ChatgptParser().parse(source).conversations[0].turns[0]

        assert turn.content == (
            'Describe this\n'
            '{"asset_pointer": "file-service://image-1"}\n'
            '["nested", "content"]'
        )
        assert (
            turn.metadata["non_text_content_type"]
            == "multimodal_text"
        )
        assert "non_text_content_type_unknown" not in turn.metadata

    def test_marks_unknown_content_type(
        self,
        tmp_path: Path,
    ) -> None:
        mapping = {
            "root": _node("root", None, None),
            "message-1": _node(
                "message-1",
                "root",
                _message(
                    "message-1",
                    "assistant",
                    ["Result", {"value": 42}],
                    content_type="future_content_type",
                ),
            ),
        }
        source = _write_json(
            tmp_path / "conversations.json",
            [_conversation(mapping=mapping)],
        )

        turn = ChatgptParser().parse(source).conversations[0].turns[0]

        assert turn.content == 'Result\n{"value": 42}'
        assert (
            turn.metadata["non_text_content_type"]
            == "future_content_type"
        )
        assert turn.metadata["non_text_content_type_unknown"] is True


class TestSourceIds:
    def test_source_ids_are_stable_and_support_account_prefix(
        self,
        tmp_path: Path,
    ) -> None:
        source = _write_json(
            tmp_path / "conversations.json",
            [_conversation()],
        )

        first = ChatgptParser().parse(source).conversations[0]
        second = ChatgptParser().parse(source).conversations[0]
        prefixed = ChatgptParser(
            account_label="personal",
        ).parse(source).conversations[0]

        assert first.source_id == second.source_id
        assert first.source_id == "chatgpt:conv:conversation-1"
        assert first.turns[0].source_id == second.turns[0].source_id
        assert first.turns[0].source_id == "chatgpt:msg:message-1"
        assert (
            prefixed.source_id
            == "account:personal:chatgpt:conv:conversation-1"
        )
        assert (
            prefixed.turns[0].source_id
            == "account:personal:chatgpt:msg:message-1"
        )
        assert prefixed.metadata["account_label"] == "personal"


class TestInvalidGraphs:
    @pytest.mark.parametrize("missing_field", ["current_node", "mapping"])
    def test_rejects_missing_required_conversation_fields(
        self,
        tmp_path: Path,
        missing_field: str,
    ) -> None:
        conversation = _conversation()
        del conversation[missing_field]
        source = _write_json(
            tmp_path / f"missing-{missing_field}.json",
            [conversation],
        )

        with pytest.raises(
            ParseError,
            match=rf"{missing_field}.*conversation-1",
        ):
            ChatgptParser().parse(source)

    def test_rejects_parent_cycle(
        self,
        tmp_path: Path,
    ) -> None:
        mapping = {
            "node-a": _node(
                "node-a",
                "node-b",
                _message("node-a", "user", ["A"]),
            ),
            "node-b": _node(
                "node-b",
                "node-a",
                _message("node-b", "assistant", ["B"]),
            ),
        }
        source = _write_json(
            tmp_path / "cycle.json",
            [
                _conversation(
                    current_node="node-a",
                    mapping=mapping,
                )
            ],
        )

        with pytest.raises(ParseError, match="cycle.*conversation-1"):
            ChatgptParser().parse(source)

    def test_rejects_missing_parent_node(
        self,
        tmp_path: Path,
    ) -> None:
        mapping = {
            "message-1": _node(
                "message-1",
                "missing-parent",
                _message("message-1", "user", ["Hello"]),
            ),
        }
        source = _write_json(
            tmp_path / "missing-parent.json",
            [_conversation(mapping=mapping)],
        )

        with pytest.raises(
            ParseError,
            match="missing-parent.*mapping.*conversation-1",
        ):
            ChatgptParser().parse(source)


class TestInputAndCutoff:
    def test_zip_uses_zip_utils_and_zip_mtime(
        self,
        tmp_path: Path,
    ) -> None:
        zip_path = tmp_path / "chatgpt-export.zip"
        payload = json.dumps([_conversation()]).encode("utf-8")
        with ZipFile(zip_path, "w") as archive:
            archive.writestr("export/conversations.json", payload)

        result = ChatgptParser().parse(zip_path)

        assert result.source_filename == "export/conversations.json"
        assert len(result.conversations) == 1
        assert result.cutoff_source == "zip_mtime"
        assert result.export_cutoff == datetime.fromtimestamp(
            zip_path.stat().st_mtime,
            tz=UTC,
        )

    def test_override_takes_precedence_over_zip_mtime(
        self,
        tmp_path: Path,
    ) -> None:
        zip_path = tmp_path / "chatgpt-export.zip"
        with ZipFile(zip_path, "w") as archive:
            archive.writestr(
                "conversations.json",
                json.dumps([_conversation()]),
            )

        result = ChatgptParser().parse(
            zip_path,
            export_date_override=date(2025, 2, 3),
        )

        assert result.cutoff_source == "cli_override"
        assert result.export_cutoff == datetime(2025, 2, 3, tzinfo=UTC)

    def test_json_without_override_has_unknown_cutoff(
        self,
        tmp_path: Path,
    ) -> None:
        source = _write_json(
            tmp_path / "conversations.json",
            [_conversation()],
        )

        result = ChatgptParser().parse(source)

        assert result.source_filename == "conversations.json"
        assert result.cutoff_source == "unknown"
        assert result.export_cutoff is None


class TestJsonPayload:
    def test_rejects_non_array_top_level_json(
        self,
        tmp_path: Path,
    ) -> None:
        source = _write_json(
            tmp_path / "conversations.json",
            {"conversations": []},
        )

        with pytest.raises(ParseError, match="top-level JSON.*array"):
            ChatgptParser().parse(source)
