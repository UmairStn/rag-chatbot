"""Shared offline test fakes for RAG repository and LLM provider."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
import re
from typing import Any
import uuid

from core.crypto import decrypt_message_content, encrypt_message_content
from core.validation import validate_client_id
from repositories.rag_repository import (
    ApiKeyRecord,
    AuthenticatedTenant,
    ChatHistoryTurn,
    ChatSessionRecord,
    ChunkRecordInput,
    IndexEmbeddingMeta,
    IngestJobRecord,
    LeadRecord,
    ProductRecord,
    RAGRepository,
    SearchCandidate,
    TenantAnalytics,
    TenantDetail,
    TenantRecord,
    TenantSummary,
    UnansweredQuestion,
    _is_unanswered_or_downvoted,
    _parse_numeric_price,
)
from services.scraper import ScrapedPage


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class InMemoryRAGRepository:
    """In-memory RAGRepository fake for offline pytest tests without PostgreSQL."""

    def __init__(self) -> None:
        self.tenants_by_slug: dict[str, TenantRecord] = {}
        self.tenant_details: dict[str, TenantDetail] = {}
        self.api_keys: dict[uuid.UUID, dict[str, Any]] = {}
        self.documents: dict[tuple[uuid.UUID, str], dict] = {}
        self.chunks: list[dict] = []
        self.products: list[dict] = []
        self.ingest_jobs: list[dict] = []
        self.chat_sessions: dict[tuple[uuid.UUID, str], dict[str, Any]] = {}
        self.chat_messages: list[dict[str, Any]] = []
        self.leads: list[dict[str, Any]] = []
        self.healthy: tuple[bool, bool] = (True, True)

    async def get_or_create_tenant(self, client_id: str) -> TenantRecord:
        slug = validate_client_id(client_id)
        if slug not in self.tenants_by_slug:
            now = datetime.now(timezone.utc)
            tid = uuid.uuid4()
            self.tenants_by_slug[slug] = TenantRecord(id=tid, slug=slug, name=slug)
            self.tenant_details[slug] = TenantDetail(
                id=tid,
                slug=slug,
                name=slug,
                allowed_domains=[],
                widget_config={},
                is_active=True,
                created_at=now,
                updated_at=now,
            )
        return self.tenants_by_slug[slug]

    async def get_tenant(self, client_id: str) -> TenantRecord | None:
        slug = validate_client_id(client_id)
        detail = self.tenant_details.get(slug)
        if detail is None or not detail.is_active:
            return None
        return self.tenants_by_slug.get(slug)

    async def get_tenant_detail(self, client_id: str) -> TenantDetail | None:
        slug = validate_client_id(client_id)
        return self.tenant_details.get(slug)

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
        now = datetime.now(timezone.utc)
        existing = self.tenant_details.get(slug)
        if existing is None:
            tid = uuid.uuid4()
            detail = TenantDetail(
                id=tid,
                slug=slug,
                name=name or slug,
                allowed_domains=list(allowed_domains or []),
                widget_config=dict(widget_config or {}),
                is_active=is_active,
                business_info=dict(business_info or {}),
                created_at=now,
                updated_at=now,
            )
        else:
            detail = TenantDetail(
                id=existing.id,
                slug=slug,
                name=name if name is not None else existing.name,
                allowed_domains=(
                    list(allowed_domains)
                    if allowed_domains is not None
                    else list(existing.allowed_domains)
                ),
                widget_config=(
                    dict(widget_config)
                    if widget_config is not None
                    else dict(existing.widget_config)
                ),
                is_active=is_active,
                business_info=(
                    dict(business_info)
                    if business_info is not None
                    else dict(existing.business_info)
                ),
                created_at=existing.created_at,
                updated_at=now,
            )
        self.tenant_details[slug] = detail
        self.tenants_by_slug[slug] = TenantRecord(id=detail.id, slug=slug, name=detail.name)
        return detail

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
        existing = self.tenant_details.get(slug)
        if existing is None:
            return None
        return await self.upsert_tenant(
            client_id=slug,
            name=name if name is not None else existing.name,
            allowed_domains=(
                allowed_domains if allowed_domains is not None else existing.allowed_domains
            ),
            widget_config=(
                widget_config if widget_config is not None else existing.widget_config
            ),
            is_active=is_active if is_active is not None else existing.is_active,
            business_info=(
                business_info if business_info is not None else existing.business_info
            ),
        )

    async def create_api_key(
        self,
        tenant_id: uuid.UUID,
        key_prefix: str,
        key_hash: str,
        name: str = "default",
    ) -> ApiKeyRecord:
        now = datetime.now(timezone.utc)
        key_id = uuid.uuid4()
        entry = {
            "id": key_id,
            "tenant_id": tenant_id,
            "key_prefix": key_prefix,
            "key_hash": key_hash,
            "name": name,
            "is_active": True,
            "last_used_at": None,
            "created_at": now,
        }
        self.api_keys[key_id] = entry
        return ApiKeyRecord(
            id=key_id,
            tenant_id=tenant_id,
            key_prefix=key_prefix,
            name=name,
            is_active=True,
            last_used_at=None,
            created_at=now,
        )

    async def list_api_keys(self, tenant_id: uuid.UUID) -> list[ApiKeyRecord]:
        rows = [
            ApiKeyRecord(
                id=k["id"],
                tenant_id=k["tenant_id"],
                key_prefix=k["key_prefix"],
                name=k["name"],
                is_active=k["is_active"],
                last_used_at=k["last_used_at"],
                created_at=k["created_at"],
            )
            for k in self.api_keys.values()
            if k["tenant_id"] == tenant_id
        ]
        rows.sort(key=lambda r: r.created_at, reverse=True)
        return rows

    async def revoke_api_key(self, tenant_id: uuid.UUID, key_id: uuid.UUID) -> bool:
        entry = self.api_keys.get(key_id)
        if entry is None or entry["tenant_id"] != tenant_id or not entry["is_active"]:
            return False
        entry["is_active"] = False
        return True

    async def authenticate_api_key(self, key_hash: str) -> AuthenticatedTenant | None:
        for entry in self.api_keys.values():
            if entry["key_hash"] == key_hash and entry["is_active"]:
                for detail in self.tenant_details.values():
                    if detail.id == entry["tenant_id"] and detail.is_active:
                        entry["last_used_at"] = datetime.now(timezone.utc)
                        return AuthenticatedTenant(
                            tenant_id=detail.id,
                            tenant_slug=detail.slug,
                            key_id=entry["id"],
                            key_prefix=entry["key_prefix"],
                        )
        return None

    async def get_all_allowed_domains(self) -> list[str]:
        domains: list[str] = []
        for detail in self.tenant_details.values():
            if detail.is_active:
                domains.extend(detail.allowed_domains)
        return domains

    async def get_tenant_embedding_meta(self, tenant_id: uuid.UUID) -> IndexEmbeddingMeta | None:
        for (tid, _), doc in self.documents.items():
            if tid == tenant_id:
                return IndexEmbeddingMeta(
                    embedding_model=doc["embedding_model"],
                    embedding_dim=doc["embedding_dim"],
                )
        return None

    async def get_document_hashes(self, tenant_id: uuid.UUID) -> dict[str, str]:
        return {
            url: doc["content_hash"]
            for (tid, url), doc in self.documents.items()
            if tid == tenant_id
        }

    async def get_embeddings_by_chunk_hashes(
        self, tenant_id: uuid.UUID, chunk_hashes: list[str]
    ) -> dict[str, list[float]]:
        wanted = set(chunk_hashes)
        found: dict[str, list[float]] = {}
        for chunk in self.chunks:
            if chunk["tenant_id"] == tenant_id and chunk["chunk_hash"] in wanted:
                found[chunk["chunk_hash"]] = list(chunk["embedding"])
        return found

    def _store_pages(
        self,
        tenant_id: uuid.UUID,
        pages: dict[str, ScrapedPage],
        chunks_by_url: dict[str, list[ChunkRecordInput]],
        embedding_model: str,
        embedding_dim: int,
    ) -> int:
        total_chunks = 0
        for source_url, page in pages.items():
            doc_id = uuid.uuid4()
            now = datetime.now(timezone.utc)
            self.documents[(tenant_id, source_url)] = {
                "id": doc_id,
                "content_hash": page.content_hash,
                "embedding_model": embedding_model,
                "embedding_dim": embedding_dim,
                "updated_at": now,
            }
            for chunk in chunks_by_url.get(source_url, []):
                self.chunks.append(
                    {
                        "id": str(uuid.uuid4()),
                        "tenant_id": tenant_id,
                        "document_id": doc_id,
                        "chunk_index": chunk.chunk_index,
                        "chunk_hash": chunk.chunk_hash,
                        "enriched_text": chunk.enriched_text,
                        "parent_text": chunk.parent_text,
                        "source_url": chunk.source_url,
                        "page_title": chunk.page_title,
                        "section_title": chunk.section_title,
                        "product_links": list(chunk.product_links),
                        "embedding": list(chunk.embedding),
                    }
                )
                total_chunks += 1
            for item in page.json_ld_items:
                if str(item.get("type", "")).lower() == "product" and item.get("name"):
                    self.products.append(
                        {
                            "id": uuid.uuid4(),
                            "tenant_id": tenant_id,
                            "document_id": doc_id,
                            **item,
                        }
                    )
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
        stale_urls = set(pages.keys())
        for url in stale_urls:
            self.documents.pop((tenant_id, url), None)
        self.chunks = [
            c
            for c in self.chunks
            if not (c["tenant_id"] == tenant_id and c["source_url"] in stale_urls)
        ]
        self.products = [
            p
            for p in self.products
            if not (p["tenant_id"] == tenant_id and p.get("url") in stale_urls)
        ]
        total = self._store_pages(tenant_id, pages, chunks_by_url, embedding_model, embedding_dim)
        self.ingest_jobs.append(
            {
                "tenant_id": tenant_id,
                "status": "completed",
                "chunks_indexed": total,
                "source_urls": source_urls,
                "use_sitemap": use_sitemap,
                "force_reindex": False,
            }
        )
        return total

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
        self.documents = {
            k: v for k, v in self.documents.items() if k[0] != tenant_id
        }
        self.chunks = [c for c in self.chunks if c["tenant_id"] != tenant_id]
        self.products = [p for p in self.products if p["tenant_id"] != tenant_id]
        total = self._store_pages(tenant_id, pages, chunks_by_url, embedding_model, embedding_dim)
        self.ingest_jobs.append(
            {
                "tenant_id": tenant_id,
                "status": "completed",
                "chunks_indexed": total,
                "source_urls": source_urls,
                "use_sitemap": use_sitemap,
                "force_reindex": force_reindex,
            }
        )
        return total

    async def record_failed_ingest_job(
        self,
        tenant_id: uuid.UUID,
        source_urls: list[str],
        use_sitemap: bool,
        force_reindex: bool,
        error_message: str,
    ) -> None:
        self.ingest_jobs.append(
            {
                "tenant_id": tenant_id,
                "status": "failed",
                "chunks_indexed": 0,
                "source_urls": source_urls,
                "use_sitemap": use_sitemap,
                "force_reindex": force_reindex,
                "error_message": error_message,
            }
        )

    async def hybrid_search_candidates(
        self,
        tenant_id: uuid.UUID,
        query_text: str,
        query_vector: list[float],
        limit: int = 40,
    ) -> list[SearchCandidate]:
        tenant_chunks = [c for c in self.chunks if c["tenant_id"] == tenant_id]
        if not tenant_chunks:
            return []

        vec_ranked = sorted(
            tenant_chunks,
            key=lambda c: _cosine_similarity(query_vector, c["embedding"]),
            reverse=True,
        )
        vec_rank_map = {c["id"]: rank for rank, c in enumerate(vec_ranked[:30], start=1)}

        query_terms = set(re.findall(r"[a-z0-9]+", query_text.lower()))
        fts_scored = []
        for c in tenant_chunks:
            doc_terms = set(re.findall(r"[a-z0-9]+", c["enriched_text"].lower()))
            overlap = len(query_terms & doc_terms)
            if overlap > 0:
                fts_scored.append((c["id"], overlap))
        fts_scored.sort(key=lambda item: item[1], reverse=True)
        fts_rank_map = {cid: rank for rank, (cid, _) in enumerate(fts_scored[:30], start=1)}

        candidate_ids = set(vec_rank_map.keys()) | set(fts_rank_map.keys())
        by_id = {c["id"]: c for c in tenant_chunks}

        scored = []
        for cid in candidate_ids:
            vr = vec_rank_map.get(cid)
            fr = fts_rank_map.get(cid)
            rrf = (1.0 / (60.0 + vr) if vr else 0.0) + (1.0 / (60.0 + fr) if fr else 0.0)
            scored.append((cid, rrf, vr, fr))
        scored.sort(key=lambda item: item[1], reverse=True)

        results: list[SearchCandidate] = []
        for cid, _, vr, fr in scored[:limit]:
            c = by_id[cid]
            results.append(
                SearchCandidate(
                    id=cid,
                    enriched_text=c["enriched_text"],
                    parent_text=c["parent_text"],
                    source_url=c["source_url"],
                    page_title=c["page_title"],
                    section_title=c["section_title"],
                    product_links=list(c["product_links"]),
                    vector_rank=vr,
                    fts_rank=fr,
                )
            )
        return results

    @staticmethod
    def _job_dict_to_record(job: dict[str, Any]) -> IngestJobRecord:
        return IngestJobRecord(
            id=job["id"],
            tenant_id=job["tenant_id"],
            source_urls=list(job["source_urls"]),
            use_sitemap=bool(job["use_sitemap"]),
            force_reindex=bool(job["force_reindex"]),
            status=job["status"],
            total_urls=int(job.get("total_urls", 0)),
            pages_scraped=int(job.get("pages_scraped", 0)),
            pages_skipped=int(job.get("pages_skipped", 0)),
            chunks_indexed=int(job.get("chunks_indexed", 0)),
            error_message=job.get("error_message"),
            started_at=job.get("started_at"),
            completed_at=job.get("completed_at"),
            created_at=job["created_at"],
        )

    async def find_active_ingest_job(
        self, tenant_id: uuid.UUID, source_urls: list[str]
    ) -> IngestJobRecord | None:
        target = list(source_urls)
        for job in reversed(self.ingest_jobs):
            if (
                isinstance(job.get("id"), uuid.UUID)
                and job["tenant_id"] == tenant_id
                and job["status"] in ("pending", "running")
                and list(job.get("source_urls", [])) == target
            ):
                return self._job_dict_to_record(job)
        return None

    async def create_ingest_job(
        self,
        tenant_id: uuid.UUID,
        source_urls: list[str],
        use_sitemap: bool,
        force_reindex: bool,
        total_urls: int = 0,
    ) -> IngestJobRecord:
        now = datetime.now(timezone.utc)
        job = {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "source_urls": list(source_urls),
            "use_sitemap": use_sitemap,
            "force_reindex": force_reindex,
            "status": "pending",
            "total_urls": total_urls,
            "pages_scraped": 0,
            "pages_skipped": 0,
            "chunks_indexed": 0,
            "error_message": None,
            "started_at": None,
            "completed_at": None,
            "created_at": now,
        }
        self.ingest_jobs.append(job)
        return self._job_dict_to_record(job)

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
        for job in self.ingest_jobs:
            if job.get("id") == job_id:
                if status is not None:
                    job["status"] = status
                if total_urls is not None:
                    job["total_urls"] = total_urls
                if pages_scraped is not None:
                    job["pages_scraped"] = pages_scraped
                if pages_skipped is not None:
                    job["pages_skipped"] = pages_skipped
                if chunks_indexed is not None:
                    job["chunks_indexed"] = chunks_indexed
                if error_message is not None:
                    job["error_message"] = error_message
                if started_at is not None:
                    job["started_at"] = started_at
                if completed_at is not None:
                    job["completed_at"] = completed_at
                return

    async def get_ingest_job(self, tenant_id: uuid.UUID, job_id: uuid.UUID) -> IngestJobRecord | None:
        for job in self.ingest_jobs:
            if job.get("id") == job_id and job.get("tenant_id") == tenant_id:
                return self._job_dict_to_record(job)
        return None

    async def list_ingest_jobs(
        self, tenant_id: uuid.UUID, limit: int = 20
    ) -> list[IngestJobRecord]:
        items = [
            self._job_dict_to_record(job)
            for job in self.ingest_jobs
            if isinstance(job.get("id"), uuid.UUID) and job["tenant_id"] == tenant_id
        ]
        items.sort(key=lambda j: j.created_at, reverse=True)
        return items[:limit]

    async def get_document_resume_state(
        self, tenant_id: uuid.UUID
    ) -> dict[str, tuple[str, datetime]]:
        return {
            url: (
                str(doc["content_hash"]),
                doc.get("updated_at") or datetime.now(timezone.utc),
            )
            for (tid, url), doc in self.documents.items()
            if tid == tenant_id
        }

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
        stale_urls = set(pages.keys())
        for url in stale_urls:
            self.documents.pop((tenant_id, url), None)
        self.chunks = [
            c
            for c in self.chunks
            if not (c["tenant_id"] == tenant_id and c["source_url"] in stale_urls)
        ]
        self.products = [
            p
            for p in self.products
            if not (p["tenant_id"] == tenant_id and p.get("url") in stale_urls)
        ]
        return self._store_pages(tenant_id, pages, chunks_by_url, embedding_model, embedding_dim)

    async def delete_stale_documents(self, tenant_id: uuid.UUID, older_than: datetime) -> int:
        stale_urls = {
            url
            for (tid, url), doc in self.documents.items()
            if tid == tenant_id and (doc.get("updated_at") or older_than) < older_than
        }
        for url in stale_urls:
            self.documents.pop((tenant_id, url), None)
        self.chunks = [
            c
            for c in self.chunks
            if not (c["tenant_id"] == tenant_id and c["source_url"] in stale_urls)
        ]
        return len(stale_urls)

    async def delete_all_documents(self, tenant_id: uuid.UUID) -> int:
        count = sum(1 for (tid, _) in self.documents.keys() if tid == tenant_id)
        self.documents = {k: v for k, v in self.documents.items() if k[0] != tenant_id}
        self.chunks = [c for c in self.chunks if c["tenant_id"] != tenant_id]
        self.products = [p for p in self.products if p["tenant_id"] != tenant_id]
        return count

    async def get_or_create_chat_session(
        self,
        tenant_id: uuid.UUID,
        external_session_id: str,
        ttl_hours: int = 24,
    ) -> ChatSessionRecord:
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(hours=max(1, ttl_hours))
        key = (tenant_id, external_session_id)
        existing = self.chat_sessions.get(key)
        if existing is not None:
            if existing["expires_at"] > now:
                existing["expires_at"] = expires_at
                return ChatSessionRecord(
                    id=existing["id"],
                    tenant_id=tenant_id,
                    external_session_id=external_session_id,
                    expires_at=expires_at,
                )
            expired_id = existing["id"]
            self.chat_sessions.pop(key, None)
            self.chat_messages = [m for m in self.chat_messages if m["session_id"] != expired_id]

        sid = uuid.uuid4()
        self.chat_sessions[key] = {
            "id": sid,
            "tenant_id": tenant_id,
            "external_session_id": external_session_id,
            "expires_at": expires_at,
        }
        return ChatSessionRecord(
            id=sid,
            tenant_id=tenant_id,
            external_session_id=external_session_id,
            expires_at=expires_at,
        )

    async def get_recent_chat_messages(
        self,
        tenant_id: uuid.UUID,
        session_id: uuid.UUID,
        limit: int = 6,
        encryption_key: str = "",
    ) -> list[ChatHistoryTurn]:
        msgs = [
            m
            for m in self.chat_messages
            if m["tenant_id"] == tenant_id and m["session_id"] == session_id
        ]
        recent = msgs[-max(1, limit) :]
        return [
            ChatHistoryTurn(
                role=m["role"],
                content=decrypt_message_content(m["content"], encryption_key),
            )
            for m in recent
        ]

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
        assistant_id = uuid.uuid4()
        self.chat_messages.append(
            {
                "id": uuid.uuid4(),
                "tenant_id": tenant_id,
                "session_id": session_id,
                "role": "user",
                "content": encrypt_message_content(user_text, encryption_key),
                "sources": [],
                "product_links": [],
                "feedback_score": None,
            }
        )
        self.chat_messages.append(
            {
                "id": assistant_id,
                "tenant_id": tenant_id,
                "session_id": session_id,
                "role": "assistant",
                "content": encrypt_message_content(assistant_text, encryption_key),
                "sources": list(sources or []),
                "product_links": list(product_links or []),
                "feedback_score": None,
            }
        )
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
        sess = self.chat_sessions.get((tenant_id, external_session_id))
        if sess is None:
            return False
        for msg in self.chat_messages:
            if (
                msg.get("id") == message_id
                and msg["tenant_id"] == tenant_id
                and msg["session_id"] == sess["id"]
                and msg["role"] == "assistant"
            ):
                msg["feedback_score"] = rating
                return True
        return False

    async def search_products(
        self,
        tenant_id: uuid.UUID,
        query: str,
        max_price: float | None = None,
        in_stock_only: bool = False,
        limit: int = 10,
    ) -> list[ProductRecord]:
        tokens = [t.lower() for t in re.findall(r"[a-zA-Z0-9_-]+", query or "") if len(t) >= 2]
        results: list[ProductRecord] = []
        for p in self.products:
            if p["tenant_id"] != tenant_id:
                continue
            hay = f"{p.get('name', '')} {p.get('sku', '')} {p.get('description', '')}".lower()
            if tokens and not any(tok in hay for tok in tokens):
                continue
            if in_stock_only:
                avail = str(p.get("availability", "")).lower().replace(" ", "")
                if avail and "outofstock" in avail:
                    continue
            if max_price is not None:
                parsed = _parse_numeric_price(str(p.get("price", "")))
                if parsed is not None and parsed > max_price:
                    continue
            results.append(
                ProductRecord(
                    id=p.get("id") or uuid.uuid4(),
                    name=str(p.get("name", "")),
                    sku=str(p.get("sku", "")),
                    price=str(p.get("price", "")),
                    currency=str(p.get("currency", "")),
                    availability=str(p.get("availability", "")),
                    url=str(p.get("url", "")),
                    description=str(p.get("description", "")),
                )
            )
            if len(results) >= limit:
                break
        return results

    async def get_tenant_business_info(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        for detail in self.tenant_details.values():
            if detail.id == tenant_id:
                return dict(detail.business_info or {})
        return {}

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
        now = datetime.now(timezone.utc)
        row = {
            "id": uuid.uuid4(),
            "tenant_id": tenant_id,
            "session_id": session_id,
            "name": name,
            "email": email,
            "phone": phone,
            "inquiry": inquiry,
            "source_query": source_query,
            "status": "new",
            "created_at": now,
        }
        self.leads.append(row)
        return LeadRecord(**row)

    async def list_leads(
        self,
        tenant_id: uuid.UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> list[LeadRecord]:
        items = [LeadRecord(**r) for r in self.leads if r["tenant_id"] == tenant_id]
        items.sort(key=lambda r: r.created_at, reverse=True)
        return items[offset : offset + limit]

    async def update_lead_status(
        self,
        tenant_id: uuid.UUID,
        lead_id: uuid.UUID,
        status: str,
    ) -> LeadRecord | None:
        if status not in ("new", "contacted"):
            raise ValueError("status must be 'new' or 'contacted'.")
        for row in self.leads:
            if row["id"] == lead_id and row["tenant_id"] == tenant_id:
                row["status"] = status
                return LeadRecord(**row)
        return None

    async def get_tenant_analytics(
        self,
        tenant_id: uuid.UUID,
        encryption_key: str = "",
    ) -> TenantAnalytics:
        t_docs = sum(1 for (tid, _) in self.documents.keys() if tid == tenant_id)
        t_chunks = sum(1 for c in self.chunks if c["tenant_id"] == tenant_id)
        t_products = sum(1 for p in self.products if p["tenant_id"] == tenant_id)
        t_sessions = sum(1 for (tid, _) in self.chat_sessions.keys() if tid == tenant_id)
        t_msgs = [m for m in self.chat_messages if m["tenant_id"] == tenant_id]
        thumbs_up = sum(1 for m in t_msgs if m.get("feedback_score") == 1)
        thumbs_down = sum(1 for m in t_msgs if m.get("feedback_score") == -1)
        t_leads = sum(1 for l in self.leads if l["tenant_id"] == tenant_id)

        last_user_by_sess: dict[uuid.UUID, str] = {}
        unanswered: list[UnansweredQuestion] = []
        for m in t_msgs:
            plain = decrypt_message_content(str(m["content"]), encryption_key)
            if m["role"] == "user":
                last_user_by_sess[m["session_id"]] = plain
            elif m["role"] == "assistant" and _is_unanswered_or_downvoted(
                plain, m.get("feedback_score")
            ):
                q_text = last_user_by_sess.get(m["session_id"], "")
                if q_text:
                    unanswered.append(
                        UnansweredQuestion(
                            id=m["id"],
                            question=q_text,
                            answer=plain,
                            feedback_score=m.get("feedback_score"),
                            created_at=datetime.now(timezone.utc),
                        )
                    )
        unanswered.reverse()
        return TenantAnalytics(
            total_documents=t_docs,
            total_chunks=t_chunks,
            total_products=t_products,
            total_sessions=t_sessions,
            total_messages=len(t_msgs),
            thumbs_up=thumbs_up,
            thumbs_down=thumbs_down,
            total_leads=t_leads,
            unanswered_questions=unanswered[:20],
        )

    async def delete_chat_session(
        self, tenant_id: uuid.UUID, external_session_id: str
    ) -> bool:
        removed = self.chat_sessions.pop((tenant_id, external_session_id), None)
        if removed is None:
            return False
        self.chat_messages = [m for m in self.chat_messages if m["session_id"] != removed["id"]]
        return True

    async def purge_expired_sessions(self) -> int:
        now = datetime.now(timezone.utc)
        expired_keys = [
            k for k, v in self.chat_sessions.items() if v["expires_at"] <= now
        ]
        expired_ids = {self.chat_sessions[k]["id"] for k in expired_keys}
        for k in expired_keys:
            self.chat_sessions.pop(k, None)
        self.chat_messages = [m for m in self.chat_messages if m["session_id"] not in expired_ids]
        return len(expired_keys)

    async def list_tenants(self, limit: int = 50, offset: int = 0) -> list[TenantSummary]:
        items: list[TenantSummary] = []
        for detail in self.tenant_details.values():
            doc_count = sum(1 for (tid, _) in self.documents.keys() if tid == detail.id)
            chunk_count = sum(1 for c in self.chunks if c["tenant_id"] == detail.id)
            items.append(
                TenantSummary(
                    id=detail.id,
                    client_id=detail.slug,
                    name=detail.name,
                    is_active=detail.is_active,
                    allowed_domains=list(detail.allowed_domains),
                    document_count=doc_count,
                    chunk_count=chunk_count,
                    created_at=detail.created_at,
                )
            )
        return items[offset : offset + limit]

    async def delete_tenant_data(self, client_id: str) -> dict[str, int] | None:
        slug = validate_client_id(client_id)
        detail = self.tenant_details.get(slug)
        if detail is None:
            return None
        tid = detail.id
        docs_deleted = await self.delete_all_documents(tid)
        before_jobs = len(self.ingest_jobs)
        self.ingest_jobs = [j for j in self.ingest_jobs if j.get("tenant_id") != tid]
        jobs_deleted = before_jobs - len(self.ingest_jobs)
        sess_keys = [k for k in self.chat_sessions.keys() if k[0] == tid]
        for k in sess_keys:
            self.chat_sessions.pop(k, None)
        self.chat_messages = [m for m in self.chat_messages if m["tenant_id"] != tid]
        before_leads = len(self.leads)
        self.leads = [l for l in self.leads if l["tenant_id"] != tid]
        return {
            "documents_deleted": docs_deleted,
            "ingest_jobs_deleted": jobs_deleted,
            "chat_sessions_deleted": len(sess_keys),
            "leads_deleted": before_leads - len(self.leads),
        }

    async def check_health(self) -> tuple[bool, bool]:
        return self.healthy
