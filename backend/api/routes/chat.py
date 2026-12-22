"""Chat endpoint - POST /chat."""

import logging

from fastapi import APIRouter, Depends, HTTPException, status

from api.middleware.auth import APIKeyValidator, API_KEY_HEADER
from api.models.schemas import ChatRequest, ChatResponse
from services.chatbot import get_chatbot_response
from services.llm_client import GeminiAPIError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.post(
    "",
    response_model=ChatResponse,
    summary="Chat with RAG bot",
    description="Submit a query to get a Gemini-powered answer grounded in the tenant's indexed website content.",
)
async def chat(
    request: ChatRequest,
    api_key: str = Depends(API_KEY_HEADER),
):
    """Chat with the RAG-powered chatbot."""
    await APIKeyValidator.verify_api_key(api_key)

    if not request.query or not request.client_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="query and client_id are required",
        )

    try:
        answer, product_links = get_chatbot_response(request.query, request.client_id)

        return ChatResponse(
            status="success",
            answer=answer,
            product_links=product_links if product_links else None,
            client_id=request.client_id,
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
        logger.exception("Unexpected chat error for client %s: %s", request.client_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Sorry, I'm temporarily unavailable. Please try again in a moment.",
        ) from exc
