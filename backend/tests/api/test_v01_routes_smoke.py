"""v0.1 路由烟雾测试：确认 conversations / search / topics 仍注册且旧契约外层结构不变。

只新增测试、不触碰 v0.1 路由代码（step-4 §3 范围约束）。
fixture 复用 tests/api/conftest.py 的 db_session / client。
"""

from fastapi.testclient import TestClient

from tests.api.conftest import db_required

pytestmark = db_required


def test_conversations_list_shape(client: TestClient) -> None:
    resp = client.get("/conversations")
    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body
    assert "total" in body
    assert "page" in body
    assert "page_size" in body


def test_search_with_q(client: TestClient) -> None:
    resp = client.get("/search", params={"q": "xyz"})
    assert resp.status_code == 200
    body = resp.json()
    assert "query" in body
    assert "results" in body
    assert "total" in body


def test_search_missing_q_422(client: TestClient) -> None:
    resp = client.get("/search")
    assert resp.status_code == 422


def test_topics_list_shape(client: TestClient) -> None:
    resp = client.get("/topics")
    assert resp.status_code == 200
    body = resp.json()
    assert "topics" in body
    assert isinstance(body["topics"], list)
