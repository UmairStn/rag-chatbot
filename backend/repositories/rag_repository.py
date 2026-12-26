"""Repository interface and PostgreSQL + pgvector implementation for multi-tenant RAG."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import re
from typing import Any, Protocol
import uuid

from fastapi import Depends
from sqlalchemy import Select, delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import decrypt_message_content, encrypt_message_content
from core.validation import validate_client_id
from db.models import ApiKey, ChatMessage, ChatSession, Document, DocumentChunk, IngestJob, Lead, Product, Tenant
from db.session import get_db_session
from services.scraper import ScrapedPage

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TenantRecord:
    """Lightweight tenant summary returned by repositories."""

    id: uuid.UUID
    slug: str
    name: str


@dataclass(frozen=True)
class TenantDetail:
    """Full tenant configuration including allowed domains, widget settings, and business info."""

    id: uuid.UUID
    slug: str
    name: str
    allowed_domains: list[str]
    widget_config: dict[str, Any]
    is_active: bool
    business_info: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class ApiKeyRecord:
    """Safe API key metadata (never contains the plaintext secret or hash)."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    key_prefix: str
    name: str
    is_active: bool
    last_used_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class AuthenticatedTenant:
    """Resolved tenant + key identity returned on valid X-API-Key authentication."""

    tenant_id: uuid.UUID
    tenant_slug: str
    key_id: uuid.UUID
    key_prefix: str


@dataclass(frozen=True)
class IngestJobRecord:
    """Ingestion job state and progress metrics."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    source_urls: list[str]
    use_sitemap: bool
    force_reindex: bool
    status: str
    total_urls: int
    pages_scraped: int
    pages_skipped: int
    chunks_indexed: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime

    @property
    def progress_percent(self) -> float:
        if self.status == "completed":
            return 100.0
        if self.total_urls <= 0:
            return 0.0
        done = min(self.total_urls, self.pages_scraped + self.pages_skipped)
        return round((done / self.total_urls) * 100.0, 1)


@dataclass(frozen=True)
class ChatSessionRecord:
    """Active non-expired chat session record."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    external_session_id: str
    expires_at: datetime


@dataclass(frozen=True)
class ChatHistoryTurn:
    """Single decrypted conversation turn."""

    role: str
    content: str


@dataclass(frozen=True)
class TenantSummary:
    """Admin overview item for a tenant with document and chunk counts."""

    id: uuid.UUID
    client_id: str
    name: str
    is_active: bool
    allowed_domains: list[str]
    document_count: int
    chunk_count: int
    created_at: datetime | None = None


@dataclass(frozen=True)
class ProductRecord:
    """Structured product item stored in the products table."""

    id: uuid.UUID
    name: str
    sku: str
    price: str
    currency: str
    availability: str
    url: str
    description: str


@dataclass(frozen=True)
class LeadRecord:
    """Captured visitor lead record."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    session_id: uuid.UUID | None
    name: str
    email: str
    phone: str
    inquiry: str
    source_query: str
    status: str
    created_at: datetime


@dataclass(frozen=True)
class UnansweredQuestion:
    """User question that received a fallback or negative-feedback response."""

    id: uuid.UUID
    question: str
    answer: str
    feedback_score: int | None
    created_at: datetime


@dataclass(frozen=True)
class TenantAnalytics:
    """Aggregated usage, feedback, and unanswered-question metrics for a tenant."""

    total_documents: int
    total_chunks: int
    total_products: int
    total_sessions: int
    total_messages: int
    thumbs_up: int
    thumbs_down: int
    total_leads: int
    unanswered_questions: list[UnansweredQuestion]


FALLBACK_ANSWER_MARKERS = (
    "couldn't find relevant information",
    "could not find relevant information",
    "couldn't generate a response",
)


def _is_unanswered_or_downvoted(answer_text: str, feedback_score: int | None) -> bool:
    if feedback_score == -1:
        return True
    low = (answer_text or "").lower()
    return any(marker in low for marker in FALLBACK_ANSWER_MARKERS)


def _parse_numeric_price(raw_price: str) -> float | None:
    cleaned = re.sub(r"[^0-9.]", "", (raw_price or "").replace(",", ""))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


@dataclass(frozen=True)
class IndexEmbeddingMeta:
    """Embedding model and dimension recorded for a tenant's indexed documents."""

    embedding_model: str
    embedding_dim: int


@dataclass
class ChunkRecordInput:
    """Prepared chunk payload ready for persistence."""

    chunk_index: int
    chunk_hash: str
    enriched_text: str
    parent_text: str
    source_url: str
    page_title: str
    section_title: str
    product_links: list[str] = field(default_factory=list)
    embedding: list[float] = field(default_factory=list)


@dataclass
class SearchCandidate:
    """Candidate chunk returned by hybrid vector + keyword retrieval."""

    id: str
    enriched_text: str
    parent_text: str
    source_url: str
    page_title: str
    section_title: str
    product_links: list[str] = field(default_factory=list)
    vector_rank: int | None = None
    fts_rank: int | None = None


def compute_chunk_hash(enriched_text: str) -> str:
    """Compute deterministic SHA-256 hash of a chunk's embedded text for vector reuse."""
    return hashlib.sha256((enriched_text or "").encode("utf-8")).hexdigest()


class RAGRepository(Protocol):
    """Storage protocol decoupling RAG services from PostgreSQL for offline tests."""

    async def get_or_create_tenant(self, client_id: str) -> TenantRecord:
        ...

    async def get_tenant(self, client_id: str) -> TenantRecord | None:
        ...

    async def get_tenant_detail(self, client_id: str) -> TenantDetail | None:
        ...

    async def upsert_tenant(
        self,
        client_id: str,
        name: str | None = None,
        allowed_domains: list[str] | None = None,
        widget_config: dict[str, Any] | None = None,
        is_active: bool = True,
        business_info: dict[str, Any] | None = None,
    ) -> TenantDetail:
        ...

    async def update_tenant_settings(
        self,
        client_id: str,
        *,
        name: str | None = None,
        allowed_domains: list[str] | None = None,
        widget_config: dict[str, Any] | None = None,
        is_active: bool | None = None,
        business_info: dict[str, Any] | None = None,
    ) -> TenantDetail | None:
        ...

    async def create_api_key(
        self,
        tenant_id: uuid.UUID,
        key_prefix: str,
        key_hash: str,
        name: str = "default",
    ) -> ApiKeyRecord:
        ...

    async def list_api_keys(self, tenant_id: uuid.UUID) -> list[ApiKeyRecord]:
        ...

    async def revoke_api_key(self, tenant_id: uuid.UUID, key_id: uuid.UUID) -> bool:
        ...

    async def authenticate_api_key(self, key_hash: str) -> AuthenticatedTenant | None:
        ...

    async def get_all_allowed_domains(self) -> list[str]:
        ...

    async def find_active_ingest_job(
        self, tenant_id: uuid.UUID, source_urls: list[str]
    ) -> IngestJobRecord | None:
        ...

    async def create_ingest_job(
        self,
        tenant_id: uuid.UUID,
        source_urls: list[str],
        use_sitemap: bool,
        force_reindex: bool,
        total_urls: int = 0,
    ) -> IngestJobRecord:
        ...

    async def update_ingest_job_progress(
        self,
        job_id: uuid.UUID,
        *,
        status: str | None = None,
        total_urls: int | None = None,
        pages_scraped: int | None = None,
        pages_skipped: int | None = None,
        chunks_indexed: int | None = None,
        error_message: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        ...

    async def get_ingest_job(self, tenant_id: uuid.UUID, job_id: uuid.UUID) -> IngestJobRecord | None:
        ...

    async def list_ingest_jobs(
        self, tenant_id: uuid.UUID, limit: int = 20
    ) -> list[IngestJobRecord]:
        ...

    async def get_document_resume_state(
        self, tenant_id: uuid.UUID
    ) -> dict[str, tuple[str, datetime]]:
        ...

    async def save_batch_pages(
        self,
        tenant_id: uuid.UUID,
        pages: dict[str, ScrapedPage],
        chunks_by_url: dict[str, list[ChunkRecordInput]],
        embedding_model: str,
        embedding_dim: int,
    ) -> int:
        ...

    async def delete_stale_documents(self, tenant_id: uuid.UUID, older_than: datetime) -> int:
        ...

    async def delete_all_documents(self, tenant_id: uuid.UUID) -> int:
        ...

    async def get_or_create_chat_session(
        self,
        tenant_id: uuid.UUID,
        external_session_id: str,
        ttl_hours: int = 24,
    ) -> ChatSessionRecord:
        ...

    async def get_recent_chat_messages(
        self,
        tenant_id: uuid.UUID,
        session_id: uuid.UUID,
        limit: int = 6,
        encryption_key: str = "",
    ) -> list[ChatHistoryTurn]:
        ...

    async def append_chat_turn(
        self,
        tenant_id: uuid.UUID,
        session_id: uuid.UUID,
        user_text: str,
        assistant_text: str,
        sources: list[dict[str, Any]] | None = None,
        product_links: list[str] | None = None,
        encryption_key: str = "",
    ) -> uuid.UUID:
        ...

    async def record_message_feedback(
        self,
        tenant_id: uuid.UUID,
        external_session_id: str,
        message_id: uuid.UUID,
        rating: int,
    ) -> bool:
        ...

    async def search_products(
        self,
        tenant_id: uuid.UUID,
        query: str,
        max_price: float | None = None,
        in_stock_only: bool = False,
        limit: int = 10,
    ) -> list[ProductRecord]:
        ...

    async def get_tenant_business_info(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        ...

    async def create_lead(
        self,
        tenant_id: uuid.UUID,
        session_id: uuid.UUID | None,
        *,
        name: str = "",
        email: str = "",
        phone: str = "",
        inquiry: str = "",
        source_query: str = "",
    ) -> LeadRecord:
        ...

    async def list_leads(
        self,
        tenant_id: uuid.UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> list[LeadRecord]:
        ...

    async def update_lead_status(
        self,
        tenant_id: uuid.UUID,
        lead_id: uuid.UUID,
        status: str,
    ) -> LeadRecord | None:
        ...

    async def get_tenant_analytics(
        self,
        tenant_id: uuid.UUID,
        encryption_key: str = "",
    ) -> TenantAnalytics:
        ...

    async def delete_chat_session(
        self, tenant_id: uuid.UUID, external_session_id: str
    ) -> bool:
        ...

    async def purge_expired_sessions(self) -> int:
        ...

    async def list_tenants(self, limit: int = 50, offset: int = 0) -> list[TenantSummary]:
        ...

    async def delete_tenant_data(self, client_id: str) -> dict[str, int] | None:
        ...

    async def check_health(self) -> tuple[bool, bool]:
        ...

    async def get_tenant_embedding_meta(self, tenant_id: uuid.UUID) -> IndexEmbeddingMeta | None:
        ...

    async def get_document_hashes(self, tenant_id: uuid.UUID) -> dict[str, str]:
        ...

    async def get_embeddings_by_chunk_hashes(
        self, tenant_id: uuid.UUID, chunk_hashes: list[str]
    ) -> dict[str, list[float]]:
        ...

    async def save_incremental_pages(
        self,
        tenant_id: uuid.UUID,
        pages: dict[str, ScrapedPage],
        chunks_by_url: dict[str, list[ChunkRecordInput]],
        embedding_model: str,
        embedding_dim: int,
        source_urls: list[str],
        use_sitemap: bool,
    ) -> int:
        ...

    async def replace_tenant_index(
        self,
        tenant_id: uuid.UUID,
        pages: dict[str, ScrapedPage],
        chunks_by_url: dict[str, list[ChunkRecordInput]],
        embedding_model: str,
        embedding_dim: int,
        source_urls: list[str],
        use_sitemap: bool,
        force_reindex: bool,
    ) -> int:
        ...

    async def record_failed_ingest_job(
        self,
        tenant_id: uuid.UUID,
        source_urls: list[str],
        use_sitemap: bool,
        force_reindex: bool,
        error_message: str,
    ) -> None:
        ...

    async def hybrid_search_candidates(
        self,
        tenant_id: uuid.UUID,
        query_text: str,
        query_vector: list[float],
        limit: int = 40,
    ) -> list[SearchCandidate]:
        ...


def build_hybrid_search_statement(
    tenant_id: uuid.UUID,
    query_text: str,
    query_vector: list[float],
    limit: int = 40,
    branch_limit: int = 30,
) -> Select[Any]:
    """Build a single SQL CTE combining pgvector cosine rank and tsvector FTS rank via RRF."""
    cosine_dist = DocumentChunk.embedding.cosine_distance(query_vector)
    vec_cte = (
        select(
            DocumentChunk.id.label("id"),
            func.row_number().over(order_by=cosine_dist).label("vec_rank"),
        )
        .where(DocumentChunk.tenant_id == tenant_id)
        .order_by(cosine_dist)
        .limit(branch_limit)
        .cte("vec_candidates")
    )

    ts_query = func.websearch_to_tsquery("english", query_text)
    fts_score = func.ts_rank_cd(DocumentChunk.search_vector, ts_query)
    fts_cte = (
        select(
            DocumentChunk.id.label("id"),
            func.row_number().over(order_by=fts_score.desc()).label("fts_rank"),
        )
        .where(
            DocumentChunk.tenant_id == tenant_id,
            DocumentChunk.search_vector.op("@@")(ts_query),
        )
        .order_by(fts_score.desc())
        .limit(branch_limit)
        .cte("fts_candidates")
    )

    rrf_expr = func.coalesce(1.0 / (60.0 + vec_cte.c.vec_rank), 0.0) + func.coalesce(
        1.0 / (60.0 + fts_cte.c.fts_rank), 0.0
    )
    combined_cte = (
        select(
            func.coalesce(vec_cte.c.id, fts_cte.c.id).label("chunk_id"),
            vec_cte.c.vec_rank.label("vec_rank"),
            fts_cte.c.fts_rank.label("fts_rank"),
            rrf_expr.label("rrf_score"),
        )
        .select_from(vec_cte.outerjoin(fts_cte, vec_cte.c.id == fts_cte.c.id, full=True))
        .order_by(rrf_expr.desc())
        .limit(limit)
        .cte("combined")
    )

    return (
        select(
            DocumentChunk.id,
            DocumentChunk.enriched_text,
            DocumentChunk.parent_text,
            Document.source_url,
            DocumentChunk.page_title,
            DocumentChunk.section_title,
            DocumentChunk.product_links,
            combined_cte.c.vec_rank,
            combined_cte.c.fts_rank,
        )
        .select_from(
            combined_cte.join(DocumentChunk, DocumentChunk.id == combined_cte.c.chunk_id).join(
                Document, Document.id == DocumentChunk.document_id
            )
        )
        .order_by(combined_cte.c.rrf_score.desc())
    )


def _extract_product_rows(
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    page: ScrapedPage,
) -> list[Product]:
    """Convert extracted JSON-LD Product entries into ORM Product rows."""
    products: list[Product] = []
    for item in page.json_ld_items:
        if str(item.get("type", "")).lower() != "product":
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        products.append(
            Product(
                tenant_id=tenant_id,
                document_id=document_id,
                name=name[:512],
                sku=str(item.get("sku", ""))[:128],
                price=str(item.get("price", ""))[:64],
                currency=str(item.get("currency", ""))[:16],
                availability=str(item.get("availability", ""))[:128],
                url=str(item.get("url") or page.url),
                description=str(item.get("description", "")),
                raw_json_ld=dict(item),
            )
        )
    return products


class PostgresRAGRepository:
    """Async PostgreSQL + pgvector implementation of RAGRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_or_create_tenant(self, client_id: str) -> TenantRecord:
        slug = validate_client_id(client_id)
        stmt = (
            pg_insert(Tenant)
            .values(slug=slug, name=slug)
            .on_conflict_do_nothing(index_elements=[Tenant.slug])
        )
        await self._session.execute(stmt)
        await self._session.commit()
        tenant = await self.get_tenant(slug)
        if tenant is None:  # pragma: no cover - defensive guard
            raise RuntimeError(f"Failed to provision tenant '{slug}'.")
        return tenant

    async def get_tenant(self, client_id: str) -> TenantRecord | None:
        slug = validate_client_id(client_id)
        row = (
            await self._session.execute(
                select(Tenant.id, Tenant.slug, Tenant.name).where(
                    Tenant.slug == slug, Tenant.is_active.is_(True)
                )
            )
        ).first()
        if row is None:
            return None
        return TenantRecord(id=row.id, slug=row.slug, name=row.name)

    async def get_tenant_detail(self, client_id: str) -> TenantDetail | None:
        slug = validate_client_id(client_id)
        tenant = (
            await self._session.execute(select(Tenant).where(Tenant.slug == slug))
        ).scalar_one_or_none()
        if tenant is None:
            return None
        return TenantDetail(
            id=tenant.id,
            slug=tenant.slug,
            name=tenant.name,
            allowed_domains=list(tenant.allowed_domains or []),
            widget_config=dict(tenant.widget_config or {}),
            is_active=bool(tenant.is_active),
            business_info=dict(tenant.business_info or {}),
            created_at=tenant.created_at,
            updated_at=tenant.updated_at,
        )

    async def upsert_tenant(
        self,
        client_id: str,
        name: str | None = None,
        allowed_domains: list[str] | None = None,
        widget_config: dict[str, Any] | None = None,
        is_active: bool = True,
        business_info: dict[str, Any] | None = None,
    ) -> TenantDetail:
        slug = validate_client_id(client_id)
        existing = (
            await self._session.execute(select(Tenant).where(Tenant.slug == slug))
        ).scalar_one_or_none()
        if existing is None:
            tenant = Tenant(
                slug=slug,
                name=(name or slug)[:255],
                allowed_domains=list(allowed_domains or []),
                widget_config=dict(widget_config or {}),
                business_info=dict(business_info or {}),
                is_active=is_active,
            )
            self._session.add(tenant)
        else:
            if name is not None:
                existing.name = name[:255]
            if allowed_domains is not None:
                existing.allowed_domains = list(allowed_domains)
            if widget_config is not None:
                existing.widget_config = dict(widget_config)
            if business_info is not None:
                existing.business_info = dict(business_info)
            existing.is_active = is_active
            tenant = existing

        await self._session.commit()
        await self._session.refresh(tenant)
        return TenantDetail(
            id=tenant.id,
            slug=tenant.slug,
            name=tenant.name,
            allowed_domains=list(tenant.allowed_domains or []),
            widget_config=dict(tenant.widget_config or {}),
            is_active=bool(tenant.is_active),
            business_info=dict(tenant.business_info or {}),
            created_at=tenant.created_at,
            updated_at=tenant.updated_at,
        )

    async def update_tenant_settings(
        self,
        client_id: str,
        *,
        name: str | None = None,
        allowed_domains: list[str] | None = None,
        widget_config: dict[str, Any] | None = None,
        is_active: bool | None = None,
        business_info: dict[str, Any] | None = None,
    ) -> TenantDetail | None:
        slug = validate_client_id(client_id)
        tenant = (
            await self._session.execute(select(Tenant).where(Tenant.slug == slug))
        ).scalar_one_or_none()
        if tenant is None:
            return None

        if name is not None:
            tenant.name = name[:255]
        if allowed_domains is not None:
            tenant.allowed_domains = list(allowed_domains)
        if widget_config is not None:
            tenant.widget_config = dict(widget_config)
        if business_info is not None:
            tenant.business_info = dict(business_info)
        if is_active is not None:
            tenant.is_active = is_active

        await self._session.commit()
        await self._session.refresh(tenant)
        return TenantDetail(
            id=tenant.id,
            slug=tenant.slug,
            name=tenant.name,
            allowed_domains=list(tenant.allowed_domains or []),
            widget_config=dict(tenant.widget_config or {}),
            is_active=bool(tenant.is_active),
            business_info=dict(tenant.business_info or {}),
            created_at=tenant.created_at,
            updated_at=tenant.updated_at,
        )

    async def create_api_key(
        self,
        tenant_id: uuid.UUID,
        key_prefix: str,
        key_hash: str,
        name: str = "default",
    ) -> ApiKeyRecord:
        record = ApiKey(
            tenant_id=tenant_id,
            key_prefix=key_prefix[:16],
            key_hash=key_hash,
            name=name[:120],
            is_active=True,
        )
        self._session.add(record)
        await self._session.commit()
        await self._session.refresh(record)
        return ApiKeyRecord(
            id=record.id,
            tenant_id=record.tenant_id,
            key_prefix=record.key_prefix,
            name=record.name,
            is_active=bool(record.is_active),
            last_used_at=record.last_used_at,
            created_at=record.created_at,
        )

    async def list_api_keys(self, tenant_id: uuid.UUID) -> list[ApiKeyRecord]:
        rows = (
            await self._session.execute(
                select(ApiKey)
                .where(ApiKey.tenant_id == tenant_id)
                .order_by(ApiKey.created_at.desc())
            )
        ).scalars().all()
        return [
            ApiKeyRecord(
                id=row.id,
                tenant_id=row.tenant_id,
                key_prefix=row.key_prefix,
                name=row.name,
                is_active=bool(row.is_active),
                last_used_at=row.last_used_at,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def revoke_api_key(self, tenant_id: uuid.UUID, key_id: uuid.UUID) -> bool:
        result = await self._session.execute(
            update(ApiKey)
            .where(ApiKey.id == key_id, ApiKey.tenant_id == tenant_id, ApiKey.is_active.is_(True))
            .values(is_active=False)
        )
        await self._session.commit()
        return (result.rowcount or 0) > 0

    async def authenticate_api_key(self, key_hash: str) -> AuthenticatedTenant | None:
        row = (
            await self._session.execute(
                select(
                    ApiKey.id.label("key_id"),
                    ApiKey.key_prefix,
                    Tenant.id.label("tenant_id"),
                    Tenant.slug.label("tenant_slug"),
                )
                .join(Tenant, Tenant.id == ApiKey.tenant_id)
                .where(
                    ApiKey.key_hash == key_hash,
                    ApiKey.is_active.is_(True),
                    Tenant.is_active.is_(True),
                )
            )
        ).first()
        if row is None:
            return None

        await self._session.execute(
            update(ApiKey)
            .where(ApiKey.id == row.key_id)
            .values(last_used_at=datetime.now(timezone.utc))
        )
        await self._session.commit()
        return AuthenticatedTenant(
            tenant_id=row.tenant_id,
            tenant_slug=row.tenant_slug,
            key_id=row.key_id,
            key_prefix=row.key_prefix,
        )

    async def get_all_allowed_domains(self) -> list[str]:
        rows = (
            await self._session.execute(
                select(Tenant.allowed_domains).where(Tenant.is_active.is_(True))
            )
        ).scalars().all()
        domains: list[str] = []
        for entry in rows:
            if isinstance(entry, list):
                domains.extend(str(d) for d in entry if d)
        return domains

    @staticmethod
    def _to_ingest_job_record(row: IngestJob) -> IngestJobRecord:
        return IngestJobRecord(
            id=row.id,
            tenant_id=row.tenant_id,
            source_urls=list(row.source_urls or []),
            use_sitemap=bool(row.use_sitemap),
            force_reindex=bool(row.force_reindex),
            status=row.status,
            total_urls=int(row.total_urls or 0),
            pages_scraped=int(row.pages_scraped or 0),
            pages_skipped=int(row.pages_skipped or 0),
            chunks_indexed=int(row.chunks_indexed or 0),
            error_message=row.error_message,
            started_at=row.started_at,
            completed_at=row.completed_at,
            created_at=row.created_at,
        )

    async def find_active_ingest_job(
        self, tenant_id: uuid.UUID, source_urls: list[str]
    ) -> IngestJobRecord | None:
        rows = (
            await self._session.execute(
                select(IngestJob)
                .where(
                    IngestJob.tenant_id == tenant_id,
                    IngestJob.status.in_(("pending", "running")),
                )
                .order_by(IngestJob.created_at.desc())
            )
        ).scalars().all()
        target = list(source_urls)
        for row in rows:
            if list(row.source_urls or []) == target:
                return self._to_ingest_job_record(row)
        return None

    async def create_ingest_job(
        self,
        tenant_id: uuid.UUID,
        source_urls: list[str],
        use_sitemap: bool,
        force_reindex: bool,
        total_urls: int = 0,
    ) -> IngestJobRecord:
        job = IngestJob(
            tenant_id=tenant_id,
            source_urls=list(source_urls),
            use_sitemap=use_sitemap,
            force_reindex=force_reindex,
            status="pending",
            total_urls=total_urls,
            pages_scraped=0,
            pages_skipped=0,
            chunks_indexed=0,
        )
        self._session.add(job)
        await self._session.commit()
        await self._session.refresh(job)
        return self._to_ingest_job_record(job)

    async def update_ingest_job_progress(
        self,
        job_id: uuid.UUID,
        *,
        status: str | None = None,
        total_urls: int | None = None,
        pages_scraped: int | None = None,
        pages_skipped: int | None = None,
        chunks_indexed: int | None = None,
        error_message: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        values: dict[str, Any] = {}
        if status is not None:
            values["status"] = status
        if total_urls is not None:
            values["total_urls"] = total_urls
        if pages_scraped is not None:
            values["pages_scraped"] = pages_scraped
        if pages_skipped is not None:
            values["pages_skipped"] = pages_skipped
        if chunks_indexed is not None:
            values["chunks_indexed"] = chunks_indexed
        if error_message is not None:
            values["error_message"] = error_message[:2000]
        if started_at is not None:
            values["started_at"] = started_at
        if completed_at is not None:
            values["completed_at"] = completed_at
        if not values:
            return
        await self._session.execute(
            update(IngestJob).where(IngestJob.id == job_id).values(**values)
        )
        await self._session.commit()

    async def get_ingest_job(self, tenant_id: uuid.UUID, job_id: uuid.UUID) -> IngestJobRecord | None:
        row = (
            await self._session.execute(
                select(IngestJob).where(IngestJob.id == job_id, IngestJob.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        return self._to_ingest_job_record(row) if row is not None else None

    async def list_ingest_jobs(
        self, tenant_id: uuid.UUID, limit: int = 20
    ) -> list[IngestJobRecord]:
        rows = (
            await self._session.execute(
                select(IngestJob)
                .where(IngestJob.tenant_id == tenant_id)
                .order_by(IngestJob.created_at.desc())
                .limit(limit)
            )
        ).scalars().all()
        return [self._to_ingest_job_record(row) for row in rows]

    async def get_document_resume_state(
        self, tenant_id: uuid.UUID
    ) -> dict[str, tuple[str, datetime]]:
        rows = (
            await self._session.execute(
                select(Document.source_url, Document.content_hash, Document.updated_at).where(
                    Document.tenant_id == tenant_id
                )
            )
        ).all()
        return {str(r.source_url): (str(r.content_hash), r.updated_at) for r in rows}

    async def save_batch_pages(
        self,
        tenant_id: uuid.UUID,
        pages: dict[str, ScrapedPage],
        chunks_by_url: dict[str, list[ChunkRecordInput]],
        embedding_model: str,
        embedding_dim: int,
    ) -> int:
        if not pages:
            return 0
        now = datetime.now(timezone.utc)
        try:
            stale_urls = list(pages.keys())
            await self._session.execute(
                delete(Document).where(
                    Document.tenant_id == tenant_id,
                    Document.source_url.in_(stale_urls),
                )
            )
            await self._session.flush()

            total_chunks = 0
            for source_url, page in pages.items():
                doc = Document(
                    tenant_id=tenant_id,
                    source_url=source_url,
                    title=page.title[:512],
                    description=page.description,
                    content_hash=page.content_hash,
                    embedding_model=embedding_model,
                    embedding_dim=embedding_dim,
                    created_at=now,
                    updated_at=now,
                )
                self._session.add(doc)
                await self._session.flush()

                page_chunks = chunks_by_url.get(source_url, [])
                for chunk in page_chunks:
                    self._session.add(
                        DocumentChunk(
                            tenant_id=tenant_id,
                            document_id=doc.id,
                            chunk_index=chunk.chunk_index,
                            chunk_hash=chunk.chunk_hash,
                            enriched_text=chunk.enriched_text,
                            parent_text=chunk.parent_text,
                            page_title=chunk.page_title[:300],
                            section_title=chunk.section_title[:300],
                            product_links=list(chunk.product_links),
                            embedding=chunk.embedding,
                        )
                    )
                total_chunks += len(page_chunks)

                for product in _extract_product_rows(tenant_id, doc.id, page):
                    self._session.add(product)

            await self._session.commit()
            return total_chunks
        except Exception:
            await self._session.rollback()
            raise

    async def delete_stale_documents(self, tenant_id: uuid.UUID, older_than: datetime) -> int:
        res = await self._session.execute(
            delete(Document).where(
                Document.tenant_id == tenant_id,
                Document.updated_at < older_than,
            )
        )
        await self._session.commit()
        return int(res.rowcount or 0)

    async def delete_all_documents(self, tenant_id: uuid.UUID) -> int:
        res = await self._session.execute(delete(Document).where(Document.tenant_id == tenant_id))
        await self._session.commit()
        return int(res.rowcount or 0)

    async def get_or_create_chat_session(
        self,
        tenant_id: uuid.UUID,
        external_session_id: str,
        ttl_hours: int = 24,
    ) -> ChatSessionRecord:
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(hours=max(1, ttl_hours))
        existing = (
            await self._session.execute(
                select(ChatSession).where(
                    ChatSession.tenant_id == tenant_id,
                    ChatSession.external_session_id == external_session_id,
                )
            )
        ).scalar_one_or_none()

        if existing is not None:
            if existing.expires_at > now:
                existing.expires_at = expires_at
                await self._session.commit()
                return ChatSessionRecord(
                    id=existing.id,
                    tenant_id=existing.tenant_id,
                    external_session_id=existing.external_session_id,
                    expires_at=existing.expires_at,
                )
            await self._session.delete(existing)
            await self._session.flush()

        session_row = ChatSession(
            tenant_id=tenant_id,
            external_session_id=external_session_id[:128],
            expires_at=expires_at,
        )
        self._session.add(session_row)
        await self._session.commit()
        await self._session.refresh(session_row)
        return ChatSessionRecord(
            id=session_row.id,
            tenant_id=session_row.tenant_id,
            external_session_id=session_row.external_session_id,
            expires_at=session_row.expires_at,
        )

    async def get_recent_chat_messages(
        self,
        tenant_id: uuid.UUID,
        session_id: uuid.UUID,
        limit: int = 6,
        encryption_key: str = "",
    ) -> list[ChatHistoryTurn]:
        rows = (
            await self._session.execute(
                select(ChatMessage.role, ChatMessage.content)
                .where(
                    ChatMessage.tenant_id == tenant_id,
                    ChatMessage.session_id == session_id,
                )
                .order_by(ChatMessage.created_at.desc())
                .limit(max(1, limit))
            )
        ).all()
        turns = [
            ChatHistoryTurn(
                role=str(r.role),
                content=decrypt_message_content(str(r.content), encryption_key),
            )
            for r in reversed(rows)
        ]
        return turns

    async def append_chat_turn(
        self,
        tenant_id: uuid.UUID,
        session_id: uuid.UUID,
        user_text: str,
        assistant_text: str,
        sources: list[dict[str, Any]] | None = None,
        product_links: list[str] | None = None,
        encryption_key: str = "",
    ) -> uuid.UUID:
        now = datetime.now(timezone.utc)
        assistant_id = uuid.uuid4()
        self._session.add(
            ChatMessage(
                tenant_id=tenant_id,
                session_id=session_id,
                role="user",
                content=encrypt_message_content(user_text, encryption_key),
                sources=[],
                product_links=[],
                created_at=now,
            )
        )
        self._session.add(
            ChatMessage(
                id=assistant_id,
                tenant_id=tenant_id,
                session_id=session_id,
                role="assistant",
                content=encrypt_message_content(assistant_text, encryption_key),
                sources=list(sources or []),
                product_links=list(product_links or []),
                created_at=now + timedelta(microseconds=1),
            )
        )
        await self._session.commit()
        return assistant_id

    async def record_message_feedback(
        self,
        tenant_id: uuid.UUID,
        external_session_id: str,
        message_id: uuid.UUID,
        rating: int,
    ) -> bool:
        if rating not in (1, -1):
            raise ValueError("rating must be 1 or -1.")
        session_id = (
            await self._session.execute(
                select(ChatSession.id).where(
                    ChatSession.tenant_id == tenant_id,
                    ChatSession.external_session_id == external_session_id,
                )
            )
        ).scalar_one_or_none()
        if session_id is None:
            return False

        res = await self._session.execute(
            update(ChatMessage)
            .where(
                ChatMessage.id == message_id,
                ChatMessage.tenant_id == tenant_id,
                ChatMessage.session_id == session_id,
                ChatMessage.role == "assistant",
            )
            .values(feedback_score=rating)
        )
        await self._session.commit()
        return int(res.rowcount or 0) > 0

    async def search_products(
        self,
        tenant_id: uuid.UUID,
        query: str,
        max_price: float | None = None,
        in_stock_only: bool = False,
        limit: int = 10,
    ) -> list[ProductRecord]:
        stmt = select(Product).where(Product.tenant_id == tenant_id)
        tokens = [t for t in re.findall(r"[a-zA-Z0-9_-]+", (query or "").strip()) if len(t) >= 2]
        if tokens:
            token_filters = [
                or_(
                    Product.name.ilike(f"%{tok}%"),
                    Product.sku.ilike(f"%{tok}%"),
                    Product.description.ilike(f"%{tok}%"),
                )
                for tok in tokens[:5]
            ]
            stmt = stmt.where(or_(*token_filters))

        rows = (
            await self._session.execute(
                stmt.order_by(Product.updated_at.desc()).limit(max(25, limit * 3))
            )
        ).scalars().all()

        matched: list[ProductRecord] = []
        for row in rows:
            if in_stock_only:
                avail = (row.availability or "").lower()
                if avail and "outofstock" in avail.replace(" ", ""):
                    continue
            if max_price is not None:
                parsed = _parse_numeric_price(row.price)
                if parsed is not None and parsed > max_price:
                    continue
            matched.append(
                ProductRecord(
                    id=row.id,
                    name=row.name,
                    sku=row.sku,
                    price=row.price,
                    currency=row.currency,
                    availability=row.availability,
                    url=row.url,
                    description=row.description,
                )
            )
            if len(matched) >= limit:
                break
        return matched

    async def get_tenant_business_info(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        info = (
            await self._session.execute(
                select(Tenant.business_info).where(Tenant.id == tenant_id)
            )
        ).scalar_one_or_none()
        return dict(info or {})

    async def create_lead(
        self,
        tenant_id: uuid.UUID,
        session_id: uuid.UUID | None,
        *,
        name: str = "",
        email: str = "",
        phone: str = "",
        inquiry: str = "",
        source_query: str = "",
    ) -> LeadRecord:
        lead = Lead(
            tenant_id=tenant_id,
            session_id=session_id,
            name=(name or "")[:255],
            email=(email or "")[:255],
            phone=(phone or "")[:64],
            inquiry=inquiry or "",
            source_query=source_query or "",
            status="new",
        )
        self._session.add(lead)
        await self._session.commit()
        await self._session.refresh(lead)
        return LeadRecord(
            id=lead.id,
            tenant_id=lead.tenant_id,
            session_id=lead.session_id,
            name=lead.name,
            email=lead.email,
            phone=lead.phone,
            inquiry=lead.inquiry,
            source_query=lead.source_query,
            status=lead.status,
            created_at=lead.created_at,
        )

    async def list_leads(
        self,
        tenant_id: uuid.UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> list[LeadRecord]:
        rows = (
            await self._session.execute(
                select(Lead)
                .where(Lead.tenant_id == tenant_id)
                .order_by(Lead.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return [
            LeadRecord(
                id=row.id,
                tenant_id=row.tenant_id,
                session_id=row.session_id,
                name=row.name,
                email=row.email,
                phone=row.phone,
                inquiry=row.inquiry,
                source_query=row.source_query,
                status=row.status,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def update_lead_status(
        self,
        tenant_id: uuid.UUID,
        lead_id: uuid.UUID,
        status: str,
    ) -> LeadRecord | None:
        if status not in ("new", "contacted"):
            raise ValueError("status must be 'new' or 'contacted'.")
        lead = (
            await self._session.execute(
                select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if lead is None:
            return None
        lead.status = status
        await self._session.commit()
        await self._session.refresh(lead)
        return LeadRecord(
            id=lead.id,
            tenant_id=lead.tenant_id,
            session_id=lead.session_id,
            name=lead.name,
            email=lead.email,
            phone=lead.phone,
            inquiry=lead.inquiry,
            source_query=lead.source_query,
            status=lead.status,
            created_at=lead.created_at,
        )

    async def get_tenant_analytics(
        self,
        tenant_id: uuid.UUID,
        encryption_key: str = "",
    ) -> TenantAnalytics:
        total_docs = int(
            (await self._session.execute(select(func.count(Document.id)).where(Document.tenant_id == tenant_id))).scalar()
            or 0
        )
        total_chunks = int(
            (await self._session.execute(select(func.count(DocumentChunk.id)).where(DocumentChunk.tenant_id == tenant_id))).scalar()
            or 0
        )
        total_products = int(
            (await self._session.execute(select(func.count(Product.id)).where(Product.tenant_id == tenant_id))).scalar()
            or 0
        )
        total_sessions = int(
            (await self._session.execute(select(func.count(ChatSession.id)).where(ChatSession.tenant_id == tenant_id))).scalar()
            or 0
        )
        total_messages = int(
            (await self._session.execute(select(func.count(ChatMessage.id)).where(ChatMessage.tenant_id == tenant_id))).scalar()
            or 0
        )
        thumbs_up = int(
            (
                await self._session.execute(
                    select(func.count(ChatMessage.id)).where(
                        ChatMessage.tenant_id == tenant_id, ChatMessage.feedback_score == 1
                    )
                )
            ).scalar()
            or 0
        )
        thumbs_down = int(
            (
                await self._session.execute(
                    select(func.count(ChatMessage.id)).where(
                        ChatMessage.tenant_id == tenant_id, ChatMessage.feedback_score == -1
                    )
                )
            ).scalar()
            or 0
        )
        total_leads = int(
            (await self._session.execute(select(func.count(Lead.id)).where(Lead.tenant_id == tenant_id))).scalar()
            or 0
        )

        msg_rows = (
            await self._session.execute(
                select(
                    ChatMessage.id,
                    ChatMessage.session_id,
                    ChatMessage.role,
                    ChatMessage.content,
                    ChatMessage.feedback_score,
                    ChatMessage.created_at,
                )
                .where(ChatMessage.tenant_id == tenant_id)
                .order_by(ChatMessage.created_at.desc())
                .limit(200)
            )
        ).all()

        last_user_by_session: dict[uuid.UUID, str] = {}
        unanswered: list[UnansweredQuestion] = []
        for r in reversed(msg_rows):
            plain = decrypt_message_content(str(r.content), encryption_key)
            if r.role == "user":
                last_user_by_session[r.session_id] = plain
            elif r.role == "assistant" and _is_unanswered_or_downvoted(plain, r.feedback_score):
                q_text = last_user_by_session.get(r.session_id, "")
                if q_text:
                    unanswered.append(
                        UnansweredQuestion(
                            id=r.id,
                            question=q_text,
                            answer=plain,
                            feedback_score=r.feedback_score,
                            created_at=r.created_at,
                        )
                    )

        unanswered.reverse()
        return TenantAnalytics(
            total_documents=total_docs,
            total_chunks=total_chunks,
            total_products=total_products,
            total_sessions=total_sessions,
            total_messages=total_messages,
            thumbs_up=thumbs_up,
            thumbs_down=thumbs_down,
            total_leads=total_leads,
            unanswered_questions=unanswered[:20],
        )

    async def delete_chat_session(
        self, tenant_id: uuid.UUID, external_session_id: str
    ) -> bool:
        res = await self._session.execute(
            delete(ChatSession).where(
                ChatSession.tenant_id == tenant_id,
                ChatSession.external_session_id == external_session_id,
            )
        )
        await self._session.commit()
        return int(res.rowcount or 0) > 0

    async def purge_expired_sessions(self) -> int:
        now = datetime.now(timezone.utc)
        res = await self._session.execute(
            delete(ChatSession).where(ChatSession.expires_at <= now)
        )
        await self._session.commit()
        return int(res.rowcount or 0)

    async def list_tenants(self, limit: int = 50, offset: int = 0) -> list[TenantSummary]:
        doc_counts = (
            select(Document.tenant_id, func.count(Document.id).label("doc_count"))
            .group_by(Document.tenant_id)
            .subquery()
        )
        chunk_counts = (
            select(DocumentChunk.tenant_id, func.count(DocumentChunk.id).label("chunk_count"))
            .group_by(DocumentChunk.tenant_id)
            .subquery()
        )
        rows = (
            await self._session.execute(
                select(
                    Tenant.id,
                    Tenant.slug,
                    Tenant.name,
                    Tenant.is_active,
                    Tenant.allowed_domains,
                    Tenant.created_at,
                    func.coalesce(doc_counts.c.doc_count, 0).label("doc_count"),
                    func.coalesce(chunk_counts.c.chunk_count, 0).label("chunk_count"),
                )
                .outerjoin(doc_counts, doc_counts.c.tenant_id == Tenant.id)
                .outerjoin(chunk_counts, chunk_counts.c.tenant_id == Tenant.id)
                .order_by(Tenant.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).all()
        return [
            TenantSummary(
                id=r.id,
                client_id=r.slug,
                name=r.name,
                is_active=bool(r.is_active),
                allowed_domains=list(r.allowed_domains or []),
                document_count=int(r.doc_count or 0),
                chunk_count=int(r.chunk_count or 0),
                created_at=r.created_at,
            )
            for r in rows
        ]

    async def delete_tenant_data(self, client_id: str) -> dict[str, int] | None:
        slug = validate_client_id(client_id)
        tenant = (
            await self._session.execute(select(Tenant).where(Tenant.slug == slug))
        ).scalar_one_or_none()
        if tenant is None:
            return None

        docs_res = await self._session.execute(
            delete(Document).where(Document.tenant_id == tenant.id)
        )
        jobs_res = await self._session.execute(
            delete(IngestJob).where(IngestJob.tenant_id == tenant.id)
        )
        sess_res = await self._session.execute(
            delete(ChatSession).where(ChatSession.tenant_id == tenant.id)
        )
        leads_res = await self._session.execute(
            delete(Lead).where(Lead.tenant_id == tenant.id)
        )
        await self._session.commit()
        return {
            "documents_deleted": int(docs_res.rowcount or 0),
            "ingest_jobs_deleted": int(jobs_res.rowcount or 0),
            "chat_sessions_deleted": int(sess_res.rowcount or 0),
            "leads_deleted": int(leads_res.rowcount or 0),
        }

    async def check_health(self) -> tuple[bool, bool]:
        try:
            await self._session.execute(text("SELECT 1"))
            ext_row = (
                await self._session.execute(
                    text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                )
            ).first()
            return True, ext_row is not None
        except Exception:
            return False, False

    async def get_tenant_embedding_meta(self, tenant_id: uuid.UUID) -> IndexEmbeddingMeta | None:
        row = (
            await self._session.execute(
                select(Document.embedding_model, Document.embedding_dim)
                .where(Document.tenant_id == tenant_id)
                .limit(1)
            )
        ).first()
        if row is None:
            return None
        return IndexEmbeddingMeta(
            embedding_model=row.embedding_model,
            embedding_dim=int(row.embedding_dim),
        )

    async def get_document_hashes(self, tenant_id: uuid.UUID) -> dict[str, str]:
        rows = (
            await self._session.execute(
                select(Document.source_url, Document.content_hash).where(
                    Document.tenant_id == tenant_id
                )
            )
        ).all()
        return {str(row.source_url): str(row.content_hash) for row in rows}

    async def get_embeddings_by_chunk_hashes(
        self, tenant_id: uuid.UUID, chunk_hashes: list[str]
    ) -> dict[str, list[float]]:
        unique_hashes = list({h for h in chunk_hashes if h})
        if not unique_hashes:
            return {}
        rows = (
            await self._session.execute(
                select(DocumentChunk.chunk_hash, DocumentChunk.embedding)
                .where(
                    DocumentChunk.tenant_id == tenant_id,
                    DocumentChunk.chunk_hash.in_(unique_hashes),
                )
                .distinct(DocumentChunk.chunk_hash)
            )
        ).all()
        return {str(row.chunk_hash): [float(x) for x in row.embedding] for row in rows}

    async def _persist_pages(
        self,
        tenant_id: uuid.UUID,
        pages: dict[str, ScrapedPage],
        chunks_by_url: dict[str, list[ChunkRecordInput]],
        embedding_model: str,
        embedding_dim: int,
    ) -> int:
        total_chunks = 0
        for source_url, page in pages.items():
            doc = Document(
                tenant_id=tenant_id,
                source_url=source_url,
                title=page.title[:512],
                description=page.description,
                content_hash=page.content_hash,
                embedding_model=embedding_model,
                embedding_dim=embedding_dim,
            )
            self._session.add(doc)
            await self._session.flush()

            page_chunks = chunks_by_url.get(source_url, [])
            for chunk in page_chunks:
                self._session.add(
                    DocumentChunk(
                        tenant_id=tenant_id,
                        document_id=doc.id,
                        chunk_index=chunk.chunk_index,
                        chunk_hash=chunk.chunk_hash,
                        enriched_text=chunk.enriched_text,
                        parent_text=chunk.parent_text,
                        page_title=chunk.page_title[:300],
                        section_title=chunk.section_title[:300],
                        product_links=list(chunk.product_links),
                        embedding=chunk.embedding,
                    )
                )
            total_chunks += len(page_chunks)

            for product in _extract_product_rows(tenant_id, doc.id, page):
                self._session.add(product)

        return total_chunks

    async def save_incremental_pages(
        self,
        tenant_id: uuid.UUID,
        pages: dict[str, ScrapedPage],
        chunks_by_url: dict[str, list[ChunkRecordInput]],
        embedding_model: str,
        embedding_dim: int,
        source_urls: list[str],
        use_sitemap: bool,
    ) -> int:
        now = datetime.now(timezone.utc)
        try:
            stale_urls = list(pages.keys())
            if stale_urls:
                await self._session.execute(
                    delete(Document).where(
                        Document.tenant_id == tenant_id,
                        Document.source_url.in_(stale_urls),
                    )
                )
                await self._session.flush()

            total_chunks = await self._persist_pages(
                tenant_id=tenant_id,
                pages=pages,
                chunks_by_url=chunks_by_url,
                embedding_model=embedding_model,
                embedding_dim=embedding_dim,
            )

            self._session.add(
                IngestJob(
                    tenant_id=tenant_id,
                    source_urls=source_urls,
                    use_sitemap=use_sitemap,
                    force_reindex=False,
                    status="completed",
                    pages_scraped=len(pages),
                    chunks_indexed=total_chunks,
                    started_at=now,
                    completed_at=datetime.now(timezone.utc),
                )
            )
            await self._session.commit()
            return total_chunks
        except Exception:
            await self._session.rollback()
            raise

    async def replace_tenant_index(
        self,
        tenant_id: uuid.UUID,
        pages: dict[str, ScrapedPage],
        chunks_by_url: dict[str, list[ChunkRecordInput]],
        embedding_model: str,
        embedding_dim: int,
        source_urls: list[str],
        use_sitemap: bool,
        force_reindex: bool,
    ) -> int:
        now = datetime.now(timezone.utc)
        try:
            await self._session.execute(delete(Document).where(Document.tenant_id == tenant_id))
            await self._session.flush()

            total_chunks = await self._persist_pages(
                tenant_id=tenant_id,
                pages=pages,
                chunks_by_url=chunks_by_url,
                embedding_model=embedding_model,
                embedding_dim=embedding_dim,
            )

            self._session.add(
                IngestJob(
                    tenant_id=tenant_id,
                    source_urls=source_urls,
                    use_sitemap=use_sitemap,
                    force_reindex=force_reindex,
                    status="completed",
                    pages_scraped=len(pages),
                    chunks_indexed=total_chunks,
                    started_at=now,
                    completed_at=datetime.now(timezone.utc),
                )
            )
            await self._session.commit()
            return total_chunks
        except Exception:
            await self._session.rollback()
            raise

    async def record_failed_ingest_job(
        self,
        tenant_id: uuid.UUID,
        source_urls: list[str],
        use_sitemap: bool,
        force_reindex: bool,
        error_message: str,
    ) -> None:
        now = datetime.now(timezone.utc)
        try:
            self._session.add(
                IngestJob(
                    tenant_id=tenant_id,
                    source_urls=source_urls,
                    use_sitemap=use_sitemap,
                    force_reindex=force_reindex,
                    status="failed",
                    pages_scraped=0,
                    chunks_indexed=0,
                    error_message=error_message[:2000],
                    started_at=now,
                    completed_at=datetime.now(timezone.utc),
                )
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            logger.warning("Failed to persist failed IngestJob record.", exc_info=True)

    async def hybrid_search_candidates(
        self,
        tenant_id: uuid.UUID,
        query_text: str,
        query_vector: list[float],
        limit: int = 40,
    ) -> list[SearchCandidate]:
        # Enable iterative HNSW scan on pgvector >= 0.8 when available so small tenants don't under-fetch
        try:
            async with self._session.begin_nested():
                await self._session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        except Exception:
            pass

        stmt = build_hybrid_search_statement(
            tenant_id=tenant_id,
            query_text=query_text,
            query_vector=query_vector,
            limit=limit,
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            SearchCandidate(
                id=str(row.id),
                enriched_text=str(row.enriched_text),
                parent_text=str(row.parent_text),
                source_url=str(row.source_url),
                page_title=str(row.page_title or ""),
                section_title=str(row.section_title or ""),
                product_links=list(row.product_links or []),
                vector_rank=int(row.vec_rank) if row.vec_rank is not None else None,
                fts_rank=int(row.fts_rank) if row.fts_rank is not None else None,
            )
            for row in rows
        ]


async def get_rag_repository(
    session: AsyncSession = Depends(get_db_session),
) -> PostgresRAGRepository:
    """FastAPI dependency returning a request-scoped PostgresRAGRepository."""
    return PostgresRAGRepository(session)
