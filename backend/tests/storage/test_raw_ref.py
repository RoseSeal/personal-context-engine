"""§7.3 raw_ref 工具测试。"""

import pytest

from app.storage.raw_ref import (
    TEXT_THRESHOLD_BYTES,
    InvalidRawTextError,
    RawBlob,
    read_raw,
    resolve_ref_path,
    write_raw,
)


def test_text_under_threshold_inlines(tmp_path):
    payload = b'{"key": "value"}'
    blob = write_raw(source_system="pce", payload=payload, raw_format="json", root=tmp_path)

    assert blob.raw_body == '{"key": "value"}'
    assert blob.raw_ref is None
    assert blob.is_reference_only is False
    assert blob.size_bytes == len(payload)
    assert len(blob.checksum) == 64
    assert blob.raw_format == "json"
    assert not any(tmp_path.iterdir())


def test_text_exactly_at_threshold_inlines(tmp_path):
    payload = b"a" * TEXT_THRESHOLD_BYTES
    blob = write_raw(source_system="pce", payload=payload, raw_format="text", root=tmp_path)

    assert blob.raw_body is not None
    assert blob.raw_ref is None
    assert blob.is_reference_only is False


def test_text_over_threshold_writes_to_disk(tmp_path):
    payload = b"a" * (TEXT_THRESHOLD_BYTES + 1)
    blob = write_raw(source_system="pce", payload=payload, raw_format="text", root=tmp_path)

    assert blob.raw_body is None
    assert blob.raw_ref is not None
    assert blob.is_reference_only is True
    expected_path = tmp_path / blob.raw_ref
    assert expected_path.exists()
    assert expected_path.read_bytes() == payload


def test_binary_format_always_writes_to_disk(tmp_path):
    payload = b"\x00\x01\x02\x03"
    blob = write_raw(source_system="pce", payload=payload, raw_format="binary_ref", root=tmp_path)

    assert blob.raw_body is None
    assert blob.raw_ref is not None
    assert blob.is_reference_only is True
    assert (tmp_path / blob.raw_ref).exists()


def test_disk_path_structure(tmp_path):
    payload = b"hello markdown"
    blob = write_raw(source_system="gemini_web", payload=payload, raw_format="binary_ref", root=tmp_path)

    parts = blob.raw_ref.split("/")
    assert parts[0] == "gemini_web"
    assert parts[1] == blob.checksum[:2]
    assert parts[2].startswith(blob.checksum)


def test_same_payload_second_write_skips_disk(tmp_path):
    payload = b"duplicate payload content that is large enough " * 2000
    blob1 = write_raw(source_system="pce", payload=payload, raw_format="text", root=tmp_path)
    mtime_before = (tmp_path / blob1.raw_ref).stat().st_mtime

    blob2 = write_raw(source_system="pce", payload=payload, raw_format="text", root=tmp_path)
    mtime_after = (tmp_path / blob2.raw_ref).stat().st_mtime

    assert blob1.raw_ref == blob2.raw_ref
    assert blob1.checksum == blob2.checksum
    assert mtime_before == mtime_after


def test_read_raw_inline(tmp_path):
    payload = b'{"hello": "world"}'
    blob = write_raw(source_system="pce", payload=payload, raw_format="json", root=tmp_path)

    assert read_raw(blob, root=tmp_path) == payload


def test_read_raw_ref(tmp_path):
    payload = b"large content " * 5000
    blob = write_raw(source_system="pce", payload=payload, raw_format="text", root=tmp_path)

    assert read_raw(blob, root=tmp_path) == payload


def test_non_utf8_text_format_raises(tmp_path):
    payload = b"\xff\xfe invalid utf-8"
    with pytest.raises(InvalidRawTextError):
        write_raw(source_system="pce", payload=payload, raw_format="text", root=tmp_path)


def test_non_utf8_json_format_raises(tmp_path):
    payload = b"\xff\xfe" * (TEXT_THRESHOLD_BYTES + 1)
    with pytest.raises(InvalidRawTextError):
        write_raw(source_system="pce", payload=payload, raw_format="json", root=tmp_path)


def test_resolve_ref_path():
    path = resolve_ref_path("gemini_web", "abcdef1234", "json")
    assert str(path) == "gemini_web/ab/abcdef1234.json"


def test_custom_extension(tmp_path):
    payload = b"data " * 20000
    blob = write_raw(source_system="pce", payload=payload, raw_format="binary_ref", extension="bin", root=tmp_path)

    assert blob.raw_ref.endswith(".bin")


def test_settings_raw_ref_root_used_when_no_explicit_root(tmp_path, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "raw_ref_root", tmp_path)

    payload = b"data " * 20000
    blob = write_raw(source_system="pce", payload=payload, raw_format="text")

    assert (tmp_path / blob.raw_ref).exists()
    monkeypatch.setattr(settings, "raw_ref_root", None)
