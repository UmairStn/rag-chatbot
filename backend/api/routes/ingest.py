"""Website ingestion endpoint - POST /ingest."""

import logging

from fastapi import APIRouter, Depends, HTTPException, status

from api.middleware.auth import APIKeyValidator, API_KEY_HEADER
from api.models.schemas import IngestRequest, IngestResponse
from services.indexer import index_website_data
from services.llm_client import GeminiAPIError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ingest", tags=["Ingestion"])


@router.post(
    "",
    response_model=IngestResponse,
    summary="Ingest a website",
    description="Scrape URL(s) or sitemap into Markdown/JSON-LD, chunk, embed via Gemini, and store in ChromaDB.",
)
async def ingest_website(
    request: IngestRequest,
    api_key: str = Depends(API_KEY_HEADER),
):
    """Ingest website(s) for a tenant."""
    await APIKeyValidator.verify_api_key(api_key)

    if not request.url or not request.client_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="url and client_id are required",
        )

    if isinstance(request.url, list) and len(request.url) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="url list cannot be empty",
        )

    try:
        result = index_website_data(
            request.url,
            request.client_id,
            use_sitemap=bool(request.use_sitemap),
            force_reindex=bool(request.force_reindex),
        )

        if result.get("status") == "already_indexed":
            return IngestResponse(
                status="already_indexed",
                message=result.get("message", "Data already indexed for this client"),
                chunks_indexed=0,
                client_id=request.client_id,
            )

        return IngestResponse(
            status="success",
            message=result.get("message", f"Successfully indexed website for {request.client_id}"),
            chunks_indexed=result.get("chunks_indexed"),
            client_id=request.client_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except GeminiAPIError as exc:
        logger.error("Gemini API error during ingest: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream AI embedding service is temporarily unavailable.",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected ingest error for client %s: %s", request.client_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Website indexing failed due to an internal error.",
        ) from exc
