"""
Website chunking, embedding, and PostgreSQL + pgvector indexing service.

Features:
- Strict client_id validation (prevents invalid tenant slugs)
- Embedding model + dimension metadata stored per document
- Safe force_reindex (scrapes, chunks & embeds before replacing live tenant data)
- Page-level content_hash skip + chunk-level chunk_hash embedding reuse
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
import logging

from core.config import Settings, get_settings
from core.validation import validate_client_id
from db.session import get_session_factory
from repositories.rag_repository import (
    ChunkRecordInput,
    IndexEmbeddingMeta,
    PostgresRAGRepository,
    RAGRepository,
    compute_chunk_hash,
)
from services.chunker import DocumentChunk, chunk_scraped_pages
from services.llm_client import EmbeddingProvider, get_llm_client
from services.scraper import (
    ScrapedPage,
    scrape_multiple_urls,
    scrape_website,
    scrape_website_sitemap,
)

logger = logging.getLogger(__name__)


def _verify_embedding_compat(
    meta: IndexEmbeddingMeta,
    provider: EmbeddingProvider,
) -> None:
    if meta.embedding_model != provider.embedding_model:
        raise ValueError(
            f"Existing index uses embedding model '{meta.embedding_model}', but current config uses "
            f"'{provider.embedding_model}'. Re-index with force_reindex=true."
        )
    if int(meta.embedding_dim) != int(provider.embedding_dimension):
        raise ValueError(
            f"Existing index uses embedding dimension {meta.embedding_dim}, but current config uses "
            f"{provider.embedding_dimension}. Re-index with force_reindex=true."
        )


def _scrape_target(url: str | list[str], use_sitemap: bool) -> dict[str, ScrapedPage]:
    if use_sitemap:
        if isinstance(url, list):
            raise ValueError(
                "use_sitemap=True cannot be combined with a list of URLs. "
                "Set use_sitemap=False for explicit URL lists."
            )
        logger.info("Starting sitemap scrape for %s", url)
        return scrape_website_sitemap(url)

    if isinstance(url, list):
        logger.info("Starting multi-URL scrape for %d URLs", len(url))
        return scrape_multiple_urls(url, rate_limit_delay=0.5, max_urls=len(url))

    logger.info("Starting single-URL scrape for %s", url)
    page = scrape_website(url)
    return {page.url: page} if (page.markdown or page.json_ld_items) else {}


async def _prepare_chunks_by_url(
    chunks: list[DocumentChunk],
    provider: EmbeddingProvider,
    repo: RAGRepository,
    tenant_id,
    allow_reuse: bool,
) -> tuple[dict[str, list[ChunkRecordInput]], int]:
    """Embed missing chunks (reusing existing vectors by chunk_hash when safe)."""
    chunk_hashes = [compute_chunk_hash(c.enriched_text) for c in chunks]
    reusable_vectors: dict[str, list[float]] = {}
    if allow_reuse:
        reusable_vectors = await repo.get_embeddings_by_chunk_hashes(tenant_id, chunk_hashes)

    # Deduplicate missing embeddings within the batch so identical chunks are embedded once
    missing_texts_by_hash: dict[str, str] = {}
    for chunk, chash in zip(chunks, chunk_hashes):
        if chash not in reusable_vectors and chash not in missing_texts_by_hash:
            missing_texts_by_hash[chash] = chunk.enriched_text

    if missing_texts_by_hash:
        ordered_hashes = list(missing_texts_by_hash.keys())
        ordered_texts = [missing_texts_by_hash[h] for h in ordered_hashes]
        new_vectors = await asyncio.to_thread(provider.embed_documents, ordered_texts)
        for chash, vec in zip(ordered_hashes, new_vectors):
            reusable_vectors[chash] = vec

    reused_count = sum(1 for chash in chunk_hashes if chash not in missing_texts_by_hash)

    grouped: dict[str, list[ChunkRecordInput]] = defaultdict(list)
    for chunk, chash in zip(chunks, chunk_hashes):
        grouped[chunk.source_url].append(
            ChunkRecordInput(
                chunk_index=chunk.chunk_index,
                chunk_hash=chash,
                enriched_text=chunk.enriched_text,
                parent_text=chunk.parent_text,
                source_url=chunk.source_url,
                page_title=chunk.page_title,
                section_title=chunk.section_title,
                product_links=list(chunk.product_links),
                embedding=reusable_vectors[chash],
            )
        )
    return dict(grouped), reused_count


async def _run_ingest_with_repo(
    url: str | list[str],
    client_id: str,
    use_sitemap: bool,
    force_reindex: bool,
    provider: EmbeddingProvider,
    repo: RAGRepository,
) -> dict:
    tenant = await repo.get_or_create_tenant(client_id)
    source_urls = list(url) if isinstance(url, list) else [url]

    try:
        existing_meta = await repo.get_tenant_embedding_meta(tenant.id)
        if existing_meta is not None and not force_reindex:
            _verify_embedding_compat(existing_meta, provider)

        # 1. Scrape FIRST so a failed scrape never destroys live tenant data
        pages = await asyncio.to_thread(_scrape_target, url, use_sitemap)
        if not pages:
            raise ValueError("No extractable content found at the provided URL(s).")

        stored_hashes: dict[str, str] = {}
        if not force_reindex and existing_meta is not None:
            stored_hashes = await repo.get_document_hashes(tenant.id)

        # 2. Incremental content-hash check when existing data is present
        if not force_reindex and stored_hashes:
            changed_pages: dict[str, ScrapedPage] = {
                page_url: page
                for page_url, page in pages.items()
                if stored_hashes.get(page_url) != page.content_hash
            }
            if not changed_pages:
                logger.info("All %d page(s) unchanged for %s; skipping embeddings.", len(pages), client_id)
                return {
                    "status": "already_indexed",
                    "chunks_indexed": 0,
                    "message": (
                        f"Data for {client_id} is already up to date. Use force_reindex=True to rebuild."
                    ),
                }

            chunks = chunk_scraped_pages(changed_pages)
            if not chunks:
                raise ValueError("Scraped pages produced zero text chunks.")

            chunks_by_url, reused_count = await _prepare_chunks_by_url(
                chunks=chunks,
                provider=provider,
                repo=repo,
                tenant_id=tenant.id,
                allow_reuse=True,
            )
            indexed_count = await repo.save_incremental_pages(
                tenant_id=tenant.id,
                pages=changed_pages,
                chunks_by_url=chunks_by_url,
                embedding_model=provider.embedding_model,
                embedding_dim=provider.embedding_dimension,
                source_urls=source_urls,
                use_sitemap=use_sitemap,
            )
            logger.info(
                "Incrementally indexed %d chunks (%d reused embeddings) for %s",
                indexed_count,
                reused_count,
                client_id,
            )
            return {
                "status": "success",
                "chunks_indexed": indexed_count,
                "message": f"Indexed {indexed_count} updated/new chunks for {client_id}",
            }

        # 3. Full fresh index or force_reindex
        chunks = chunk_scraped_pages(pages)
        if not chunks:
            raise ValueError("Scraped pages produced zero text chunks.")

        chunks_by_url, _ = await _prepare_chunks_by_url(
            chunks=chunks,
            provider=provider,
            repo=repo,
            tenant_id=tenant.id,
            allow_reuse=False,
        )
        indexed_count = await repo.replace_tenant_index(
            tenant_id=tenant.id,
            pages=pages,
            chunks_by_url=chunks_by_url,
            embedding_model=provider.embedding_model,
            embedding_dim=provider.embedding_dimension,
            source_urls=source_urls,
            use_sitemap=use_sitemap,
            force_reindex=force_reindex,
        )
        logger.info("Indexed %d chunks for %s", indexed_count, client_id)
        return {
            "status": "success",
            "chunks_indexed": indexed_count,
            "message": f"Indexed {indexed_count} chunks for {client_id}",
        }
    except Exception as exc:
        await repo.record_failed_ingest_job(
            tenant_id=tenant.id,
            source_urls=source_urls,
            use_sitemap=use_sitemap,
            force_reindex=force_reindex,
            error_message=str(exc),
        )
        raise


async def index_website_data(
    url: str | list[str],
    client_id: str,
    use_sitemap: bool = False,
    force_reindex: bool = False,
    settings: Settings | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    repo: RAGRepository | None = None,
) -> dict:
    """Scrape, chunk, embed, and store website content in PostgreSQL + pgvector for a tenant."""
    validate_client_id(client_id)
    cfg = settings or get_settings()
    provider = embedding_provider or get_llm_client(cfg)

    if repo is not None:
        return await _run_ingest_with_repo(
            url=url,
            client_id=client_id,
            use_sitemap=use_sitemap,
            force_reindex=force_reindex,
            provider=provider,
            repo=repo,
        )

    session_factory = get_session_factory(cfg)
    async with session_factory() as session:
        return await _run_ingest_with_repo(
            url=url,
            client_id=client_id,
            use_sitemap=use_sitemap,
            force_reindex=force_reindex,
            provider=provider,
            repo=PostgresRAGRepository(session),
        )
