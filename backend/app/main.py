import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.requests import Request
from fastapi.responses import JSONResponse

from app.api.auth import write_endpoints_enabled
from app.api.conversations import router as conversations_router
from app.api.health import router as health_router
from app.api.memory import router as memory_router
from app.api.memory_topics import router as memory_topics_router
from app.api.search import router as search_router
from app.api.topics import router as topics_router
from app.api.write import health_router as write_health_router
from app.api.write import router as write_router
from app.core.config import settings

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    if write_endpoints_enabled():
        logger.info("write endpoints enabled")
    elif settings.write_token is None:
        logger.info("write endpoints disabled: PCE_WRITE_TOKEN not set")
    else:
        logger.info("write endpoints disabled: kill switch (PCE_WRITE_ENDPOINTS_ENABLED)")
    yield


app = FastAPI(title="Personal Context Engine", lifespan=_lifespan)
# CORS 保持 GET-only：写入端点对浏览器侧 fetch 预检一律拒绝（step-5 §4.6，有意为之）
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(http://localhost:\d+|http://127\.0\.0\.1:\d+|tauri://localhost)$",
    allow_methods=["GET"],
    allow_headers=["*"],
)
app.include_router(health_router)
app.include_router(conversations_router)
app.include_router(search_router)
app.include_router(topics_router)
app.include_router(memory_router)
app.include_router(memory_topics_router)
app.include_router(write_router)
app.include_router(write_health_router)


@app.middleware("http")
async def limit_write_body_size(request: Request, call_next):
    if request.method == "POST" and request.url.path.startswith("/write/"):
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > settings.write_max_body_bytes:
            return JSONResponse(
                {"detail": f"request body exceeds {settings.write_max_body_bytes} bytes"},
                status_code=413,
            )
    return await call_next(request)


@app.exception_handler(Exception)
def internal_server_error(_request: Request, _exc: Exception) -> JSONResponse:
    logger.exception("Unhandled request error")
    return JSONResponse({"detail": "Internal server error"}, status_code=500)
