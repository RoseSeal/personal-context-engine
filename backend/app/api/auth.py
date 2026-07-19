"""写入端点访问控制（step-5 §4.1）。

三步检查：local-only host → 端点启用状态 → token 比较。
只读 GET API 不挂本依赖，保持无认证。
"""
from __future__ import annotations

import secrets

from fastapi import Header, HTTPException, Request

from app.core.config import settings

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "testclient"})


def write_endpoints_enabled() -> bool:
    """写入端点是否可用（token 已配置且未被 kill switch 关闭）。"""
    return settings.write_endpoints_enabled and settings.write_token is not None


def require_write_token(
    request: Request,
    authorization: str | None = Header(None),
) -> None:
    client_host = request.client.host if request.client else None
    if client_host not in _LOOPBACK_HOSTS:
        raise HTTPException(
            status_code=403, detail="write endpoints are local-only"
        )

    if settings.write_token is None:
        raise HTTPException(
            status_code=503,
            detail="write endpoints disabled: PCE_WRITE_TOKEN is not configured",
        )
    if not settings.write_endpoints_enabled:
        raise HTTPException(
            status_code=503, detail="write endpoints disabled"
        )

    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401, detail="invalid or missing write token"
        )
    provided = authorization.removeprefix("Bearer ")
    expected = settings.write_token.get_secret_value()
    # 时序侧信道防护：禁止用 == 比较（step-5 §8）
    if not secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(
            status_code=401, detail="invalid or missing write token"
        )
