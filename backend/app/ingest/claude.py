from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from app.ingest.base import ParseError, ParsedConversationV2, ParsedTurn
from app.ingest.zip_utils import open_export_member


@dataclass(frozen=True)
class ClaudeParseResult:
    conversations: list[ParsedConversationV2]
    source_filename: str
    export_cutoff: datetime | None
    cutoff_source: str


class ClaudeParser:
    """解析 Claude 官方 data export 中的 conversations.json。"""

    def __init__(self, account_label: str | None = None) -> None:
        self.account_label = account_label

    def parse(
        self,
        path: Path,
        *,
        export_date_override: date | None = None,
    ) -> ClaudeParseResult:
        """解析 Claude 导出文件，并转换为统一会话中间体。"""
        raw, source_filename, is_zip = self._read_source(path)
        payload = self._decode_payload(raw)

        conversations = [
            self._parse_conversation(conversation, index)
            for index, conversation in enumerate(payload)
        ]
        export_cutoff, cutoff_source = self._resolve_export_cutoff(
            path,
            is_zip=is_zip,
            export_date_override=export_date_override,
        )

        return ClaudeParseResult(
            conversations=conversations,
            source_filename=source_filename,
            export_cutoff=export_cutoff,
            cutoff_source=cutoff_source,
        )

    def _read_source(self, path: Path) -> tuple[bytes, str, bool]:
        if not path.exists():
            raise ParseError(f"Claude 导出路径不存在: {path}")

        if path.is_dir():
            source_path = self._find_directory_source(path)
            try:
                return source_path.read_bytes(), source_path.name, False
            except OSError as exc:
                raise ParseError(
                    f"无法读取 Claude conversations.json: {source_path}"
                ) from exc

        if not path.is_file():
            raise ParseError(f"Claude 导出路径不是文件或目录: {path}")

        if path.suffix.lower() == ".zip":
            raw, member_name = open_export_member(
                path,
                ("conversations.json",),
            )
            return raw, member_name, True

        if path.suffix.lower() != ".json":
            raise ParseError(f"不支持的 Claude 导出文件类型: {path}")

        try:
            return path.read_bytes(), path.name, False
        except OSError as exc:
            raise ParseError(f"无法读取 Claude JSON 文件: {path}") from exc

    @staticmethod
    def _find_directory_source(path: Path) -> Path:
        candidates: list[Path] = []

        direct_candidate = path / "conversations.json"
        if direct_candidate.is_file():
            candidates.append(direct_candidate)

        candidates.extend(
            candidate
            for candidate in path.glob("*/conversations.json")
            if candidate.is_file()
        )

        if not candidates:
            raise ParseError(
                f"Claude 导出目录中未找到 conversations.json: {path}"
            )
        if len(candidates) > 1:
            raise ParseError(
                f"Claude 导出目录中存在多个 conversations.json: {path}"
            )

        return candidates[0]

    @staticmethod
    def _decode_payload(raw: bytes) -> list[Any]:
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ParseError("Claude conversations.json 解码失败") from exc

        if not isinstance(payload, list):
            raise ParseError("Claude conversations.json 顶层必须是数组")

        return payload

    def _parse_conversation(
        self,
        conversation: Any,
        conversation_index: int,
    ) -> ParsedConversationV2:
        if not isinstance(conversation, dict):
            raise ParseError(
                f"Claude conversation 必须是对象: index={conversation_index}"
            )
        if "uuid" not in conversation:
            raise ParseError(
                f"Claude conversation 缺少 uuid: index={conversation_index}"
            )

        conversation_uuid = conversation["uuid"]
        messages = conversation.get("chat_messages", [])
        if not isinstance(messages, list):
            raise ParseError(
                "Claude conversation 的 chat_messages 必须是数组: "
                f"uuid={conversation_uuid}"
            )

        sorted_messages = self._sort_messages(messages, conversation_uuid)
        turns, skipped_sender_count = self._parse_turns(
            sorted_messages,
            conversation_uuid,
        )

        name = conversation.get("name")
        title = None if name in (None, "") else name

        metadata: dict[str, Any] = {
            "turn_count": len(turns),
            "skipped_sender_count": skipped_sender_count,
        }
        if conversation.get("created_at") is not None:
            metadata["platform_export_create_time"] = conversation["created_at"]
        if conversation.get("updated_at") is not None:
            metadata["platform_export_update_time"] = conversation["updated_at"]
        if self.account_label is not None:
            metadata["account_label"] = self.account_label

        raw_payload = json.dumps(
            conversation,
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")

        return ParsedConversationV2(
            source_id=self._source_id("conv", conversation_uuid),
            title=title,
            started_at=turns[0].occurred_at if turns else None,
            updated_at=turns[-1].occurred_at if turns else None,
            turns=turns,
            raw_payload=raw_payload,
            raw_format="json",
            metadata=metadata,
        )

    @staticmethod
    def _sort_messages(
        messages: list[Any],
        conversation_uuid: Any,
    ) -> list[tuple[dict[str, Any], datetime | None]]:
        prepared: list[tuple[dict[str, Any], datetime | None]] = []

        for message_index, message in enumerate(messages):
            if not isinstance(message, dict):
                raise ParseError(
                    "Claude chat_message 必须是对象: "
                    f"conversation={conversation_uuid}, index={message_index}"
                )
            prepared.append(
                (message, ClaudeParser._parse_datetime(message.get("created_at")))
            )

        earliest = datetime.min.replace(tzinfo=UTC)
        prepared.sort(
            key=lambda item: (
                item[1] if item[1] is not None else earliest
            )
        )
        return prepared

    def _parse_turns(
        self,
        messages: list[tuple[dict[str, Any], datetime | None]],
        conversation_uuid: Any,
    ) -> tuple[list[ParsedTurn], int]:
        turns: list[ParsedTurn] = []
        skipped_sender_count = 0

        for message, occurred_at in messages:
            sender = message.get("sender")
            if sender == "human":
                role = "user"
            elif sender == "assistant":
                role = "assistant"
            else:
                skipped_sender_count += 1
                continue

            attachments = self._attachment_items(message.get("attachments"))
            attachments.extend(self._attachment_items(message.get("files")))

            text = message.get("text")
            if isinstance(text, str) and text.strip():
                content = text
            elif attachments:
                content = f"[attached {len(attachments)} item(s)]"
            else:
                continue

            if "uuid" not in message:
                raise ParseError(
                    "Claude chat_message 缺少 uuid: "
                    f"conversation={conversation_uuid}"
                )

            turn_metadata: dict[str, Any] = {
                "role": role,
                "turn_index": len(turns),
            }
            if attachments:
                turn_metadata["attachments"] = attachments

            turns.append(
                ParsedTurn(
                    source_id=self._source_id("msg", message["uuid"]),
                    occurred_at=occurred_at,
                    role=role,
                    content=content,
                    metadata=turn_metadata,
                )
            )

        return turns, skipped_sender_count

    @staticmethod
    def _attachment_items(value: Any) -> list[Any]:
        if isinstance(value, list):
            return list(value)
        return []

    def _source_id(self, entity: str, uuid: Any) -> str:
        source_id = f"claude:{entity}:{uuid}"
        if self.account_label is None:
            return source_id
        return f"account:{self.account_label}:{source_id}"

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if not isinstance(value, str):
            return None

        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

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
                return (
                    datetime.fromtimestamp(path.stat().st_mtime, tz=UTC),
                    "zip_mtime",
                )
            except OSError as exc:
                raise ParseError(
                    f"无法读取 Claude zip 文件修改时间: {path}"
                ) from exc

        return None, "unknown"
