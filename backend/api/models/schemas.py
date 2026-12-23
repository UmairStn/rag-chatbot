"""Request and Response models for FastAPI endpoints."""

from datetime import datetime
from typing import Any, List, Optional, Union
import uuid

from pydantic import BaseModel, Field


class IngestRequest(BaseModel):
    """Request model for website ingestion endpoint."""

    url: Union[str, List[str]]
    client_id: str
    use_sitemap: Optional[bool] = False
    force_reindex: Optional[bool] = False
    resume: Optional[bool] = True
    max_urls: Optional[int] = Field(default=100, ge=1, le=1000)
    include_paths: Optional[List[str]] = None
    exclude_paths: Optional[List[str]] = None
    render_js: Optional[bool] = False

    model_config = {
        "json_schema_extra": {
            "example": {
                "url": "https://example.com/",
                "client_id": "shop_001",
                "use_sitemap": False,
                "force_reindex": False,
                "resume": True,
                "max_urls": 100,
            }
        }
    }


class IngestResponse(BaseModel):
    """Legacy synchronous ingestion response shape."""

    status: str
    message: str
    chunks_indexed: Optional[int] = None
    client_id: str


class IngestAcceptedResponse(BaseModel):
    """Async background ingestion accepted response (202 Accepted)."""

    status: str
    job_id: uuid.UUID
    client_id: str
    message: str


class IngestJobStatusResponse(BaseModel):
    """Live progress and status of an ingestion job."""

    job_id: uuid.UUID
    client_id: str
    status: str
    total_urls: int
    pages_scraped: int
    pages_skipped: int
    chunks_indexed: int
    progress_percent: float
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime


class ChatRequest(BaseModel):
    """Request model for chat endpoint."""

    query: str
    client_id: str
    session_id: Optional[str] = None
    stream: bool = False

    model_config = {
        "json_schema_extra": {
            "example": {
                "query": "What products or services do you offer?",
                "client_id": "shop_001",
                "session_id": "sess_123",
                "stream": False,
            }
        }
    }


class ChatResponse(BaseModel):
    """Response model for chat endpoint."""

    status: str
    answer: str
    client_id: str
    session_id: Optional[str] = None
    product_links: Optional[List[str]] = None


class ErrorResponse(BaseModel):
    """Generic error response."""

    status: str
    error: str
    message: str


class TenantUpsertRequest(BaseModel):
    """Request model for creating or updating a tenant."""

    client_id: str
    name: Optional[str] = None
    allowed_domains: List[str] = Field(default_factory=list)
    widget_config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class TenantUpdateRequest(BaseModel):
    """Partial update model for tenant settings."""

    name: Optional[str] = None
    allowed_domains: Optional[List[str]] = None
    widget_config: Optional[dict[str, Any]] = None
    is_active: Optional[bool] = None


class TenantResponse(BaseModel):
    """Public-safe tenant configuration response."""

    id: uuid.UUID
    client_id: str
    name: str
    allowed_domains: List[str]
    widget_config: dict[str, Any]
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class TenantSummaryResponse(BaseModel):
    """Admin tenant list summary with document and chunk counts."""

    id: uuid.UUID
    client_id: str
    name: str
    is_active: bool
    allowed_domains: List[str]
    document_count: int
    chunk_count: int
    created_at: Optional[datetime] = None


class TenantDataDeleteResponse(BaseModel):
    """Summary returned when wiping all indexed/session data for a tenant."""

    status: str
    client_id: str
    documents_deleted: int
    ingest_jobs_deleted: int
    chat_sessions_deleted: int


class SessionDeleteResponse(BaseModel):
    """Response returned when clearing a public chat session."""

    status: str
    session_id: str
    deleted: bool


class ApiKeyCreateRequest(BaseModel):
    """Request model for minting a new tenant API key."""

    name: str = "default"


class ApiKeyCreatedResponse(BaseModel):
    """Response returned once when a new tenant API key is created."""

    id: uuid.UUID
    client_id: str
    name: str
    key_prefix: str
    api_key: str
    created_at: datetime


class ApiKeyInfoResponse(BaseModel):
    """Metadata for an existing tenant API key (secret never returned)."""

    id: uuid.UUID
    key_prefix: str
    name: str
    is_active: bool
    last_used_at: Optional[datetime] = None
    created_at: datetime


class PublicWidgetConfigResponse(BaseModel):
    """Public widget UI configuration returned to verified customer domains."""

    client_id: str
    title: str
    greeting: str
    primary_color: str
    placeholder: str
