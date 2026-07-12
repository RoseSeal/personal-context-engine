"""§7.1 / §7.2 v0.2 schema 迁移 smoke 与约束行为测试。"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models.memory_item import MemoryItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent


pytestmark = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _alembic(args: list[str]) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": os.environ["PCE_TEST_DATABASE_URL"]},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"alembic {' '.join(args)} failed:\n{result.stderr}")


@pytest.fixture(scope="module")
def migrated_engine(legacy_guard_disabled):
    engine = create_engine(os.environ["PCE_TEST_DATABASE_URL"])
    with engine.connect() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        conn.commit()
    _alembic(["upgrade", "head"])
    yield engine
    with engine.connect() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        conn.commit()


@pytest.fixture()
def db_session(migrated_engine):
    factory = sessionmaker(autocommit=False, autoflush=False, bind=migrated_engine)
    with factory() as session:
        yield session
        session.rollback()


# ── §7.1 Migration smoke ─────────────────────────────────────────────────────

def test_new_tables_exist(migrated_engine):
    inspector = inspect(migrated_engine)
    tables = inspector.get_table_names()
    for name in ("raw_evidence", "source_event", "memory_item"):
        assert name in tables, f"table {name!r} not found after upgrade head"


def test_v01_tables_still_exist(migrated_engine):
    inspector = inspect(migrated_engine)
    tables = inspector.get_table_names()
    for name in ("raw_archive_items", "conversations", "message_records", "topics"):
        assert name in tables, f"v0.1 table {name!r} was dropped"


def test_raw_evidence_columns_exist(migrated_engine):
    inspector = inspect(migrated_engine)
    cols = {c["name"] for c in inspector.get_columns("raw_evidence")}
    required = {
        "id", "source_type", "source_system", "source_id", "conversation_kind",
        "captured_at", "occurred_at", "evidence_cutoff_date",
        "raw_format", "is_reference_only", "raw_body", "raw_ref",
        "size_bytes", "checksum", "schema_version", "privacy_class",
        "consent_scope", "metadata",
    }
    assert required <= cols


def test_source_event_columns_exist(migrated_engine):
    inspector = inspect(migrated_engine)
    cols = {c["name"] for c in inspector.get_columns("source_event")}
    required = {
        "id", "raw_evidence_ids", "kind", "source_system", "source_id",
        "actor", "project", "topic_ids", "occurred_at", "captured_at",
        "summary", "entities", "refs", "metadata",
    }
    assert required <= cols


def test_memory_item_columns_exist(migrated_engine):
    inspector = inspect(migrated_engine)
    cols = {c["name"] for c in inspector.get_columns("memory_item")}
    required = {
        "id", "raw_evidence_ids", "source_event_ids", "memory_type",
        "source_system", "source_id", "title", "content", "summary",
        "topic_ids", "project_ids", "importance", "privacy_class",
        "evidence_cutoff_date", "occurred_at", "created_at", "updated_at",
        "metadata",
    }
    assert required <= cols


def test_downgrade_and_upgrade_are_idempotent():
    # 回退到 0002（v0.2 三表引入前）；migration 0004 之后 "-1" 只回退 checksum 索引
    _alembic(["downgrade", "0002"])
    inspector = inspect(create_engine(os.environ["PCE_TEST_DATABASE_URL"]))
    tables = inspector.get_table_names()
    for name in ("raw_evidence", "source_event", "memory_item"):
        assert name not in tables

    _alembic(["upgrade", "head"])
    inspector = inspect(create_engine(os.environ["PCE_TEST_DATABASE_URL"]))
    tables = inspector.get_table_names()
    for name in ("raw_evidence", "source_event", "memory_item"):
        assert name in tables


# ── §7.2 RawEvidence 约束 ────────────────────────────────────────────────────

def _re(suffix="a", cutoff=None, **kwargs):
    defaults = dict(
        id=f"re-{suffix}",
        source_type="ai_conversation",
        source_system="pce",
        source_id=f"sid-{suffix}",
        raw_format="json",
        is_reference_only=False,
        raw_body="{}",
        size_bytes=2,
        checksum=("a" * 63 + suffix[:1]),
        schema_version="v0.2",
        privacy_class="personal",
        evidence_cutoff_date=cutoff,
        metadata_={},
    )
    defaults.update(kwargs)
    return RawEvidence(**defaults)


def test_raw_evidence_duplicate_system_id_cutoff_raises(db_session):
    db_session.add(_re("dup1", cutoff=None))
    db_session.commit()
    db_session.add(_re("dup2", cutoff=None, source_id="sid-dup1"))
    # NULL cutoff 由 partial index uq_raw_evidence_system_id_null_cutoff 保证唯一性
    with pytest.raises(IntegrityError, match="uq_raw_evidence_system_id_null_cutoff"):
        db_session.commit()


def test_raw_evidence_different_cutoff_coexists(db_session):
    from datetime import datetime, timezone
    c1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    c2 = datetime(2026, 2, 1, tzinfo=timezone.utc)
    db_session.add(_re("co1", cutoff=c1, source_id="shared-sid", checksum="b" * 64))
    db_session.add(_re("co2", cutoff=c2, source_id="shared-sid", checksum="c" * 64))
    db_session.commit()


@pytest.mark.skip(
    reason="migration 0004 (step-2) relaxes checksum to non-unique index; "
    "same checksum is now allowed for different (source_system, source_id) pairs"
)
def test_raw_evidence_duplicate_checksum_raises(db_session):
    db_session.add(_re("cks1", checksum="d" * 64, source_id="cks1"))
    db_session.commit()
    db_session.add(_re("cks2", checksum="d" * 64, source_id="cks2"))
    with pytest.raises(IntegrityError, match="uq_raw_evidence_checksum"):
        db_session.commit()


def test_raw_evidence_duplicate_checksum_allowed_after_0004(db_session):
    """migration 0004 放宽唯一约束后，同 checksum 不同 source_id 的两行可共存。"""
    db_session.add(_re("cks-a", checksum="d" * 64, source_id="cks-a"))
    db_session.commit()
    db_session.add(_re("cks-b", checksum="d" * 64, source_id="cks-b"))
    db_session.commit()  # should NOT raise


def test_raw_evidence_both_body_and_ref_raises(db_session, migrated_engine):
    with migrated_engine.connect() as conn:
        with pytest.raises(Exception):
            conn.execute(text(
                "INSERT INTO raw_evidence (id, source_type, source_system, source_id, "
                "raw_format, is_reference_only, raw_body, raw_ref, size_bytes, checksum, "
                "schema_version, privacy_class) VALUES "
                "('re-xor', 'ai_conversation', 'pce', 's-xor', 'json', false, "
                "'{}', 'some/ref', 2, '" + "e" * 64 + "', 'v0.2', 'personal')"
            ))
            conn.commit()


def test_raw_evidence_both_body_and_ref_null_raises(db_session, migrated_engine):
    with migrated_engine.connect() as conn:
        with pytest.raises(Exception):
            conn.execute(text(
                "INSERT INTO raw_evidence (id, source_type, source_system, source_id, "
                "raw_format, is_reference_only, raw_body, raw_ref, size_bytes, checksum, "
                "schema_version, privacy_class) VALUES "
                "('re-null-both', 'ai_conversation', 'pce', 's-null', 'json', false, "
                "NULL, NULL, 2, '" + "f" * 64 + "', 'v0.2', 'personal')"
            ))
            conn.commit()


def test_raw_evidence_invalid_raw_format_raises(db_session, migrated_engine):
    with migrated_engine.connect() as conn:
        with pytest.raises(Exception):
            conn.execute(text(
                "INSERT INTO raw_evidence (id, source_type, source_system, source_id, "
                "raw_format, is_reference_only, raw_body, size_bytes, checksum, "
                "schema_version, privacy_class) VALUES "
                "('re-fmt', 'ai_conversation', 'pce', 's-fmt', 'invalid_fmt', false, "
                "'{}', 2, '" + "g" * 64 + "', 'v0.2', 'personal')"
            ))
            conn.commit()


def test_raw_evidence_invalid_privacy_class_raises(db_session, migrated_engine):
    with migrated_engine.connect() as conn:
        with pytest.raises(Exception):
            conn.execute(text(
                "INSERT INTO raw_evidence (id, source_type, source_system, source_id, "
                "raw_format, is_reference_only, raw_body, size_bytes, checksum, "
                "schema_version, privacy_class) VALUES "
                "('re-priv', 'ai_conversation', 'pce', 's-priv', 'json', false, "
                "'{}', 2, '" + "h" * 64 + "', 'v0.2', 'restricted')"
            ))
            conn.commit()


# ── §7.2 SourceEvent 约束 ────────────────────────────────────────────────────

def _se(suffix="a", **kwargs):
    defaults = dict(
        id=f"se-{suffix}",
        kind="conversation_turn",
        source_system="pce",
        source_id=f"se-sid-{suffix}",
        metadata_={},
    )
    defaults.update(kwargs)
    return SourceEvent(**defaults)


def test_source_event_duplicate_system_id_raises(db_session):
    db_session.add(_se("d1"))
    db_session.commit()
    db_session.add(_se("d2", source_id="se-sid-d1"))
    with pytest.raises(IntegrityError, match="uq_source_event_system_id"):
        db_session.commit()


# ── §7.2 MemoryItem 约束 ─────────────────────────────────────────────────────

def _mi(suffix="a", **kwargs):
    defaults = dict(
        id=f"mi-{suffix}",
        memory_type="conversation",
        source_system="pce",
        source_id=f"mi-sid-{suffix}",
        privacy_class="personal",
        metadata_={},
    )
    defaults.update(kwargs)
    return MemoryItem(**defaults)


def test_memory_item_duplicate_system_id_raises(db_session):
    db_session.add(_mi("d1"))
    db_session.commit()
    db_session.add(_mi("d2", source_id="mi-sid-d1"))
    with pytest.raises(IntegrityError, match="uq_memory_item_system_id"):
        db_session.commit()


def test_memory_item_importance_negative_raises(db_session, migrated_engine):
    with migrated_engine.connect() as conn:
        with pytest.raises(Exception):
            conn.execute(text(
                "INSERT INTO memory_item (id, memory_type, source_system, source_id, "
                "privacy_class, importance) VALUES "
                "('mi-imp-neg', 'conversation', 'pce', 's-imp-neg', 'personal', -0.1)"
            ))
            conn.commit()


def test_memory_item_importance_over_one_raises(db_session, migrated_engine):
    with migrated_engine.connect() as conn:
        with pytest.raises(Exception):
            conn.execute(text(
                "INSERT INTO memory_item (id, memory_type, source_system, source_id, "
                "privacy_class, importance) VALUES "
                "('mi-imp-hi', 'conversation', 'pce', 's-imp-hi', 'personal', 1.1)"
            ))
            conn.commit()


def test_memory_item_invalid_privacy_class_raises(db_session, migrated_engine):
    with migrated_engine.connect() as conn:
        with pytest.raises(Exception):
            conn.execute(text(
                "INSERT INTO memory_item (id, memory_type, source_system, source_id, "
                "privacy_class) VALUES "
                "('mi-priv', 'conversation', 'pce', 's-priv', 'confidential')"
            ))
            conn.commit()
