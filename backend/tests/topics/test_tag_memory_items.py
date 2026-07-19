"""step-6 §6：tag_memory_items 对 MemoryItem 的规则打标（需要 PostgreSQL）。"""
from __future__ import annotations

import os

import pytest
from sqlalchemy import select

from app.models.memory_item import MemoryItem
from app.topics.tagger import tag_memory_items, upsert_topics

from ..api.conftest import make_memory_item

pytestmark = pytest.mark.skipif(
    not os.environ.get("PCE_TEST_DATABASE_URL"),
    reason="PCE_TEST_DATABASE_URL is required for PostgreSQL integration tests",
)


@pytest.fixture()
def seeded(db_session):
    upsert_topics(db_session)
    # 跨三个平台的 MemoryItem（DoD #3）
    make_memory_item(
        db_session, id="mi-t-gemini", source_system="gemini_web",
        title="debug python code", content="how to debug",
    )
    make_memory_item(
        db_session, id="mi-t-chatgpt", source_system="chatgpt",
        title=None, content=None, summary="准备面试和简历",
    )
    make_memory_item(
        db_session, id="mi-t-claude", source_system="claude",
        title="旅行计划", content="去日本旅行的健康饮食安排",
    )
    make_memory_item(
        db_session, id="mi-t-none", source_system="chatgpt",
        title="qqq", content="zzz", summary="no keyword here",
    )
    db_session.commit()


class TestTagMemoryItems:
    def test_tags_across_platforms(self, db_session, seeded):
        result = tag_memory_items(db_session)
        assert result.total == 4
        assert result.tagged == 3
        assert result.untagged == 1

        by_id = {
            mi.id: mi.topic_ids
            for mi in db_session.scalars(select(MemoryItem)).all()
        }
        assert "coding" in by_id["mi-t-gemini"]
        assert "career" in by_id["mi-t-chatgpt"]     # summary 也参与匹配
        assert "life" in by_id["mi-t-claude"]
        assert by_id["mi-t-none"] == []

    def test_rerun_is_idempotent(self, db_session, seeded):
        tag_memory_items(db_session)
        first = {
            mi.id: list(mi.topic_ids)
            for mi in db_session.scalars(select(MemoryItem)).all()
        }
        tag_memory_items(db_session)
        second = {
            mi.id: list(mi.topic_ids)
            for mi in db_session.scalars(select(MemoryItem)).all()
        }
        assert first == second

    def test_overwrites_existing_hint(self, db_session, seeded):
        # step-5 写入端点落的 hint 会被权威打标覆盖（step-6 §4.1）
        make_memory_item(
            db_session, id="mi-t-hint", source_system="pce",
            title="just a note", topic_ids=["stale-hint"],
        )
        db_session.commit()
        tag_memory_items(db_session)
        mi = db_session.get(MemoryItem, "mi-t-hint")
        db_session.refresh(mi)
        assert mi.topic_ids == []

    def test_dry_run_does_not_write(self, db_session, seeded):
        result = tag_memory_items(db_session, dry_run=True)
        assert result.tagged == 3
        mi = db_session.get(MemoryItem, "mi-t-gemini")
        db_session.refresh(mi)
        assert mi.topic_ids == []
