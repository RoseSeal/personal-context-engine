"""§6 Gemini Web v0.2 解析器测试（纯单元，不连接 DB）。"""
from __future__ import annotations

import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.ingest.base import ParseError
from app.ingest.gemini_web import (
    GeminiWebParser,
    GeminiWebParseResult,
    _compute_source_id,
    _serialize_activity_fragment,
    _TakeoutHtmlTreeParser,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "takeout"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _activity_html(
    prompt: str,
    timestamp: str,
    response: str | None = None,
    prefix: str = "Prompted ",
) -> str:
    resp_part = f"\n        <p>{response}</p>" if response else ""
    return (
        '<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">'
        '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">'
        f"\n        {prefix}{prompt}<br>\n"
        f"        {timestamp}<br>"
        f"{resp_part}"
        "</div></div>"
    )


def _parse_single(html_fragment: str) -> "ParsedActivity":
    from app.ingest.base import ParsedActivity
    parser = GeminiWebParser()
    doc = _TakeoutHtmlTreeParser().parse(html_fragment)
    outer_cells = [
        n for n in doc.walk()
        if n.tag == "div" and "outer-cell" in n.class_names
    ]
    assert len(outer_cells) == 1
    return parser._build_parsed_activity(outer_cells[0], 0)


# ---------------------------------------------------------------------------
# TestParserHtml — §6.1
# ---------------------------------------------------------------------------

class TestParserHtml:
    def test_single_activity_fields(self):
        a = _parse_single(_activity_html(
            "Hello world", "2026年5月15日 12:00:00 GMT+08:00", "Hi there"
        ))
        assert a.occurred_at == datetime(2026, 5, 15, 4, 0, 0, tzinfo=UTC)
        assert a.user_content == "Hello world"
        assert a.assistant_content == "Hi there"
        assert isinstance(a.raw_html_fragment, bytes)
        assert len(a.raw_html_fragment) > 0

    def test_source_id_stable_across_parses(self):
        html = _activity_html("Test", "2026年5月15日 12:00:00 GMT+08:00", "Reply")
        a1 = _parse_single(html)
        a2 = _parse_single(html)
        assert a1.source_id == a2.source_id

    def test_source_id_length_32_no_account(self):
        a = _parse_single(_activity_html("X", "2026年5月15日 12:00:00 GMT+08:00"))
        assert len(a.source_id) == 32

    def test_source_id_with_account_label(self):
        html = _activity_html("X", "2026年5月15日 12:00:00 GMT+08:00", "Y")
        parser = GeminiWebParser(account_label="work")
        doc = _TakeoutHtmlTreeParser().parse(html)
        node = [n for n in doc.walk() if n.tag == "div" and "outer-cell" in n.class_names][0]
        a = parser._build_parsed_activity(node, 0)
        assert a.source_id.startswith("account:work:")
        assert a.metadata.get("account_label") == "work"

    def test_attached_file_count_stripped_from_user_content(self):
        html = _activity_html(
            "Attached 2 files.\nPrompt text",
            "2026年5月15日 12:00:00 GMT+08:00",
        )
        a = _parse_single(html)
        # "Attached 2 files." line should not appear in user_content
        assert "Attached" not in a.user_content
        assert a.attached_file_count == 2

    def test_generated_image_count(self):
        html = _activity_html(
            "2 generated images.\nGenerate something",
            "2026年5月15日 12:00:00 GMT+08:00",
        )
        a = _parse_single(html)
        assert a.generated_image_count == 2

    def test_no_assistant_content_is_none(self):
        a = _parse_single(_activity_html("Question", "2026年5月15日 12:00:00 GMT+08:00"))
        assert a.assistant_content is None

    def test_english_timestamp_parsed(self):
        a = _parse_single(_activity_html(
            "Hello", "Apr 5, 2026, 11:57:47 AM GMT+08:00", "World"
        ))
        assert a.occurred_at == datetime(2026, 4, 5, 3, 57, 47, tzinfo=UTC)

    def test_json_input_raises_parse_error(self, tmp_path):
        (tmp_path / "data.json").write_text('{"foo": 1}', encoding="utf-8")
        with pytest.raises(ParseError, match="v0.2"):
            GeminiWebParser().parse(tmp_path / "data.json")

    def test_multiple_activities_returned(self):
        two_activities = (
            _activity_html("First", "2026年5月15日 12:00:00 GMT+08:00", "Reply1")
            + _activity_html("Second", "2026年5月16日 12:00:00 GMT+08:00", "Reply2")
        )
        parser = GeminiWebParser()
        doc = _TakeoutHtmlTreeParser().parse(two_activities)
        nodes = [n for n in doc.walk() if n.tag == "div" and "outer-cell" in n.class_names]
        activities = [parser._build_parsed_activity(n, i) for i, n in enumerate(nodes)]
        assert len(activities) == 2
        assert activities[0].source_id != activities[1].source_id

    def test_parse_minimal_html_file(self, tmp_path):
        src = tmp_path / "My Activity.html"
        src.write_text(
            _activity_html("Hello", "2026年5月15日 12:00:00 GMT+08:00", "Hi"),
            encoding="utf-8",
        )
        result = GeminiWebParser().parse(src)
        assert isinstance(result, GeminiWebParseResult)
        assert len(result.activities) == 1
        assert result.source_filename == "My Activity.html"


# ---------------------------------------------------------------------------
# TestSerializer — §6.2
# ---------------------------------------------------------------------------

class TestSerializer:
    def test_same_node_serialized_twice_is_identical(self):
        html = _activity_html("Stable", "2026年5月15日 12:00:00 GMT+08:00", "Yes")
        doc = _TakeoutHtmlTreeParser().parse(html)
        node = [n for n in doc.walk() if n.tag == "div" and "outer-cell" in n.class_names][0]
        assert _serialize_activity_fragment(node) == _serialize_activity_fragment(node)

    def test_attribute_order_does_not_affect_output(self):
        """两个属性顺序不同的等价节点序列化后应一致（属性按 key 排序）。"""
        from app.ingest.gemini_web import _HtmlNode, _serialize_activity_fragment
        node_a = _HtmlNode("div", {"class": "outer-cell", "id": "x"})
        node_b = _HtmlNode("div", {"id": "x", "class": "outer-cell"})
        assert _serialize_activity_fragment(node_a) == _serialize_activity_fragment(node_b)

    def test_checksum_stable(self):
        from app.storage.raw_ref import write_raw
        html = _activity_html("Payload", "2026年5月15日 12:00:00 GMT+08:00")
        doc = _TakeoutHtmlTreeParser().parse(html)
        node = [n for n in doc.walk() if n.tag == "div" and "outer-cell" in n.class_names][0]
        frag = _serialize_activity_fragment(node)
        b1 = write_raw(source_system="gemini_web", payload=frag, raw_format="html", extension="html")
        b2 = write_raw(source_system="gemini_web", payload=frag, raw_format="html", extension="html")
        assert b1.checksum == b2.checksum


# ---------------------------------------------------------------------------
# TestCutoff — §6.3
# ---------------------------------------------------------------------------

class TestCutoff:
    def test_filename_with_time(self):
        p = FIXTURES / "takeout-20260515T120000Z-001.zip"
        result = GeminiWebParser().parse(p)
        assert result.cutoff_source == "filename"
        assert result.export_cutoff == datetime(2026, 5, 15, 12, 0, 0, tzinfo=UTC)

    def test_filename_date_only(self, tmp_path):
        """takeout-YYYYMMDD-NNN.zip → cutoff 00:00:00 UTC"""
        import shutil
        src = FIXTURES / "takeout-20260515T120000Z-001.zip"
        dest = tmp_path / "takeout-20260515-001.zip"
        shutil.copy(src, dest)
        result = GeminiWebParser().parse(dest)
        assert result.cutoff_source == "filename"
        assert result.export_cutoff == datetime(2026, 5, 15, 0, 0, 0, tzinfo=UTC)

    def test_manifest_used_when_filename_does_not_match(self):
        p = FIXTURES / "manifest_only_takeout.zip"
        result = GeminiWebParser().parse(p)
        assert result.cutoff_source == "manifest"
        assert result.export_cutoff == datetime(2026, 5, 15, tzinfo=UTC)

    def test_zip_mtime_fallback(self, tmp_path):
        import shutil, os, time
        dest = tmp_path / "no_manifest_takeout.zip"
        shutil.copy(FIXTURES / "no_manifest_takeout.zip", dest)
        expected_mtime = 1748000000.0
        os.utime(dest, (expected_mtime, expected_mtime))
        result = GeminiWebParser().parse(dest)
        assert result.cutoff_source == "zip_mtime"
        assert abs(result.export_cutoff.timestamp() - expected_mtime) < 2

    def test_directory_with_single_matching_zip(self, tmp_path):
        import shutil
        (tmp_path / "takeout-20260515T120000Z-001.zip").write_bytes(
            (FIXTURES / "takeout-20260515T120000Z-001.zip").read_bytes()
        )
        # also put the extracted HTML so parse() can find it
        gemini_dir = tmp_path / "Takeout" / "My Activity" / "Gemini Apps"
        gemini_dir.mkdir(parents=True)
        (gemini_dir / "My Activity.html").write_text(
            _activity_html("Hi", "2026年5月15日 12:00:00 GMT+08:00"),
            encoding="utf-8",
        )
        result = GeminiWebParser().parse(tmp_path)
        assert result.cutoff_source == "filename"

    def test_directory_conflicting_zips_records_notes(self, tmp_path):
        import shutil
        src = FIXTURES / "takeout-20260515T120000Z-001.zip"
        for i in range(2):
            dest = tmp_path / f"takeout-2026051{i}T120000Z-001.zip"
            shutil.copy(src, dest)
        gemini_dir = tmp_path / "Takeout" / "My Activity" / "Gemini Apps"
        gemini_dir.mkdir(parents=True)
        (gemini_dir / "My Activity.html").write_text(
            _activity_html("Hi", "2026年5月15日 12:00:00 GMT+08:00"),
            encoding="utf-8",
        )
        result = GeminiWebParser().parse(tmp_path)
        assert result.cutoff_source != "filename"
        assert "cutoff_source_notes" in result.cutoff_meta

    def test_directory_no_manifest_no_zip_returns_unknown(self, tmp_path):
        gemini_dir = tmp_path / "Takeout" / "My Activity" / "Gemini Apps"
        gemini_dir.mkdir(parents=True)
        (gemini_dir / "My Activity.html").write_text(
            _activity_html("X", "2026年5月15日 12:00:00 GMT+08:00"),
            encoding="utf-8",
        )
        result = GeminiWebParser().parse(tmp_path)
        assert result.cutoff_source == "unknown"
        assert result.export_cutoff is None

    def test_cli_override_wins(self, tmp_path):
        src = FIXTURES / "takeout-20260515T120000Z-001.zip"
        import shutil
        dest = tmp_path / "takeout-20260515T120000Z-001.zip"
        shutil.copy(src, dest)
        override = __import__("datetime").date(2026, 1, 1)
        result = GeminiWebParser().parse(dest, export_date_override=override)
        assert result.cutoff_source == "cli_override"
        assert result.export_cutoff == datetime(2026, 1, 1, tzinfo=UTC)
