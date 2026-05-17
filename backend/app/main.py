from fastapi import FastAPI
from fastapi.requests import Request
from fastapi.responses import JSONResponse

from app.api.conversations import router as conversations_router
from app.api.health import router as health_router
from app.api.search import router as search_router
from app.api.topics import router as topics_router

app = FastAPI(title="Personal Context Engine")
app.include_router(health_router)
app.include_router(conversations_router)
app.include_router(search_router)
app.include_router(topics_router)


@app.exception_handler(Exception)
def internal_server_error(_request: Request, _exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Internal server error"}, status_code=500)
