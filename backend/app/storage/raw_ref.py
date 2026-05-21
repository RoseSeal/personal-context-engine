"""raw_ref — payload 写入与读回工具。

文本 payload（json/markdown/html/text）且 ≤ 64KB UTF-8 bytes 时内联存入 raw_body；
超过阈值或 binary_ref 格式时写磁盘，路径为：
    <root>/<source_system>/<checksum[:2]>/<checksum>.<ext>

存储根目录优先使用 Settings.raw_ref_root，未设置则默认仓库根的 data/raw_ref/。
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path


TEXT_FORMATS: frozenset[str] = frozenset({"json", "markdown", "html", "text"})
TEXT_THRESHOLD_BYTES: int = 64 * 1024


class InvalidRawTextError(ValueError):
    """payload 被标记为文本格式但无法解码为 UTF-8。"""


@dataclass(frozen=True)
class RawBlob:
    raw_body: str | None
    raw_ref: str | None
    is_reference_only: bool
    size_bytes: int
    checksum: str
    raw_format: str


def _default_root() -> Path:
    from app.core.config import settings  # 延迟导入，避免模块顶层循环依赖
    if settings.raw_ref_root is not None:
        return settings.raw_ref_root
    return Path(__file__).resolve().parents[3] / "data" / "raw_ref"


def resolve_ref_path(source_system: str, checksum: str, extension: str) -> Path:
    """返回相对于 root 的 Path（不含 root 前缀）。"""
    prefix = checksum[:2]
    filename = f"{checksum}.{extension}"
    return Path(source_system) / prefix / filename


def write_raw(
    *,
    source_system: str,
    payload: bytes,
    raw_format: str,
    extension: str | None = None,
    root: Path | None = None,
) -> RawBlob:
    checksum = hashlib.sha256(payload).hexdigest()
    size_bytes = len(payload)
    ext = extension or raw_format

    if raw_format in TEXT_FORMATS and size_bytes <= TEXT_THRESHOLD_BYTES:
        try:
            raw_body = payload.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise InvalidRawTextError(
                f"payload is not valid UTF-8 but raw_format={raw_format!r}"
            ) from exc
        return RawBlob(
            raw_body=raw_body,
            raw_ref=None,
            is_reference_only=False,
            size_bytes=size_bytes,
            checksum=checksum,
            raw_format=raw_format,
        )

    if raw_format in TEXT_FORMATS:
        try:
            payload.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise InvalidRawTextError(
                f"payload is not valid UTF-8 but raw_format={raw_format!r}"
            ) from exc

    effective_root = root if root is not None else _default_root()
    rel_path = resolve_ref_path(source_system, checksum, ext)
    abs_path = effective_root / rel_path

    if not abs_path.exists():
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(payload)

    return RawBlob(
        raw_body=None,
        raw_ref=str(rel_path),
        is_reference_only=True,
        size_bytes=size_bytes,
        checksum=checksum,
        raw_format=raw_format,
    )


def read_raw(blob: RawBlob, *, root: Path | None = None) -> bytes:
    if blob.raw_body is not None:
        return blob.raw_body.encode("utf-8")
    effective_root = root if root is not None else _default_root()
    return (effective_root / blob.raw_ref).read_bytes()
