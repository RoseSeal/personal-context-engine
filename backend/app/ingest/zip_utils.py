"""zip_utils — 导出压缩包成员读取工具（step-3 §4.7）。

三个解析器共享的 zip 入口：gemini_web 传 Takeout HTML 候选成员名，
chatgpt / claude 传 ("conversations.json",)。
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from app.ingest.base import ParseError


def open_export_member(zip_path: Path, candidates: tuple[str, ...]) -> tuple[bytes, str]:
    """打开 zip 中首个命中的成员，返回 (raw bytes, member_name)。

    匹配顺序：候选名精确匹配 → 以 "/<候选名>" 结尾的唯一成员
    （兼容平台导出把内容包一层目录的形态）。无命中抛 ParseError。
    """
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = archive.namelist()
            for candidate in candidates:
                if candidate in names:
                    with archive.open(candidate) as file:
                        return file.read(), candidate
            for candidate in candidates:
                suffix_matches = [
                    name for name in names if name.endswith(f"/{candidate}")
                ]
                if len(suffix_matches) == 1:
                    with archive.open(suffix_matches[0]) as file:
                        return file.read(), suffix_matches[0]
                if len(suffix_matches) > 1:
                    raise ParseError(
                        f"multiple members match {candidate!r} in ZIP: {suffix_matches}"
                    )
    except zipfile.BadZipFile as exc:
        raise ParseError(f"invalid ZIP file: {zip_path}") from exc
    raise ParseError(
        f"no member matching {candidates} found in ZIP: {zip_path}"
    )


def list_export_members(zip_path: Path, suffix: str) -> list[str]:
    """列出 zip 中以 suffix 结尾的成员名（大小写不敏感）；suffix="" 返回全部。"""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            return [
                name
                for name in archive.namelist()
                if name.lower().endswith(suffix.lower())
            ]
    except zipfile.BadZipFile as exc:
        raise ParseError(f"invalid ZIP file: {zip_path}") from exc
