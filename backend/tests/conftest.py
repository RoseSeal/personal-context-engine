"""全局测试 fixture。

legacy_guard_disabled: 供 schema 元测试使用，标记该测试不安装 legacy guard，
允许通过 ORM 读取 v0.1 模型元数据（但不允许业务逻辑测试使用）。
"""

import pytest


@pytest.fixture(scope="module")
def legacy_guard_disabled():
    """标记当前测试豁免 legacy guard 约束。

    仅供 test_v02_schema_constraints.py 等 schema 元测试使用；
    不允许业务测试使用。该 fixture 本身不执行反注册操作：
    schema 测试自行创建不带 guard 的 session_factory。
    """
