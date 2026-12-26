"""Request and Response models for FastAPI endpoints."""

from datetime import datetime
import re
from typing import Any, List, Literal, Optional, Union
import uuid

from pydantic import BaseModel, Field, field_validator

_HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _normalize_widget_config(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """Validate and normalize hex color codes inside tenant widget_config."""
    if value is None:
        return None
    normalized = dict(value)
    if "primary_color" in normalized and normalized["primary_color"] is not None:
        raw = str(normalized["primary_color"]).strip()
        if raw:
            candidate = raw if raw.startswith("#") else f"#{raw}"
            if not _HEX_COLOR_RE.match(candidate):
                raise ValueError(
                    "widget_config.primary_color must be a valid hex color (e.g. #1e3a8a)."
                )
            normalized["primary_color"] = candidate.lower()
        else:
            normalized.pop("primary_color", None)
    return normalized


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


class CitationItem(BaseModel):
    """Grounded citation source returned alongside an assistant answer."""

    title: str
    url: str
    section_title: str = ""


class ChatResponse(BaseModel):
    """Response model for chat endpoint."""

    status: str
    answer: str
    client_id: str
    session_id: Optional[str] = None
    message_id: Optional[uuid.UUID] = None
    product_links: Optional[List[str]] = None
    citations: Optional[List[CitationItem]] = None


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
    business_info: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @field_validator("widget_config")
    @classmethod
    def validate_widget_config(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _normalize_widget_config(value) or {}


class TenantUpdateRequest(BaseModel):
    """Partial update model for tenant settings."""

    name: Optional[str] = None
    allowed_domains: Optional[List[str]] = None
    widget_config: Optional[dict[str, Any]] = None
    business_info: Optional[dict[str, Any]] = None
    is_active: Optional[bool] = None

    @field_validator("widget_config")
    @classmethod
    def validate_widget_config(cls, value: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        return _normalize_widget_config(value)


class TenantResponse(BaseModel):
    """Public-safe tenant configuration response."""

    id: uuid.UUID
    client_id: str
    name: str
    allowed_domains: List[str]
    widget_config: dict[str, Any]
    business_info: dict[str, Any] = Field(default_factory=dict)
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
    leads_deleted: int = 0


class FeedbackRequest(BaseModel):
    """Request model for thumbs-up/down rating on a chat message."""

    client_id: str
    session_id: str
    message_id: uuid.UUID
    rating: int

    @field_validator("rating")
    @classmethod
    def _validate_rating(cls, value: int) -> int:
        if value not in (1, -1):
            raise ValueError("rating must be 1 (thumbs up) or -1 (thumbs down)")
        return value


class FeedbackResponse(BaseModel):
    """Response returned after recording message feedback."""

    status: str
    message_id: uuid.UUID
    rating: int


class LeadResponse(BaseModel):
    """Captured lead item returned by admin endpoints."""

    id: uuid.UUID
    session_id: Optional[uuid.UUID] = None
    name: str
    email: str
    phone: str
    inquiry: str
    source_query: str
    status: str
    created_at: datetime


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


class AdminLoginRequest(BaseModel):
    """Owner-only admin login credentials."""

    username: str
    password: str


class AdminTokenResponse(BaseModel):
    """Signed JWT response returned on successful admin login."""

    access_token: str
    token_type: str = "bearer"
    username: str
    expires_in: int


class AdminProfileResponse(BaseModel):
    """Authenticated admin profile."""

    username: str
    role: str = "admin"


class AdminIngestRequest(BaseModel):
    """Admin-triggered ingestion request for a tenant path parameter."""

    url: Union[str, List[str]]
    use_sitemap: Optional[bool] = False
    force_reindex: Optional[bool] = False
    resume: Optional[bool] = True
    max_urls: Optional[int] = Field(default=100, ge=1, le=1000)
    include_paths: Optional[List[str]] = None
    exclude_paths: Optional[List[str]] = None
    render_js: Optional[bool] = False


class UnansweredQuestionResponse(BaseModel):
    """Unanswered or negatively rated visitor question."""

    id: uuid.UUID
    question: str
    answer: str
    feedback_score: Optional[int] = None
    created_at: datetime


class TenantAnalyticsResponse(BaseModel):
    """Aggregated usage, feedback, and unanswered questions for a tenant."""

    client_id: str
    total_documents: int
    total_chunks: int
    total_products: int
    total_sessions: int
    total_messages: int
    thumbs_up: int
    thumbs_down: int
    total_leads: int
    unanswered_questions: List[UnansweredQuestionResponse]


class LeadStatusUpdateRequest(BaseModel):
    """Update captured lead status."""

    status: Literal["new", "contacted"]
