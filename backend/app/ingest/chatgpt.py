from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from app.ingest.base import ParseError, ParsedConversationV2, ParsedTurn
from app.ingest.zip_utils import open_export_member


@dataclass(frozen=True)
class ChatgptParseResult:
    conversations: list[ParsedConversationV2]
    source_filename: str
    export_cutoff: datetime | None
    cutoff_source: str


class ChatgptParser:
    """解析 ChatGPT 官方 data export 中的 conversations.json。"""

    _SUPPORTED_ROLES = {"user", "assistant"}
    _SKIPPED_ROLES = {"system", "tool"}
    _KNOWN_NON_TEXT_TYPES = {
        "multimodal_text",
        "code",
        "execution_output",
        "tool_result",
        "system_error",
    }

    def __init__(self, account_label: str | None = None) -> None:
        self._account_label = account_label

    def parse(
        self,
        path: Path,
        *,
        export_date_override: date | None = None,
    ) -> ChatgptParseResult:
        """解析 zip、目录或单独的 conversations.json 文件。"""
        path = Path(path)
        raw_data, source_filename, is_zip = self._read_input(path)
        payload = self._decode_payload(raw_data, source_filename)

        conversations: list[ParsedConversationV2] = []
        for index, conversation in enumerate(payload):
            if not isinstance(conversation, dict):
                raise ParseError(
                    f"conversation index {index} must be an object"
                )
            conversations.append(self._parse_conversation(conversation))

        export_cutoff, cutoff_source = self._resolve_export_cutoff(
            path,
            is_zip=is_zip,
            export_date_override=export_date_override,
        )
        return ChatgptParseResult(
            conversations=conversations,
            source_filename=source_filename,
            export_cutoff=export_cutoff,
            cutoff_source=cutoff_source,
        )

    def _read_input(self, path: Path) -> tuple[bytes, str, bool]:
        if not path.exists():
            raise ParseError(f"ChatGPT export input does not exist: {path}")

        if path.is_dir():
            candidates = self._find_directory_candidates(path)
            if not candidates:
                raise ParseError(
                    f"conversations.json not found in directory: {path}"
                )
            if len(candidates) > 1:
                names = ", ".join(
                    candidate.relative_to(path).as_posix()
                    for candidate in candidates
                )
                raise ParseError(
                    f"multiple conversations.json files found in directory "
                    f"{path}: {names}"
                )

            candidate = candidates[0]
            try:
                raw_data = candidate.read_bytes()
            except OSError as exc:
                raise ParseError(
                    f"failed to read ChatGPT export file: {candidate}"
                ) from exc
            return raw_data, candidate.relative_to(path).as_posix(), False

        if not path.is_file():
            raise ParseError(f"unsupported ChatGPT export input: {path}")

        if path.suffix.lower() == ".zip":
            raw_data, member_name = open_export_member(
                path,
                ("conversations.json",),
            )
            return raw_data, member_name, True

        if path.suffix.lower() == ".json":
            try:
                raw_data = path.read_bytes()
            except OSError as exc:
                raise ParseError(
                    f"failed to read ChatGPT export file: {path}"
                ) from exc
            return raw_data, path.name, False

        raise ParseError(
            f"unsupported ChatGPT export input type: {path}"
        )

    @staticmethod
    def _find_directory_candidates(path: Path) -> list[Path]:
        candidates: list[Path] = []
        direct_candidate = path / "conversations.json"
        if direct_candidate.is_file():
            candidates.append(direct_candidate)

        candidates.extend(
            candidate
            for candidate in path.glob("*/conversations.json")
            if candidate.is_file()
        )
        return sorted(candidates)

    @staticmethod
    def _decode_payload(
        raw_data: bytes,
        source_filename: str,
    ) -> list[Any]:
        try:
            payload = json.loads(raw_data)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ParseError(
                f"failed to decode JSON from {source_filename}: {exc}"
            ) from exc

        if not isinstance(payload, list):
            raise ParseError(
                f"top-level JSON in {source_filename} must be an array"
            )
        return payload

    def _parse_conversation(
        self,
        conversation: dict[str, Any],
    ) -> ParsedConversationV2:
        conversation_id_value = conversation.get("conversation_id")
        if not isinstance(conversation_id_value, str) or not conversation_id_value:
            raise ParseError("conversation is missing a valid conversation_id")
        conversation_id = conversation_id_value

        for required_field in ("current_node", "mapping"):
            if required_field not in conversation:
                raise ParseError(
                    f"missing field {required_field!r} in conversation "
                    f"{conversation_id}"
                )

        mapping = conversation["mapping"]
        if not isinstance(mapping, dict):
            raise ParseError(
                f"field 'mapping' must be an object in conversation "
                f"{conversation_id}"
            )

        main_chain = self._build_main_chain(
            conversation_id=conversation_id,
            current_node=conversation["current_node"],
            mapping=mapping,
        )

        turns: list[ParsedTurn] = []
        skipped_role_count = 0

        for node_id in main_chain:
            node = mapping[node_id]
            if not isinstance(node, dict):
                raise ParseError(
                    f"mapping node {node_id!r} must be an object in "
                    f"conversation {conversation_id}"
                )

            message = node.get("message")
            if message is None:
                continue
            if not isinstance(message, dict):
                raise ParseError(
                    f"message in node {node_id!r} must be an object or null "
                    f"in conversation {conversation_id}"
                )

            author = message.get("author")
            role = author.get("role") if isinstance(author, dict) else None
            if role not in self._SUPPORTED_ROLES:
                if role in self._SKIPPED_ROLES:
                    skipped_role_count += 1
                continue

            content, content_metadata = self._parse_content(
                message.get("content")
            )
            if not content.strip():
                continue

            message_id_value = message.get("id")
            if not isinstance(message_id_value, str) or not message_id_value:
                node_message_id = node.get("id")
                if isinstance(node_message_id, str) and node_message_id:
                    message_id_value = node_message_id
                else:
                    message_id_value = str(node_id)

            turn_index = len(turns)
            turn_metadata: dict[str, Any] = {
                "role": role,
                "turn_index": turn_index,
            }
            turn_metadata.update(content_metadata)

            turns.append(
                ParsedTurn(
                    source_id=self._turn_source_id(message_id_value),
                    occurred_at=self._parse_epoch(
                        message.get("create_time"),
                        field_name="message.create_time",
                        conversation_id=conversation_id,
                    ),
                    role=role,
                    content=content,
                    metadata=turn_metadata,
                )
            )

        platform_create_time = self._parse_epoch(
            conversation.get("create_time"),
            field_name="create_time",
            conversation_id=conversation_id,
        )
        platform_update_time = self._parse_epoch(
            conversation.get("update_time"),
            field_name="update_time",
            conversation_id=conversation_id,
        )

        metadata: dict[str, Any] = {
            "turn_count": len(turns),
            "skipped_role_count": skipped_role_count,
            "branch_count": len(mapping) - len(main_chain),
        }
        if platform_create_time is not None:
            metadata["platform_export_create_time"] = (
                platform_create_time.isoformat()
            )
        if platform_update_time is not None:
            metadata["platform_export_update_time"] = (
                platform_update_time.isoformat()
            )
        if self._account_label is not None:
            metadata["account_label"] = self._account_label

        title = conversation.get("title")
        if title is not None and not isinstance(title, str):
            title = str(title)

        return ParsedConversationV2(
            source_id=self._conversation_source_id(conversation_id),
            title=title,
            started_at=turns[0].occurred_at if turns else None,
            updated_at=turns[-1].occurred_at if turns else None,
            turns=turns,
            raw_payload=json.dumps(
                conversation,
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8"),
            raw_format="json",
            metadata=metadata,
        )

    @staticmethod
    def _build_main_chain(
        *,
        conversation_id: str,
        current_node: Any,
        mapping: dict[str, Any],
    ) -> list[str]:
        if not isinstance(current_node, str) or not current_node:
            raise ParseError(
                f"field 'current_node' must be a non-empty string in "
                f"conversation {conversation_id}"
            )

        reversed_chain: list[str] = []
        visited: set[str] = set()
        node_id: Any = current_node

        while node_id is not None:
            if not isinstance(node_id, str) or not node_id:
                raise ParseError(
                    f"invalid parent node reference {node_id!r} in "
                    f"conversation {conversation_id}"
                )
            if node_id in visited:
                raise ParseError(
                    f"cycle detected at node {node_id!r} in conversation "
                    f"{conversation_id}"
                )
            if node_id not in mapping:
                raise ParseError(
                    f"node {node_id!r} referenced by current_node or parent "
                    f"is missing from mapping in conversation "
                    f"{conversation_id}"
                )

            visited.add(node_id)
            reversed_chain.append(node_id)

            node = mapping[node_id]
            if not isinstance(node, dict):
                raise ParseError(
                    f"mapping node {node_id!r} must be an object in "
                    f"conversation {conversation_id}"
                )
            node_id = node.get("parent")

        reversed_chain.reverse()
        return reversed_chain

    @classmethod
    def _parse_content(
        cls,
        content: Any,
    ) -> tuple[str, dict[str, Any]]:
        if not isinstance(content, dict) or "parts" not in content:
            return "", {}

        parts = content.get("parts")
        if not isinstance(parts, list) or not parts:
            return "", {}

        content_type = content.get("content_type")
        metadata: dict[str, Any] = {}

        if content_type == "text":
            fragments = [part for part in parts if isinstance(part, str)]
        else:
            fragments = [
                part
                if isinstance(part, str)
                else json.dumps(part, ensure_ascii=False)
                for part in parts
            ]

            if content_type in cls._KNOWN_NON_TEXT_TYPES:
                metadata["non_text_content_type"] = content_type
            else:
                metadata["non_text_content_type"] = content_type
                metadata["non_text_content_type_unknown"] = True

        return "\n".join(fragments), metadata

    def _conversation_source_id(self, conversation_id: str) -> str:
        source_id = f"chatgpt:conv:{conversation_id}"
        return self._with_account_prefix(source_id)

    def _turn_source_id(self, message_id: str) -> str:
        source_id = f"chatgpt:msg:{message_id}"
        return self._with_account_prefix(source_id)

    def _with_account_prefix(self, source_id: str) -> str:
        if self._account_label is None:
            return source_id
        return f"account:{self._account_label}:{source_id}"

    @staticmethod
    def _parse_epoch(
        value: Any,
        *,
        field_name: str,
        conversation_id: str,
    ) -> datetime | None:
        if value is None:
            return None
        try:
            return datetime.fromtimestamp(value, tz=UTC)
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise ParseError(
                f"invalid epoch value for {field_name} in conversation "
                f"{conversation_id}: {value!r}"
            ) from exc

    @staticmethod
    def _resolve_export_cutoff(
        path: Path,
        *,
        is_zip: bool,
        export_date_override: date | None,
    ) -> tuple[datetime | None, str]:
        if export_date_override is not None:
            return (
                datetime(
                    export_date_override.year,
                    export_date_override.month,
                    export_date_override.day,
                    tzinfo=UTC,
                ),
                "cli_override",
            )

        if is_zip:
            try:
                modified_at = path.stat().st_mtime
            except OSError as exc:
                raise ParseError(
                    f"failed to read zip modification time: {path}"
                ) from exc
            return datetime.fromtimestamp(modified_at, tz=UTC), "zip_mtime"

        return None, "unknown"
