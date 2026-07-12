"""§7.4 Legacy guard 测试。"""

import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db.legacy_guard import LegacyTableWriteError, install_legacy_guard, remove_legacy_guard
from app.models.conversation import Conversation
from app.models.memory_item import MemoryItem
from app.models.message_record import MessageRecord
from app.models.raw_archive_item import RawArchiveItem
from app.models.raw_evidence import RawEvidence
from app.models.source_event import SourceEvent
from app.models.topic import Topic


pytestmark = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)


@pytest.fixture()
def _schema():
    """schema 生命周期独占一个无 guard 的 engine。

    drop_all 必须等两个 session fixture 都关闭后才执行（fixture 依赖序保证）：
    guarded_session 在 guard 拦截 commit 后事务未回滚仍持锁，若 session 未关闭
    就 drop_all，DROP TABLE 会因 FK 连带锁被该事务永久阻塞。
    """
    engine = create_engine(os.environ["PCE_TEST_DATABASE_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def guarded_session(_schema):
    engine = create_engine(os.environ["PCE_TEST_DATABASE_URL"])
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    install_legacy_guard(factory)
    with factory() as session:
        yield session
    engine.dispose()


@pytest.fixture()
def unguarded_session(_schema):
    engine = create_engine(os.environ["PCE_TEST_DATABASE_URL"])
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with factory() as session:
        yield session
    engine.dispose()


def test_add_raw_archive_item_raises(guarded_session):
    guarded_session.add(RawArchiveItem(
        id="raw-1", platform="gemini_web", source_type="test",
        imported_at="2026-01-01T00:00:00Z", checksum="ck1",
        payload={}, metadata_={},
    ))
    with pytest.raises(LegacyTableWriteError, match="raw_archive_items"):
        guarded_session.commit()


def test_add_conversation_raises(guarded_session, unguarded_session):
    unguarded_session.add(RawArchiveItem(
        id="raw-2", platform="gemini_web", source_type="test",
        imported_at="2026-01-01T00:00:00Z", checksum="ck2",
        payload={}, metadata_={},
    ))
    unguarded_session.commit()

    guarded_session.add(Conversation(
        id="conv-1", platform="gemini_web",
        source_conversation_id="src-1", raw_archive_id="raw-2",
        metadata_={},
    ))
    with pytest.raises(LegacyTableWriteError, match="conversations"):
        guarded_session.commit()


def test_add_message_record_raises(guarded_session, unguarded_session):
    # 分两次 commit：v0.1 模型无 relationship()，UOW 不保证按表级 FK 排序同批 INSERT
    unguarded_session.add(RawArchiveItem(
        id="raw-3", platform="gemini_web", source_type="test",
        imported_at="2026-01-01T00:00:00Z", checksum="ck3",
        payload={}, metadata_={},
    ))
    unguarded_session.commit()
    unguarded_session.add(Conversation(
        id="conv-3", platform="gemini_web",
        source_conversation_id="src-3", raw_archive_id="raw-3",
        metadata_={},
    ))
    unguarded_session.commit()

    guarded_session.add(MessageRecord(
        id="msg-1", conversation_id="conv-3", role="user",
        content="hello", topic_ids=[], metadata_={},
    ))
    with pytest.raises(LegacyTableWriteError, match="message_records"):
        guarded_session.commit()


def test_update_legacy_table_raises(guarded_session, unguarded_session):
    unguarded_session.add(RawArchiveItem(
        id="raw-upd", platform="gemini_web", source_type="test",
        imported_at="2026-01-01T00:00:00Z", checksum="ck-upd",
        payload={}, metadata_={},
    ))
    unguarded_session.commit()

    item = guarded_session.get(RawArchiveItem, "raw-upd")
    item.source_type = "modified"
    with pytest.raises(LegacyTableWriteError, match="raw_archive_items"):
        guarded_session.commit()


def test_topics_write_is_allowed(guarded_session):
    guarded_session.add(Topic(id="t-1", name="test topic", keywords=[]))
    guarded_session.commit()


def test_raw_evidence_write_is_allowed(guarded_session):
    guarded_session.add(RawEvidence(
        id="re-1", source_type="ai_conversation", source_system="pce",
        source_id="s-1", raw_format="json", is_reference_only=False,
        raw_body='{}', size_bytes=2, checksum="a" * 64,
        schema_version="v0.2", privacy_class="personal", metadata_={},
    ))
    guarded_session.commit()


def test_source_event_write_is_allowed(guarded_session):
    guarded_session.add(SourceEvent(
        id="se-1", kind="conversation_turn", source_system="pce",
        source_id="se-src-1", metadata_={},
    ))
    guarded_session.commit()


def test_memory_item_write_is_allowed(guarded_session):
    guarded_session.add(MemoryItem(
        id="mi-1", memory_type="conversation", source_system="pce",
        source_id="mi-src-1", privacy_class="personal", metadata_={},
    ))
    guarded_session.commit()


def test_core_insert_raw_archive_raises(guarded_session):
    """Core DML (session.execute(insert(...))) も before_execute で拒否される。"""
    # 用 __table__ 走纯 Core 路径（ORM entity 会进 bulk 路径，触及 guard 前先出错）
    stmt = pg_insert(RawArchiveItem.__table__).values(
        id="raw-core", platform="gemini_web", source_type="test",
        imported_at="2026-01-01T00:00:00Z", checksum="ck-core",
        payload={}, metadata={},
    )
    with pytest.raises(LegacyTableWriteError, match="raw_archive_items"):
        guarded_session.execute(stmt)


def test_core_update_conversation_raises(guarded_session, unguarded_session):
    """Core UPDATE も before_execute で拒否される。"""
    from sqlalchemy import update

    # 分两次 commit：同上，UOW 不保证按表级 FK 排序同批 INSERT
    unguarded_session.add(RawArchiveItem(
        id="raw-cu", platform="gemini_web", source_type="test",
        imported_at="2026-01-01T00:00:00Z", checksum="ck-cu",
        payload={}, metadata_={},
    ))
    unguarded_session.commit()
    unguarded_session.add(Conversation(
        id="conv-cu", platform="gemini_web",
        source_conversation_id="src-cu", raw_archive_id="raw-cu",
        metadata_={},
    ))
    unguarded_session.commit()

    stmt = update(Conversation).where(Conversation.id == "conv-cu").values(title="updated")
    with pytest.raises(LegacyTableWriteError, match="conversations"):
        guarded_session.execute(stmt)


def test_remove_guard_allows_legacy_write(legacy_guard_disabled):
    engine = create_engine(os.environ["PCE_TEST_DATABASE_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    install_legacy_guard(factory)
    remove_legacy_guard(factory)

    with factory() as session:
        session.add(RawArchiveItem(
            id="raw-noguard", platform="gemini_web", source_type="test",
            imported_at="2026-01-01T00:00:00Z", checksum="ck-noguard",
            payload={}, metadata_={},
        ))
        session.commit()

    Base.metadata.drop_all(engine)
