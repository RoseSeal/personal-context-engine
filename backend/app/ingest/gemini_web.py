from __future__ import annotations

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from app.ingest.base import ParsedConversation, ParsedMessage, ParseError, ParseResult

_PREFERRED_ZIP_MEMBER = "Takeout/Gemini Apps/My Activity.json"
_PREFERRED_HTML_MEMBERS = (
    "Takeout/My Activity/Gemini Apps/My Activity.html",
    "Takeout/My Activity/Gemini Apps/MyActivity.html",
    "Takeout/我的活动/Gemini Apps/我的活动记录.html",
)
_TIMESTAMP_PATTERN = re.compile(
    r"^(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日 "
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2}):(?P<second>\d{2}) GMT"
    r"(?P<offset_sign>[+-])(?P<offset_hour>\d{2}):(?P<offset_minute>\d{2})$"
)
_ENGLISH_TIMESTAMP_PATTERN = re.compile(
    r"^(?P<month_name>[A-Za-z]+) (?P<day>\d{1,2}), (?P<year>\d{4}), "
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2}):(?P<second>\d{2})\s*"
    r"(?P<period>AM|PM) GMT(?P<offset_sign>[+-])(?P<offset_hour>\d{2}):(?P<offset_minute>\d{2})$"
)
_MONTHS = {
    "January": 1,
    "February": 2,
    "March": 3,
    "April": 4,
    "May": 5,
    "June": 6,
    "July": 7,
    "August": 8,
    "September": 9,
    "October": 10,
    "November": 11,
    "December": 12,
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Sept": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}
_ATTACHED_FILE_PATTERN = re.compile(r"^Attached \d+ files?\.$")
_GENERATED_IMAGE_PATTERN = re.compile(r"^(?P<count>\d+) generated images?\.$")
_ATTACHMENT_LINE_PATTERN = re.compile(r"^-\s+.+\.(?:png|jpe?g|gif|webp)$", re.IGNORECASE)


class GeminiWebParser:
    def __init__(self, account_label: str | None = None) -> None:
        self.account_label = account_label

    def parse(self, path: Path) -> ParseResult:
        raw_payload, source_filename, source_format = self._load_export(path)
        if source_format == "html":
            conversations = self._parse_takeout_html(raw_payload)
        else:
            raw_conversations = self._extract_conversations(raw_payload)
            conversations = [
                self._parse_conversation(raw_conversation, index)
                for index, raw_conversation in enumerate(raw_conversations)
            ]
        return ParseResult(
            conversations=conversations,
            raw_payload=raw_payload,
            source_filename=source_filename,
        )

    def _load_export(self, path: Path) -> tuple[Any, str, str]:
        if not path.exists():
            raise ParseError(f"file not found: {path}")
        if path.is_dir():
            return self._load_export_from_directory(path)
        if path.suffix.lower() == ".zip":
            return self._load_export_from_zip(path)
        if path.suffix.lower() == ".html":
            return self._load_text_file(path), path.name, "html"
        return self._load_json_file(path), path.name, "json"

    def _load_export_from_directory(self, path: Path) -> tuple[Any, str, str]:
        target = self._select_directory_export_file(path)
        if target.suffix.lower() == ".html":
            return self._load_text_file(target), str(target.relative_to(path)), "html"
        return self._load_json_file(target), str(target.relative_to(path)), "json"

    def _load_export_from_zip(self, path: Path) -> tuple[Any, str, str]:
        try:
            with zipfile.ZipFile(path) as archive:
                member_name = self._select_zip_member(archive.namelist())
                with archive.open(member_name) as file:
                    if member_name.lower().endswith(".html"):
                        return file.read().decode("utf-8"), member_name, "html"
                    return json.load(file), member_name, "json"
        except zipfile.BadZipFile as exc:
            raise ParseError(f"invalid ZIP file: {path}") from exc
        except json.JSONDecodeError as exc:
            raise ParseError(f"invalid JSON in ZIP member: {exc}") from exc

    def _load_text_file(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")

    def _load_json_file(self, path: Path) -> list[Any] | dict[str, Any]:
        try:
            with path.open("r", encoding="utf-8") as file:
                return json.load(file)
        except json.JSONDecodeError as exc:
            raise ParseError(f"invalid JSON: {exc}") from exc

    def _select_directory_export_file(self, path: Path) -> Path:
        files = [file for file in path.rglob("*") if file.is_file()]
        for preferred_member in (_PREFERRED_ZIP_MEMBER, *_PREFERRED_HTML_MEMBERS):
            preferred_suffix = Path(preferred_member)
            for file in files:
                try:
                    relative = file.relative_to(path)
                except ValueError:
                    continue
                if relative.parts[-len(preferred_suffix.parts) :] == preferred_suffix.parts:
                    return file

        gemini_json_files = [
            file for file in files if "Gemini Apps" in file.parts and file.suffix.lower() == ".json"
        ]
        if len(gemini_json_files) == 1:
            return gemini_json_files[0]
        if len(gemini_json_files) > 1:
            raise ParseError(
                f"expected one Gemini Apps JSON file in directory, found {len(gemini_json_files)}"
            )

        gemini_html_files = [
            file
            for file in files
            if "Gemini Apps" in file.parts
            and file.suffix.lower() == ".html"
            and not file.name.startswith("report-")
        ]
        if len(gemini_html_files) == 1:
            return gemini_html_files[0]
        if len(gemini_html_files) > 1:
            raise ParseError(
                f"expected one Gemini Apps HTML file in directory, found {len(gemini_html_files)}"
            )

        json_files = [file for file in files if file.suffix.lower() == ".json"]
        if len(json_files) == 1:
            return json_files[0]
        html_files = [file for file in files if file.suffix.lower() == ".html"]
        if len(html_files) == 1:
            return html_files[0]
        raise ParseError(
            f"expected one JSON or HTML file in directory, found {len(json_files)} JSON and "
            f"{len(html_files)} HTML"
        )

    def _select_zip_member(self, names: list[str]) -> str:
        if _PREFERRED_ZIP_MEMBER in names:
            return _PREFERRED_ZIP_MEMBER
        for preferred_member in _PREFERRED_HTML_MEMBERS:
            if preferred_member in names:
                return preferred_member

        gemini_json_files = [
            name for name in names if "Gemini Apps/" in name and name.lower().endswith(".json")
        ]
        if len(gemini_json_files) == 1:
            return gemini_json_files[0]
        if len(gemini_json_files) > 1:
            raise ParseError(f"expected one Gemini Apps JSON file in ZIP, found {len(gemini_json_files)}")

        json_files = [name for name in names if name.lower().endswith(".json")]
        if len(json_files) == 1:
            return json_files[0]

        gemini_html_files = [
            name
            for name in names
            if "Gemini Apps/" in name
            and name.lower().endswith(".html")
            and not Path(name).name.startswith("report-")
        ]
        if len(gemini_html_files) == 1:
            return gemini_html_files[0]
        if len(gemini_html_files) > 1:
            raise ParseError(f"expected one Gemini Apps HTML file in ZIP, found {len(gemini_html_files)}")

        html_files = [name for name in names if name.lower().endswith(".html")]
        if len(html_files) == 1:
            return html_files[0]
        raise ParseError(
            f"expected one JSON or HTML file in ZIP, found {len(json_files)} JSON and {len(html_files)} HTML"
        )

    def _extract_conversations(self, raw_payload: list[Any] | dict[str, Any]) -> list[Any]:
        if isinstance(raw_payload, list):
            return raw_payload
        if isinstance(raw_payload, dict):
            for key in ("conversations", "items"):
                value = raw_payload.get(key)
                if isinstance(value, list):
                    return value
        raise ParseError(f"expected list at root, got {type(raw_payload).__name__}")

    def _parse_takeout_html(self, raw_html: str) -> list[ParsedConversation]:
        document = _TakeoutHtmlTreeParser().parse(raw_html)
        activity_nodes = [
            node for node in document.walk() if node.tag == "div" and "outer-cell" in node.class_names
        ]
        if not activity_nodes:
            raise ParseError("expected at least one Google Takeout activity entry in HTML")

        conversations = []
        for index, node in enumerate(activity_nodes):
            conversations.append(self._parse_activity_node(node, index))
        return conversations

    def _parse_activity_node(self, node: "_HtmlNode", index: int) -> ParsedConversation:
        content_cells = [
            child
            for child in node.walk()
            if child.tag == "div" and "content-cell" in child.class_names
        ]
        text_cells = [cell for cell in content_cells if "mdl-typography--text-right" not in cell.class_names]
        if not text_cells:
            raise ParseError(f"activity[{index}] does not contain a text content cell")

        activity_text = _normalize_text(text_cells[0].text_content())
        lines = [line.strip() for line in activity_text.splitlines() if line.strip()]
        timestamp_index, timestamp = self._find_activity_timestamp(lines, index)
        user_content, user_metadata = self._parse_activity_user_content(lines[:timestamp_index])
        assistant_content = "\n".join(lines[timestamp_index + 1 :]).strip()
        generated_image_count = self._generated_image_count(lines[:timestamp_index])
        attachments = self._activity_assets(node)

        messages = [
            ParsedMessage(
                source_message_id=None,
                role="user",
                content=user_content,
                timestamp=timestamp,
                metadata={
                    "export_format": "google_takeout_html",
                    "activity_index": index,
                    **user_metadata,
                    "attachments": attachments,
                    **self._account_metadata(),
                },
            )
        ]
        if assistant_content or generated_image_count:
            messages.append(
                ParsedMessage(
                    source_message_id=None,
                    role="assistant",
                    content=assistant_content or self._generated_image_fallback(generated_image_count),
                    timestamp=timestamp,
                    metadata={
                        "export_format": "google_takeout_html",
                        "activity_index": index,
                        "generated_image_count": generated_image_count,
                        "assets": attachments,
                        **self._account_metadata(),
                    },
                )
            )

        source_conversation_id = self._synthetic_activity_conversation_id(timestamp, messages, attachments)
        scoped_source_conversation_id = self._scoped_source_id(source_conversation_id)
        messages = [
            ParsedMessage(
                source_message_id=f"{scoped_source_conversation_id}:{message.role}",
                role=message.role,
                content=message.content,
                timestamp=message.timestamp,
                metadata=message.metadata,
            )
            for message in messages
        ]

        return ParsedConversation(
            source_conversation_id=scoped_source_conversation_id,
            title=None,
            started_at=timestamp,
            updated_at=timestamp,
            messages=messages,
            metadata={
                "export_format": "google_takeout_html",
                "activity_index": index,
                "attachments": attachments,
                "generated_image_count": generated_image_count,
                **self._account_metadata(),
            },
        )

    def _find_activity_timestamp(self, lines: list[str], index: int) -> tuple[int, datetime]:
        for line_index, line in enumerate(lines):
            timestamp = self._parse_activity_timestamp(line)
            if timestamp is not None:
                return line_index, timestamp
        raise ParseError(f"activity[{index}] does not contain a supported timestamp")

    def _parse_activity_timestamp(self, raw_timestamp: str) -> datetime | None:
        normalized_timestamp = raw_timestamp.replace("\u202f", " ")
        match = _TIMESTAMP_PATTERN.match(raw_timestamp)
        if match is not None:
            values = {
                key: int(value) for key, value in match.groupdict().items() if key not in {"offset_sign"}
            }
            return self._localized_timestamp_to_utc(
                year=values["year"],
                month=values["month"],
                day=values["day"],
                hour=values["hour"],
                minute=values["minute"],
                second=values["second"],
                offset_sign=match.group("offset_sign"),
                offset_hour=values["offset_hour"],
                offset_minute=values["offset_minute"],
            )

        english_match = _ENGLISH_TIMESTAMP_PATTERN.match(normalized_timestamp)
        if english_match is None:
            return None
        month = _MONTHS.get(english_match.group("month_name"))
        if month is None:
            return None
        hour = int(english_match.group("hour"))
        if english_match.group("period") == "PM" and hour != 12:
            hour += 12
        if english_match.group("period") == "AM" and hour == 12:
            hour = 0
        return self._localized_timestamp_to_utc(
            year=int(english_match.group("year")),
            month=month,
            day=int(english_match.group("day")),
            hour=hour,
            minute=int(english_match.group("minute")),
            second=int(english_match.group("second")),
            offset_sign=english_match.group("offset_sign"),
            offset_hour=int(english_match.group("offset_hour")),
            offset_minute=int(english_match.group("offset_minute")),
        )

    def _localized_timestamp_to_utc(
        self,
        year: int,
        month: int,
        day: int,
        hour: int,
        minute: int,
        second: int,
        offset_sign: str,
        offset_hour: int,
        offset_minute: int,
    ) -> datetime:
        offset_delta = timedelta(hours=offset_hour, minutes=offset_minute)
        if offset_sign == "-":
            offset_delta *= -1
        naive = datetime(year, month, day, hour, minute, second)
        return naive.replace(tzinfo=timezone(offset_delta)).astimezone(UTC)

    def _parse_activity_user_content(self, lines: list[str]) -> tuple[str, dict[str, Any]]:
        if not lines:
            raise ParseError("activity prompt is empty")

        prompt_lines = []
        attached_file_count = 0
        generated_image_count = 0
        for line_index, line in enumerate(lines):
            if line_index == 0 and line.startswith("Prompted "):
                line = line.removeprefix("Prompted ").strip()
            if _ATTACHED_FILE_PATTERN.match(line):
                attached_file_count += int(line.split()[1])
                continue
            generated_image_match = _GENERATED_IMAGE_PATTERN.match(line)
            if generated_image_match is not None:
                generated_image_count += int(generated_image_match.group("count"))
                continue
            if _ATTACHMENT_LINE_PATTERN.match(line):
                continue
            prompt_lines.append(line)

        content = "\n".join(prompt_lines).strip()
        if not content:
            content = "\n".join(lines).strip()
        return content, {
            "attached_file_count": attached_file_count,
            "generated_image_count": generated_image_count,
        }

    def _generated_image_count(self, lines: list[str]) -> int:
        count = 0
        for line in lines:
            match = _GENERATED_IMAGE_PATTERN.match(line)
            if match is not None:
                count += int(match.group("count"))
        return count

    def _generated_image_fallback(self, generated_image_count: int) -> str:
        if generated_image_count == 1:
            return "1 generated image."
        return f"{generated_image_count} generated images."

    def _activity_assets(self, node: "_HtmlNode") -> list[str]:
        assets = []
        for child in node.walk():
            if child.tag == "a":
                href = child.attrs.get("href")
                if href and not href.startswith(("http://", "https://", "mailto:")):
                    assets.append(href)
            if child.tag == "img":
                src = child.attrs.get("src")
                if src:
                    assets.append(src)
        return list(dict.fromkeys(assets))

    def _parse_conversation(self, raw_conversation: Any, index: int) -> ParsedConversation:
        if not isinstance(raw_conversation, dict):
            raise ParseError(f"conversation[{index}] must be an object")

        title = self._optional_string(raw_conversation, ("title", "name"))
        raw_messages = raw_conversation.get("messages", [])
        if raw_messages is None:
            raw_messages = []
        if not isinstance(raw_messages, list):
            raise ParseError(f"conversation[{index}].messages must be a list")

        source_conversation_id = self._optional_string(
            raw_conversation,
            ("conversationId", "conversation_id", "id"),
        )
        scoped_source_conversation_id = (
            self._scoped_source_id(source_conversation_id)
            if source_conversation_id is not None
            else None
        )
        parsed_messages = [
            self._parse_message(raw_message, message_index, scoped_source_conversation_id)
            for message_index, raw_message in enumerate(raw_messages)
        ]
        if source_conversation_id is None:
            source_conversation_id = self._synthetic_conversation_id(title, parsed_messages)
            scoped_source_conversation_id = self._scoped_source_id(source_conversation_id)
            parsed_messages = [
                ParsedMessage(
                    source_message_id=f"{scoped_source_conversation_id}:{message_index}",
                    role=message.role,
                    content=message.content,
                    timestamp=message.timestamp,
                    metadata={**message.metadata, **self._account_metadata()},
                )
                for message_index, message in enumerate(parsed_messages)
            ]

        started_at = self._conversation_started_at(raw_conversation, parsed_messages)
        updated_at = self._conversation_updated_at(parsed_messages, started_at)
        metadata = self._metadata_without(
            raw_conversation,
            {"conversationId", "conversation_id", "id", "title", "name", "time", "createTime", "messages"},
        )

        return ParsedConversation(
            source_conversation_id=scoped_source_conversation_id,
            title=title,
            started_at=started_at,
            updated_at=updated_at,
            messages=parsed_messages,
            metadata={**metadata, **self._account_metadata()},
        )

    def _parse_message(
        self,
        raw_message: Any,
        index: int,
        source_conversation_id: str | None,
    ) -> ParsedMessage:
        if not isinstance(raw_message, dict):
            raise ParseError(f"message[{index}] must be an object")

        role = self._parse_role(raw_message.get("author") or raw_message.get("role"))
        content = self._parse_content(raw_message.get("content"))
        timestamp = self._parse_timestamp(raw_message.get("timestamp") or raw_message.get("time"))
        source_message_id = self._optional_string(raw_message, ("messageId", "message_id", "id"))
        if source_message_id is None and source_conversation_id is not None:
            source_message_id = f"{source_conversation_id}:{index}"

        metadata = self._metadata_without(
            raw_message,
            {"messageId", "message_id", "id", "author", "role", "content", "timestamp", "time"},
        )
        return ParsedMessage(
            source_message_id=source_message_id,
            role=role,
            content=content,
            timestamp=timestamp,
            metadata={**metadata, **self._account_metadata()},
        )

    def _parse_role(self, raw_role: Any) -> str:
        if raw_role == "user":
            return "user"
        if raw_role in {"model", "assistant"}:
            return "assistant"
        raise ParseError(f"unsupported message role: {raw_role!r}")

    def _parse_content(self, raw_content: Any) -> str:
        if raw_content is None:
            return ""
        if isinstance(raw_content, str):
            return raw_content
        if isinstance(raw_content, dict):
            text = raw_content.get("text")
            return text if isinstance(text, str) else ""
        if isinstance(raw_content, list):
            parts = []
            for part in raw_content:
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
            return "\n".join(parts)
        raise ParseError(f"unsupported message content type: {type(raw_content).__name__}")

    def _parse_timestamp(self, raw_timestamp: Any) -> datetime | None:
        if raw_timestamp is None:
            return None
        if isinstance(raw_timestamp, (int, float)):
            return datetime.fromtimestamp(raw_timestamp, tz=UTC)
        if not isinstance(raw_timestamp, str):
            raise ParseError(f"unsupported timestamp type: {type(raw_timestamp).__name__}")
        value = raw_timestamp.strip()
        if not value:
            return None
        if value.endswith("Z"):
            value = f"{value[:-1]}+00:00"
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ParseError(f"invalid timestamp: {raw_timestamp}") from exc
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    def _conversation_started_at(
        self,
        raw_conversation: dict[str, Any],
        messages: list[ParsedMessage],
    ) -> datetime | None:
        explicit = self._parse_timestamp(raw_conversation.get("time") or raw_conversation.get("createTime"))
        message_timestamps = [message.timestamp for message in messages if message.timestamp is not None]
        if explicit is not None:
            message_timestamps.append(explicit)
        return min(message_timestamps) if message_timestamps else None

    def _conversation_updated_at(
        self,
        messages: list[ParsedMessage],
        started_at: datetime | None,
    ) -> datetime | None:
        message_timestamps = [message.timestamp for message in messages if message.timestamp is not None]
        if message_timestamps:
            return max(message_timestamps)
        return started_at

    def _synthetic_conversation_id(self, title: str | None, messages: list[ParsedMessage]) -> str:
        parts = [title or ""]
        parts.extend(f"{message.role}:{message.content}" for message in messages)
        digest = hashlib.sha256("||".join(parts).encode("utf-8")).hexdigest()
        return f"gemini_web:synthetic:{digest[:16]}"

    def _synthetic_activity_conversation_id(
        self,
        timestamp: datetime,
        messages: list[ParsedMessage],
        assets: list[str],
    ) -> str:
        parts = [timestamp.isoformat(), *assets]
        parts.extend(f"{message.role}:{message.content}" for message in messages)
        digest = hashlib.sha256("||".join(parts).encode("utf-8")).hexdigest()
        return f"gemini_web:activity:{digest[:16]}"

    def _scoped_source_id(self, source_id: str) -> str:
        if self.account_label is None:
            return source_id
        return f"account:{self.account_label}:{source_id}"

    def _account_metadata(self) -> dict[str, str]:
        if self.account_label is None:
            return {}
        return {"account_label": self.account_label}

    def _optional_string(self, source: dict[str, Any], keys: tuple[str, ...]) -> str | None:
        for key in keys:
            value = source.get(key)
            if isinstance(value, str) and value:
                return value
        return None

    def _metadata_without(self, source: dict[str, Any], excluded_keys: set[str]) -> dict[str, Any]:
        return {key: value for key, value in source.items() if key not in excluded_keys}


@dataclass
class _HtmlNode:
    tag: str
    attrs: dict[str, str]
    children: list["_HtmlNode | str"] = field(default_factory=list)

    @property
    def class_names(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def walk(self) -> list["_HtmlNode"]:
        nodes = [self]
        for child in self.children:
            if isinstance(child, _HtmlNode):
                nodes.extend(child.walk())
        return nodes

    def text_content(self) -> str:
        parts = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag == "br":
                parts.append("\n")
            else:
                if child.tag in {"p", "li"}:
                    parts.append("\n")
                parts.append(child.text_content())
                if child.tag in {"p", "li"}:
                    parts.append("\n")
        return "".join(parts)


class _TakeoutHtmlTreeParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _HtmlNode("document", {})
        self.stack = [self.root]

    def parse(self, raw_html: str) -> _HtmlNode:
        self.feed(raw_html)
        return self.root

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = _HtmlNode(tag, {key: value or "" for key, value in attrs})
        self.stack[-1].children.append(node)
        if tag not in {"br", "img", "meta", "link", "input"}:
            self.stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def _normalize_text(value: str) -> str:
    return value.replace("\xa0", " ")
