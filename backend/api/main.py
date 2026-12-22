"""Main FastAPI application for the RAG Chatbot API."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path
import sys

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from api.routes import chat, ingest
from core.config import get_settings
from services.llm_client import reset_llm_client

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    try:
        settings.validate_required()
    except ValueError as exc:
        logger.warning("Startup configuration check: %s", exc)
    yield
    reset_llm_client()


settings = get_settings()

app = FastAPI(
    title="RAG Chatbot API",
    description="Ingest websites and chat with AI using Retrieval Augmented Generation (RAG)",
    version="1.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(ingest.router)
app.include_router(chat.router)


@app.get("/health", tags=["System"], summary="Health check")
async def health_check():
    """Check API health status."""
    return {
        "status": "healthy",
        "service": "RAG Chatbot API",
        "version": "1.1.0",
    }


@app.get("/", tags=["System"], summary="API Information")
async def root():
    """Welcome endpoint with API information."""
    return {
        "service": "RAG Chatbot API",
        "version": "1.1.0",
        "message": "Welcome to the RAG Chatbot API",
        "endpoints": {
            "docs": "/docs",
            "redoc": "/redoc",
            "health": "/health",
            "ingest": "/ingest",
            "chat": "/chat",
        },
    }


def custom_openapi():
    """Add API key requirement to OpenAPI schema."""
    if app.openapi_schema:
        return app.openapi_schema

    openapi_schema = get_openapi(
        title="RAG Chatbot API",
        version="1.1.0",
        description="Ingest websites and chat with AI using Retrieval Augmented Generation",
        routes=app.routes,
    )
    openapi_schema["components"]["securitySchemes"] = {
        "APIKeyHeader": {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
            "description": "API Key for authentication",
        }
    }
    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    """Custom HTTP exception handler."""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "status": "error",
            "error": "HTTP Exception",
            "message": exc.detail,
        },
    )


@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    """Catch-all exception handler without leaking internal stack details."""
    logger.exception("Unhandled exception: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "status": "error",
            "error": "Internal Server Error",
            "message": "An unexpected internal error occurred.",
        },
    )


if __name__ == "__main__":
    import uvicorn

    cfg = get_settings()
    uvicorn.run(
        "api.main:app",
        host=cfg.api_host,
        port=cfg.api_port,
        reload=cfg.api_reload,
        log_level="info",
    )
