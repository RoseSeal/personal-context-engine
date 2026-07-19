from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.auth import write_endpoints_enabled
from app.db.session import engine

router = APIRouter()


@router.get("/health")
@router.get("/healthz")
def healthz() -> JSONResponse:
    write_enabled = write_endpoints_enabled()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return JSONResponse({"status": "ok", "database": "ok", "write_enabled": write_enabled})
    except Exception:
        return JSONResponse(
            {"status": "degraded", "database": "unreachable", "write_enabled": write_enabled},
            status_code=503,
        )
