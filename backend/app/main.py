import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.requests import Request
from fastapi.responses import JSONResponse

from app.api.conversations import router as conversations_router
from app.api.health import router as health_router
from app.api.memory import router as memory_router
from app.api.search import router as search_router
from app.api.topics import router as topics_router

app = FastAPI(title="Personal Context Engine")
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
logger = logging.getLogger(__name__)


@app.exception_handler(Exception)
def internal_server_error(_request: Request, _exc: Exception) -> JSONResponse:
    logger.exception("Unhandled request error")
    return JSONResponse({"detail": "Internal server error"}, status_code=500)
