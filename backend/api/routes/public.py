"""Public domain-locked widget endpoints (no browser API secrets)."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from api.middleware.auth import verify_widget_origin
from api.models.schemas import (
    ChatRequest,
    ChatResponse,
    CitationItem,
    FeedbackRequest,
    FeedbackResponse,
    PublicWidgetConfigResponse,
    SessionDeleteResponse,
)
from core.config import get_settings
from core.rate_limit import (
    _is_rate_limit_disabled,
    enforce_tenant_rate_limit,
    get_ip_rate_key,
    limiter,
)
from repositories.rag_repository import RAGRepository, get_rag_repository
from services.chatbot import chat_with_agent_session, stream_chat_with_session
from services.llm_client import GeminiAPIError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/public", tags=["Public Widget"])


def _format_sse_event(event_name: str, payload: dict) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


@router.get(
    "/widget-config/{client_id}",
    response_model=PublicWidgetConfigResponse,
    summary="Get public widget configuration",
    description="Returns tenant widget branding after verifying Origin/Referer against allowed_domains.",
)
@limiter.limit(
    lambda: get_settings().rate_limit_widget_config,
    key_func=get_ip_rate_key,
    exempt_when=_is_rate_limit_disabled,
)
async def get_public_widget_config(
    request: Request,
    response: Response,
    client_id: str,
    repo: RAGRepository = Depends(get_rag_repository),
):
    tenant, _ = await verify_widget_origin(request, client_id, repo)
    cfg = tenant.widget_config or {}
    response.headers["Cache-Control"] = "no-store"
    return PublicWidgetConfigResponse(
        client_id=tenant.slug,
        title=str(cfg.get("title") or f"{tenant.name} Assistant"),
        greeting=str(cfg.get("greeting") or "Hello! How can I help you today?"),
        primary_color=str(cfg.get("primary_color") or "#1e3a8a"),
        placeholder=str(cfg.get("placeholder") or "Type your message..."),
    )


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Public domain-locked widget chat",
    description="Serves grounded agentic RAG chat with citations, session memory, and optional SSE streaming.",
)
@limiter.limit(
    lambda: get_settings().rate_limit_public_chat_ip,
    key_func=get_ip_rate_key,
    exempt_when=_is_rate_limit_disabled,
)
async def public_widget_chat(
    request: Request,
    body: ChatRequest,
    repo: RAGRepository = Depends(get_rag_repository),
):
    if not body.query or not body.client_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="query and client_id are required",
        )

    tenant, origin = await verify_widget_origin(request, body.client_id, repo)
    enforce_tenant_rate_limit(
        tenant_slug=tenant.slug,
        limit_value=get_settings().rate_limit_public_chat_tenant,
        scope="public_chat",
    )

    if body.stream:
        async def event_stream():
            try:
                async for item in stream_chat_with_session(
                    body.query,
                    tenant.slug,
                    session_id=body.session_id,
                    repo=repo,
                ):
                    yield _format_sse_event(item["event"], item["data"])
            except ValueError as exc:
                yield _format_sse_event("error", {"message": str(exc)})
            except GeminiAPIError as exc:
                logger.error("Gemini API error during public streaming chat: %s", exc)
                yield _format_sse_event(
                    "error",
                    {"message": "AI service is temporarily unavailable. Please try again."},
                )
            except Exception as exc:
                logger.exception("Unexpected public streaming error for %s: %s", tenant.slug, exc)
                yield _format_sse_event(
                    "error",
                    {"message": "Sorry, I'm temporarily unavailable. Please try again."},
                )

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Access-Control-Allow-Origin": origin,
                "Vary": "Origin",
            },
        )

    try:
        res = await chat_with_agent_session(
            body.query,
            tenant.slug,
            session_id=body.session_id,
            repo=repo,
        )
        return ChatResponse(
            status="success",
            answer=res.answer,
            product_links=res.product_links if res.product_links else None,
            citations=[CitationItem(**c) for c in res.citations] if res.citations else None,
            client_id=tenant.slug,
            session_id=res.session_id,
            message_id=res.message_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except GeminiAPIError as exc:
        logger.error("Gemini API error during public chat: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI service is temporarily unavailable. Please try again in a moment.",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected public chat error for client %s: %s", tenant.slug, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Sorry, I'm temporarily unavailable. Please try again in a moment.",
        ) from exc


@router.post(
    "/feedback",
    response_model=FeedbackResponse,
    summary="Submit thumbs-up/down rating for an assistant message",
)
@limiter.limit(
    lambda: get_settings().rate_limit_feedback,
    key_func=get_ip_rate_key,
    exempt_when=_is_rate_limit_disabled,
)
async def submit_public_feedback(
    request: Request,
    body: FeedbackRequest,
    repo: RAGRepository = Depends(get_rag_repository),
):
    tenant, _ = await verify_widget_origin(request, body.client_id, repo)
    updated = await repo.record_message_feedback(
        tenant_id=tenant.id,
        external_session_id=body.session_id,
        message_id=body.message_id,
        rating=body.rating,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assistant message not found for this tenant session.",
        )
    return FeedbackResponse(
        status="success",
        message_id=body.message_id,
        rating=body.rating,
    )


@router.delete(
    "/sessions/{session_id}",
    response_model=SessionDeleteResponse,
    summary="Clear a public widget chat session",
)
async def clear_public_chat_session(
    request: Request,
    session_id: str,
    client_id: str = Query(..., min_length=1),
    repo: RAGRepository = Depends(get_rag_repository),
):
    tenant, _ = await verify_widget_origin(request, client_id, repo)
    deleted = await repo.delete_chat_session(tenant.id, session_id)
    return SessionDeleteResponse(
        status="success",
        session_id=session_id,
        deleted=deleted,
    )
