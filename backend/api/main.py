"""Main FastAPI application for the RAG Chatbot API."""

import asyncio
from contextlib import asynccontextmanager, suppress
import logging
from pathlib import Path
import sys

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse
from slowapi.errors import RateLimitExceeded

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from api.routes import admin, auth, chat, ingest, public
from core.config import get_settings
from core.rate_limit import limiter, rate_limit_exceeded_handler
from core.security import extract_request_origin, is_origin_allowed
from db.session import dispose_db_engine, get_session_factory
from repositories.rag_repository import PostgresRAGRepository, RAGRepository, get_rag_repository
from services.llm_client import reset_llm_client_async

logger = logging.getLogger(__name__)


async def _session_cleanup_loop(interval_seconds: int) -> None:
    """Periodically purge expired chat_sessions (and cascaded chat_messages)."""
    sleep_for = max(60, interval_seconds)
    while True:
        await asyncio.sleep(sleep_for)
        try:
            factory = get_session_factory()
            async with factory() as session:
                deleted = await PostgresRAGRepository(session).purge_expired_sessions()
                if deleted:
                    logger.info("Purged %d expired chat session(s).", deleted)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Session cleanup loop iteration failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    try:
        settings.validate_required()
    except ValueError as exc:
        logger.warning("Startup configuration check: %s", exc)

    app.state.ingest_tasks = set()
    cleanup_task = asyncio.create_task(
        _session_cleanup_loop(settings.session_cleanup_interval_seconds)
    )
    try:
        yield
    finally:
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task

        pending_tasks = list(getattr(app.state, "ingest_tasks", set()))
        for task in pending_tasks:
            task.cancel()
        for task in pending_tasks:
            with suppress(asyncio.CancelledError):
                await task

        await dispose_db_engine()
        await reset_llm_client_async()


settings = get_settings()

app = FastAPI(
    title="RAG Chatbot API",
    description="Multi-tenant website ingestion and grounded RAG chat API",
    version="1.3.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.state.ingest_tasks = set()
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _load_all_allowed_domains() -> list[str]:
    override = app.dependency_overrides.get(get_rag_repository)
    if override is not None:
        repo = override()
        return await repo.get_all_allowed_domains()

    factory = get_session_factory()
    async with factory() as session:
        repo = PostgresRAGRepository(session)
        return await repo.get_all_allowed_domains()


@app.middleware("http")
async def public_widget_cors_middleware(request: Request, call_next):
    """Handle dynamic Origin CORS for /api/v1/public/* based on tenant allowed_domains."""
    if not request.url.path.startswith("/api/v1/public/"):
        return await call_next(request)

    origin = extract_request_origin(request.headers.get("origin"))

    if request.method == "OPTIONS":
        if not origin:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={
                    "status": "error",
                    "error": "Forbidden",
                    "message": "Origin header is required for public widget preflight.",
                },
            )
        allowed_domains = await _load_all_allowed_domains()
        if not is_origin_allowed(origin, allowed_domains):
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={
                    "status": "error",
                    "error": "Forbidden",
                    "message": "Origin is not allowed for public widget access.",
                },
            )
        return Response(
            status_code=status.HTTP_204_NO_CONTENT,
            headers={
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
                "Vary": "Origin",
            },
        )

    response = await call_next(request)
    verified_origin = getattr(request.state, "verified_widget_origin", None)
    if verified_origin:
        response.headers["Access-Control-Allow-Origin"] = verified_origin
        response.headers["Vary"] = "Origin"
    return response


app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(public.router)
app.include_router(ingest.router)
app.include_router(chat.router)
app.include_router(ingest.legacy_router)
app.include_router(chat.legacy_router)


@app.get(
    "/widget/rag-chat-widget.umd.js",
    tags=["Widget"],
    summary="Serve embeddable Shadow DOM widget bundle",
)
async def serve_widget_bundle():
    """Serve the compiled UMD widget bundle directly from FastAPI with public CORS."""
    bundle_path = REPO_ROOT / "widget" / "rag-chat-widget.umd.js"
    if not bundle_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Widget bundle not found. Run 'npm run build' in widget/.",
        )
    return FileResponse(
        path=bundle_path,
        media_type="application/javascript",
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "public, max-age=300",
        },
    )


@app.get("/health", tags=["System"], summary="Deep health check")
async def health_check(repo: RAGRepository = Depends(get_rag_repository)):
    """Verify PostgreSQL connectivity and pgvector extension readiness."""
    db_ok, pgvector_ok = await repo.check_health()
    if not db_ok or not pgvector_ok:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unhealthy",
                "service": "RAG Chatbot API",
                "version": "1.3.0",
                "database": "connected" if db_ok else "unavailable",
                "pgvector": "enabled" if pgvector_ok else "unavailable",
            },
        )
    return {
        "status": "healthy",
        "service": "RAG Chatbot API",
        "version": "1.3.0",
        "database": "connected",
        "pgvector": "enabled",
    }


@app.get("/", tags=["System"], summary="API Information")
async def root():
    """Welcome endpoint with API information."""
    return {
        "service": "RAG Chatbot API",
        "version": "1.3.0",
        "message": "Welcome to the RAG Chatbot API",
        "endpoints": {
            "docs": "/docs",
            "redoc": "/redoc",
            "health": "/health",
            "auth_login": "/api/v1/auth/login",
            "admin_tenants": "/api/v1/admin/tenants",
            "ingest": "/api/v1/ingest",
            "ingest_status": "/api/v1/ingest/{job_id}",
            "chat": "/api/v1/chat",
            "public_widget_config": "/api/v1/public/widget-config/{client_id}",
            "public_chat": "/api/v1/public/chat",
            "public_feedback": "/api/v1/public/feedback",
            "public_clear_session": "/api/v1/public/sessions/{session_id}",
        },
    }


def custom_openapi():
    """Add API key requirement to OpenAPI schema."""
    if app.openapi_schema:
        return app.openapi_schema

    openapi_schema = get_openapi(
        title="RAG Chatbot API",
        version="1.3.0",
        description="Multi-tenant website ingestion and grounded RAG chat API",
        routes=app.routes,
    )
    openapi_schema["components"]["securitySchemes"] = {
        "APIKeyHeader": {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
            "description": "Master Admin API Key (/api/v1/admin/*) or Tenant API Key (sk_live_...)",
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
