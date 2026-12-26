"""Authenticated tenant chat endpoints - bounded agentic RAG, memory, and SSE streaming."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from api.middleware.auth import enforce_tenant_ownership, require_tenant_key
from api.models.schemas import ChatRequest, ChatResponse, CitationItem
from core.config import get_settings
from core.rate_limit import (
    _is_rate_limit_disabled,
    get_api_key_or_ip_rate_key,
    limiter,
)
from repositories.rag_repository import AuthenticatedTenant, RAGRepository, get_rag_repository
from services.chatbot import chat_with_agent_session, stream_chat_with_session
from services.llm_client import GeminiAPIError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["Chat"])
legacy_router = APIRouter(prefix="/chat", tags=["Chat (Legacy)"], deprecated=True)


def _format_sse_event(event_name: str, payload: dict) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


async def _handle_chat(
    body: ChatRequest,
    auth_tenant: AuthenticatedTenant,
    repo: RAGRepository,
):
    if not body.query or not body.client_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="query and client_id are required",
        )

    tenant_slug = enforce_tenant_ownership(auth_tenant, body.client_id)

    if body.stream:
        async def event_stream():
            try:
                async for item in stream_chat_with_session(
                    body.query,
                    tenant_slug,
                    session_id=body.session_id,
                    repo=repo,
                ):
                    yield _format_sse_event(item["event"], item["data"])
            except ValueError as exc:
                yield _format_sse_event("error", {"message": str(exc)})
            except GeminiAPIError as exc:
                logger.error("Gemini API error during streaming chat: %s", exc)
                yield _format_sse_event(
                    "error",
                    {"message": "AI service is temporarily unavailable. Please try again."},
                )
            except Exception as exc:
                logger.exception("Unexpected streaming chat error for %s: %s", tenant_slug, exc)
                yield _format_sse_event(
                    "error",
                    {"message": "Sorry, I'm temporarily unavailable. Please try again."},
                )

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    try:
        res = await chat_with_agent_session(
            body.query,
            tenant_slug,
            session_id=body.session_id,
            repo=repo,
        )

        return ChatResponse(
            status="success",
            answer=res.answer,
            product_links=res.product_links if res.product_links else None,
            citations=[CitationItem(**c) for c in res.citations] if res.citations else None,
            client_id=tenant_slug,
            session_id=res.session_id,
            message_id=res.message_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except GeminiAPIError as exc:
        logger.error("Gemini API error during chat: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI service is temporarily unavailable. Please try again in a moment.",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected chat error for client %s: %s", tenant_slug, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Sorry, I'm temporarily unavailable. Please try again in a moment.",
        ) from exc


@router.post(
    "",
    response_model=ChatResponse,
    summary="Chat with RAG bot",
    description="Supports bounded agentic tools, citations, multi-turn session_id, and SSE streaming.",
)
@limiter.limit(
    lambda: get_settings().rate_limit_chat,
    key_func=get_api_key_or_ip_rate_key,
    exempt_when=_is_rate_limit_disabled,
)
async def chat_v1(
    request: Request,
    body: ChatRequest,
    auth_tenant: AuthenticatedTenant = Depends(require_tenant_key),
    repo: RAGRepository = Depends(get_rag_repository),
):
    """Chat with the RAG-powered chatbot (authenticated tenant)."""
    return await _handle_chat(body, auth_tenant, repo)


@legacy_router.post(
    "",
    response_model=ChatResponse,
    summary="Chat with RAG bot (deprecated; use /api/v1/chat)",
)
@limiter.limit(
    lambda: get_settings().rate_limit_chat,
    key_func=get_api_key_or_ip_rate_key,
    exempt_when=_is_rate_limit_disabled,
)
async def chat_legacy(
    request: Request,
    body: ChatRequest,
    auth_tenant: AuthenticatedTenant = Depends(require_tenant_key),
    repo: RAGRepository = Depends(get_rag_repository),
):
    """Deprecated alias for POST /api/v1/chat."""
    return await _handle_chat(body, auth_tenant, repo)
