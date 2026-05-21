"""legacy_guard — 阻止任何写入操作（ORM 与 Core DML）落到 v0.1 三张表。

v0.1 三表（raw_archive_items / conversations / message_records）从 v0.2 起只读保留；
新数据应走 raw_evidence / source_event / memory_item。
遇到 LegacyTableWriteError 不应被业务代码静默捕获——它代表设计意图。

install_legacy_guard 同时安装两层防护：
  1. before_flush  — 捕获 ORM session.add/delete 路径（失败早，报错含 tablename）
  2. before_execute — 捕获 Core DML（session.execute(insert/update/delete(...))）路径
"""

from sqlalchemy import event
from sqlalchemy.orm import Session
from sqlalchemy.sql.dml import UpdateBase

LEGACY_TABLES: frozenset[str] = frozenset({"raw_archive_items", "conversations", "message_records"})


class LegacyTableWriteError(RuntimeError):
    """试图向已停用的 v0.1 表写入数据。"""


def _before_flush(session: Session, flush_context, instances) -> None:  # noqa: ARG001
    for obj in (*session.new, *session.dirty, *session.deleted):
        tablename = getattr(obj.__class__, "__tablename__", None)
        if tablename in LEGACY_TABLES:
            raise LegacyTableWriteError(
                f"v0.1 表 {tablename!r} 已只读保留；新数据请走 v0.2 schema"
                " (raw_evidence / source_event / memory_item)"
            )


def _before_execute(conn, clauseelement, multiparams, params, execution_options) -> None:  # noqa: ARG001
    if isinstance(clauseelement, UpdateBase):
        table = getattr(clauseelement, "table", None)
        tablename = getattr(table, "name", None)
        if tablename in LEGACY_TABLES:
            raise LegacyTableWriteError(
                f"v0.1 表 {tablename!r} 已只读保留；新数据请走 v0.2 schema"
                " (raw_evidence / source_event / memory_item)"
            )


def install_legacy_guard(session_factory, engine=None) -> None:
    """在 session_factory 与 engine 上注册 legacy guard。

    engine 未显式传入时自动从 session_factory.kw['bind'] 获取。
    """
    event.listen(session_factory, "before_flush", _before_flush)
    _engine = engine or session_factory.kw.get("bind")
    if _engine is not None and not event.contains(_engine, "before_execute", _before_execute):
        event.listen(_engine, "before_execute", _before_execute)


def remove_legacy_guard(session_factory, engine=None) -> None:
    """从 session_factory 与 engine 移除 legacy guard（仅供测试 fixture 使用）。"""
    if event.contains(session_factory, "before_flush", _before_flush):
        event.remove(session_factory, "before_flush", _before_flush)
    _engine = engine or session_factory.kw.get("bind")
    if _engine is not None and event.contains(_engine, "before_execute", _before_execute):
        event.remove(_engine, "before_execute", _before_execute)
