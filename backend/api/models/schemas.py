"""Request and Response models for FastAPI endpoints."""

from typing import List, Optional, Union
from pydantic import BaseModel


class IngestRequest(BaseModel):
    """Request model for website ingestion endpoint."""

    url: Union[str, List[str]]
    client_id: str
    use_sitemap: Optional[bool] = False
    force_reindex: Optional[bool] = False

    model_config = {
        "json_schema_extra": {
            "example": {
                "url": "https://example.com/",
                "client_id": "shop_001",
                "use_sitemap": False,
                "force_reindex": False,
            }
        }
    }


class IngestResponse(BaseModel):
    """Response model for website ingestion."""

    status: str
    message: str
    chunks_indexed: Optional[int] = None
    client_id: str


class ChatRequest(BaseModel):
    """Request model for chat endpoint."""

    query: str
    client_id: str

    model_config = {
        "json_schema_extra": {
            "example": {
                "query": "What products or services do you offer?",
                "client_id": "shop_001",
            }
        }
    }


class ChatResponse(BaseModel):
    """Response model for chat endpoint."""

    status: str
    answer: str
    client_id: str
    product_links: Optional[List[str]] = None


class ErrorResponse(BaseModel):
    """Generic error response."""

    status: str
    error: str
    message: str
