"""MCP 适配层测试 fixture:复用 tests/api 的 DB fixture。"""

from ..api.conftest import db_session  # noqa: F401  (re-export pytest fixture)
