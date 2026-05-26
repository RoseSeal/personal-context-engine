"""gemini_web — v0.2 Google Takeout HTML 解析器。

每条 outer-cell 节点映射为一个 ParsedActivity；不再产出 ParsedConversation。
JSON 导出格式在 v0.2 范围内不受支持（Google Takeout 不输出 conversation-level JSON）。
"""
from __future__ import annotations

import hashlib
import re
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from app.ingest.base import ParsedActivity, ParseError

# ---------------------------------------------------------------------------
# Preferred member paths inside Takeout archives
# ---------------------------------------------------------------------------
_PREFERRED_HTML_MEMBERS = (
    "Takeout/My Activity/Gemini Apps/My Activity.html",
    "Takeout/My Activity/Gemini Apps/MyActivity.html",
    "Takeout/我的活动/Gemini Apps/我的活动记录.html",
)

# ---------------------------------------------------------------------------
# Timestamp regexes
# ---------------------------------------------------------------------------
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
    "January": 1, "February": 2, "March": 3, "April": 4,
    "May": 5, "June": 6, "July": 7, "August": 8,
    "September": 9, "October": 10, "November": 11, "December": 12,
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4,
    "Jun": 6, "Jul": 7, "Aug": 8, "Sep": 9, "Sept": 9,
    "Oct": 10, "Nov": 11, "Dec": 12,
}

# ---------------------------------------------------------------------------
# User-content filter regexes
# ---------------------------------------------------------------------------
_ATTACHED_FILE_PATTERN = re.compile(r"^Attached \d+ files?\.$")
_GENERATED_IMAGE_PATTERN = re.compile(r"^(?P<count>\d+) generated images?\.$")
_ATTACHMENT_LINE_PATTERN = re.compile(r"^-\s+.+\.(?:png|jpe?g|gif|webp)$", re.IGNORECASE)

# ---------------------------------------------------------------------------
# Export cutoff patterns
# ---------------------------------------------------------------------------
_TAKEOUT_ZIP_PATTERN = re.compile(
    r"^takeout-(?P<date>\d{8})(?:T(?P<time>\d{6})Z)?(?:-\d+)?\.zip$",
    re.IGNORECASE,
)
_MANIFEST_DATE_PATTERN = re.compile(
    r"Archive created[:：]\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2})"
)

# ---------------------------------------------------------------------------
# HTML serialisation helpers (for stable raw_html_fragment bytes)
# ---------------------------------------------------------------------------
_VOID_TAGS: frozenset[str] = frozenset({"br", "img", "meta", "link", "input"})
_ATTR_ESCAPES = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})


def _serialize_node(node: "_HtmlNode") -> str:
    """深度优先序列化 _HtmlNode；属性按 key 排序以确保输出稳定。"""
    attrs_str = "".join(
        f' {key}="{node.attrs[key].translate(_ATTR_ESCAPES)}"'
        for key in sorted(node.attrs)
    )
    if node.tag in _VOID_TAGS:
        return f"<{node.tag}{attrs_str}/>"
    children_str = "".join(
        child if isinstance(child, str) else _serialize_node(child)
        for child in node.children
    )
    return f"<{node.tag}{attrs_str}>{children_str}</{node.tag}>"


def _serialize_activity_fragment(node: "_HtmlNode") -> bytes:
    """将 outer-cell 节点序列化为稳定 UTF-8 字节串（用作 RawEvidence payload）。"""
    return _serialize_node(node).encode("utf-8")


# ---------------------------------------------------------------------------
# source_id stable hash
# ---------------------------------------------------------------------------

def _compute_source_id(
    *,
    occurred_at: datetime,
    user_content: str,
    assistant_content: str | None,
    attachments: list[str],
    account_label: str | None,
) -> str:
    """§4.2 稳定 hash 策略：sha256(canonical)[:32]，可选 account_label 前缀。"""
    canonical = "\n".join([
        occurred_at.isoformat(),
        user_content,
        assistant_content or "",
        "\n".join(attachments),
    ])
    hash_32 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    if account_label is not None:
        return f"account:{account_label}:{hash_32}"
    return hash_32


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GeminiWebParseResult:
    """parse() 的返回类型；activities 对应输入文件的每条 Takeout activity。"""
    activities: list[ParsedActivity]
    source_filename: str
    export_cutoff: datetime | None   # 解析得到的导出日期；None = 无法确定
    cutoff_source: str               # 'cli_override' / 'filename' / 'manifest' / 'zip_mtime' / 'unknown'
    cutoff_meta: dict = field(default_factory=dict)  # 附加信息，如 cutoff_source_notes（冲突文件名列表）


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

class GeminiWebParser:
    def __init__(self, account_label: str | None = None) -> None:
        self.account_label = account_label

    def parse(self, path: Path, *, export_date_override: date | None = None) -> GeminiWebParseResult:
        """解析 Gemini Web Takeout 导出文件，返回 GeminiWebParseResult。

        仅支持 HTML 格式（Google Takeout 标准导出）。
        JSON 文件传入时立即抛 ParseError。
        """
        raw_payload, source_filename, source_format = self._load_export(path)
        if source_format != "html":
            raise ParseError(
                "gemini_web JSON export is not supported in v0.2; "
                "Google Takeout produces HTML only"
            )
        export_cutoff, cutoff_source, cutoff_meta = self._extract_export_cutoff(
            path, export_date_override
        )
        activities = self._parse_takeout_html(raw_payload)
        return GeminiWebParseResult(
            activities=activities,
            source_filename=source_filename,
            export_cutoff=export_cutoff,
            cutoff_source=cutoff_source,
            cutoff_meta=cutoff_meta,
        )

    # ------------------------------------------------------------------
    # File loading
    # ------------------------------------------------------------------

    def _load_export(self, path: Path) -> tuple[Any, str, str]:
        if not path.exists():
            raise ParseError(f"file not found: {path}")
        if path.is_dir():
            return self._load_export_from_directory(path)
        if path.suffix.lower() == ".zip":
            return self._load_export_from_zip(path)
        if path.suffix.lower() == ".html":
            return self._load_text_file(path), path.name, "html"
        # Any other extension (including .json) is unsupported in v0.2
        return None, path.name, "json"

    def _load_export_from_directory(self, path: Path) -> tuple[Any, str, str]:
        target = self._select_directory_export_file(path)
        if target.suffix.lower() == ".html":
            return self._load_text_file(target), str(target.relative_to(path)), "html"
        return None, str(target.relative_to(path)), "json"

    def _load_export_from_zip(self, path: Path) -> tuple[Any, str, str]:
        try:
            with zipfile.ZipFile(path) as archive:
                member_name = self._select_zip_member(archive.namelist())
                with archive.open(member_name) as file:
                    if member_name.lower().endswith(".html"):
                        return file.read().decode("utf-8"), member_name, "html"
                    return None, member_name, "json"
        except zipfile.BadZipFile as exc:
            raise ParseError(f"invalid ZIP file: {path}") from exc

    def _load_text_file(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")

    def _select_directory_export_file(self, path: Path) -> Path:
        files = [file for file in path.rglob("*") if file.is_file()]
        for preferred_member in _PREFERRED_HTML_MEMBERS:
            preferred_suffix = Path(preferred_member)
            for file in files:
                try:
                    relative = file.relative_to(path)
                except ValueError:
                    continue
                if relative.parts[-len(preferred_suffix.parts):] == preferred_suffix.parts:
                    return file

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
                f"expected one Gemini Apps HTML file in directory, "
                f"found {len(gemini_html_files)}"
            )

        html_files = [file for file in files if file.suffix.lower() == ".html"]
        if len(html_files) == 1:
            return html_files[0]
        raise ParseError(
            f"expected one HTML file in directory, found {len(html_files)}"
        )

    def _select_zip_member(self, names: list[str]) -> str:
        for preferred_member in _PREFERRED_HTML_MEMBERS:
            if preferred_member in names:
                return preferred_member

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
            raise ParseError(
                f"expected one Gemini Apps HTML file in ZIP, "
                f"found {len(gemini_html_files)}"
            )

        html_files = [name for name in names if name.lower().endswith(".html")]
        if len(html_files) == 1:
            return html_files[0]
        raise ParseError(
            f"no HTML file found in ZIP (JSON exports are not supported in v0.2)"
        )

    # ------------------------------------------------------------------
    # HTML parsing
    # ------------------------------------------------------------------

    def _parse_takeout_html(self, raw_html: str) -> list[ParsedActivity]:
        document = _TakeoutHtmlTreeParser().parse(raw_html)
        activity_nodes = [
            node
            for node in document.walk()
            if node.tag == "div" and "outer-cell" in node.class_names
        ]
        if not activity_nodes:
            raise ParseError(
                "expected at least one Google Takeout activity entry in HTML"
            )
        return [
            self._build_parsed_activity(node, index)
            for index, node in enumerate(activity_nodes)
        ]

    def _build_parsed_activity(self, node: "_HtmlNode", index: int) -> ParsedActivity:
        content_cells = [
            child
            for child in node.walk()
            if child.tag == "div" and "content-cell" in child.class_names
        ]
        text_cells = [
            cell
            for cell in content_cells
            if "mdl-typography--text-right" not in cell.class_names
        ]
        if not text_cells:
            raise ParseError(f"activity[{index}] does not contain a text content cell")

        activity_text = _normalize_text(text_cells[0].text_content())
        lines = [line.strip() for line in activity_text.splitlines() if line.strip()]
        timestamp_index, occurred_at = self._find_activity_timestamp(lines, index)
        user_content, user_metadata = self._parse_activity_user_content(
            lines[:timestamp_index]
        )
        assistant_raw = "\n".join(lines[timestamp_index + 1:]).strip()
        assistant_content: str | None = assistant_raw if assistant_raw else None
        attachments = self._activity_assets(node)

        source_id = _compute_source_id(
            occurred_at=occurred_at,
            user_content=user_content,
            assistant_content=assistant_content,
            attachments=attachments,
            account_label=self.account_label,
        )
        raw_html_fragment = _serialize_activity_fragment(node)

        metadata: dict[str, Any] = {"activity_index": index}
        if self.account_label is not None:
            metadata["account_label"] = self.account_label

        return ParsedActivity(
            source_id=source_id,
            occurred_at=occurred_at,
            user_content=user_content,
            assistant_content=assistant_content,
            raw_html_fragment=raw_html_fragment,
            attachments=attachments,
            generated_image_count=user_metadata["generated_image_count"],
            attached_file_count=user_metadata["attached_file_count"],
            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Timestamp parsing
    # ------------------------------------------------------------------

    def _find_activity_timestamp(
        self, lines: list[str], index: int
    ) -> tuple[int, datetime]:
        for line_index, line in enumerate(lines):
            timestamp = self._parse_activity_timestamp(line)
            if timestamp is not None:
                return line_index, timestamp
        raise ParseError(f"activity[{index}] does not contain a supported timestamp")

    def _parse_activity_timestamp(self, raw_timestamp: str) -> datetime | None:
        normalized_timestamp = raw_timestamp.replace(" ", " ")
        match = _TIMESTAMP_PATTERN.match(raw_timestamp)
        if match is not None:
            values = {
                key: int(value)
                for key, value in match.groupdict().items()
                if key not in {"offset_sign"}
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

    # ------------------------------------------------------------------
    # User content parsing
    # ------------------------------------------------------------------

    def _parse_activity_user_content(
        self, lines: list[str]
    ) -> tuple[str, dict[str, Any]]:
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

    # ------------------------------------------------------------------
    # Export cutoff extraction  (§4.4 five-level fallback)
    # ------------------------------------------------------------------

    def _extract_export_cutoff(
        self,
        path: Path,
        export_date_override: date | None,
    ) -> tuple[datetime | None, str, dict]:
        """§4.4 顺序返回 (cutoff_datetime | None, cutoff_source, extra_meta)。"""
        # 1. CLI override
        if export_date_override is not None:
            cutoff = datetime(
                export_date_override.year,
                export_date_override.month,
                export_date_override.day,
                tzinfo=UTC,
            )
            return cutoff, "cli_override", {}

        # Collect candidate zip files for filename matching
        if path.is_file() and path.suffix.lower() == ".zip":
            candidate_zips = [path]
        elif path.is_dir():
            candidate_zips = list(path.glob("**/*.zip"))
        else:
            candidate_zips = []

        # 2. Filename pattern
        filename_matches: list[tuple[str, datetime]] = []
        for zip_path in candidate_zips:
            m = _TAKEOUT_ZIP_PATTERN.match(zip_path.name)
            if m:
                date_str = m.group("date")
                time_str = m.group("time")
                try:
                    cutoff = datetime(
                        int(date_str[:4]),
                        int(date_str[4:6]),
                        int(date_str[6:8]),
                        tzinfo=UTC,
                    )
                    if time_str:
                        cutoff = cutoff.replace(
                            hour=int(time_str[:2]),
                            minute=int(time_str[2:4]),
                            second=int(time_str[4:6]),
                        )
                    filename_matches.append((zip_path.name, cutoff))
                except ValueError:
                    pass

        if len(filename_matches) == 1:
            return filename_matches[0][1], "filename", {}
        elif len(filename_matches) > 1:
            # Multiple conflicting names — record and fall through
            extra_meta = {"cutoff_source_notes": [n for n, _ in filename_matches]}
        else:
            extra_meta = {}

        # 3. Manifest (archive_browser.html)
        manifest_content = self._read_manifest(path)
        if manifest_content:
            mm = _MANIFEST_DATE_PATTERN.search(manifest_content)
            if mm:
                date_str = mm.group(1).replace("/", "-")
                try:
                    parts = [int(p) for p in date_str.split("-")]
                    cutoff = datetime(parts[0], parts[1], parts[2], tzinfo=UTC)
                    return cutoff, "manifest", extra_meta
                except (ValueError, IndexError):
                    pass

        # 4. Zip mtime
        if path.is_file() and path.suffix.lower() == ".zip":
            mtime = path.stat().st_mtime
            return datetime.fromtimestamp(mtime, tz=UTC), "zip_mtime", extra_meta

        # 5. Unknown
        return None, "unknown", extra_meta

    def _read_manifest(self, path: Path) -> str | None:
        """尝试读取 Takeout/archive_browser.html；返回内容或 None。"""
        if path.is_file() and path.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(path) as archive:
                    if "Takeout/archive_browser.html" in archive.namelist():
                        with archive.open("Takeout/archive_browser.html") as f:
                            return f.read().decode("utf-8", errors="ignore")
            except zipfile.BadZipFile:
                pass
        elif path.is_dir():
            manifest_path = path / "Takeout" / "archive_browser.html"
            if manifest_path.exists():
                return manifest_path.read_text(encoding="utf-8", errors="ignore")
        return None


# ---------------------------------------------------------------------------
# HTML tree parser
# ---------------------------------------------------------------------------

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
