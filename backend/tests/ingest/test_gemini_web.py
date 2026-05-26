"""Gemini Web 解析器层保留测试（目录 / zip 文件选择，不涉及 DB）。

v0.1 JSON 解析测试、v0.1 conversation 映射测试已移除（JSON export 在 v0.2 不支持）。
v0.2 HTML 解析细节测试在 test_gemini_web_v02.py。
"""
import zipfile

import pytest

from app.ingest.base import ParseError
from app.ingest.gemini_web import GeminiWebParser


_MINIMAL_ACTIVITY_HTML = (
    '<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp">'
    '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">'
    "Prompted directory input<br>"
    "2026年1月25日 18:29:54 GMT+08:00<br>"
    "<p>directory reply</p>"
    "</div></div>"
)


def test_parse_directory_selects_gemini_apps_html(tmp_path):
    source_dir = tmp_path / "Takeout"
    gemini_dir = source_dir / "我的活动" / "Gemini Apps"
    gemini_dir.mkdir(parents=True)
    (gemini_dir / "我的活动记录.html").write_text(
        _MINIMAL_ACTIVITY_HTML, encoding="utf-8"
    )

    result = GeminiWebParser().parse(source_dir)

    assert len(result.activities) == 1
    assert result.activities[0].user_content == "directory input"


def test_parse_directory_ignores_takeout_report_html(tmp_path):
    source_dir = tmp_path / "Takeout"
    gemini_dir = source_dir / "My Activity" / "Gemini Apps"
    gemini_dir.mkdir(parents=True)
    (gemini_dir / "My Activity.html").write_text(
        _MINIMAL_ACTIVITY_HTML, encoding="utf-8"
    )
    (gemini_dir / "report-summary.html").write_text(
        "<html><body>report</body></html>", encoding="utf-8"
    )

    result = GeminiWebParser().parse(source_dir)

    assert len(result.activities) == 1


def test_parse_zip_selects_gemini_apps_html(tmp_path):
    zip_path = tmp_path / "takeout.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(
            "Takeout/My Activity/Gemini Apps/My Activity.html",
            _MINIMAL_ACTIVITY_HTML,
        )

    result = GeminiWebParser().parse(zip_path)

    assert len(result.activities) == 1


def test_parse_invalid_root_raises_parse_error(tmp_path):
    with pytest.raises(ParseError, match="file not found"):
        GeminiWebParser().parse(tmp_path / "nonexistent.html")


def test_json_zip_member_raises_parse_error(tmp_path):
    """ZIP 内含 JSON 成员（无 HTML）→ ParseError（v0.2 不支持 JSON）。"""
    zip_path = tmp_path / "json_takeout.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("Takeout/Gemini Apps/data.json", '{"conversations":[]}')

    with pytest.raises(ParseError, match="v0.2"):
        GeminiWebParser().parse(zip_path)
