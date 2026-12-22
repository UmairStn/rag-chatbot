"""
Website chunking, embedding, and ChromaDB indexing service.

Features:
- Strict client_id validation (prevents path traversal)
- Embedding model + dimension metadata stored on each Chroma collection
- Safe force_reindex (scrapes & chunks before replacing live data)
- Content-hash deduplication to skip unchanged pages on incremental runs
"""

from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

import chromadb
from chromadb.config import Settings as ChromaSettings

from core.config import Settings, get_settings
from core.validation import validate_client_id
from services.chunker import DocumentChunk, chunk_scraped_pages
from services.llm_client import EmbeddingProvider, get_llm_client
from services.scraper import (
    ScrapedPage,
    scrape_multiple_urls,
    scrape_website,
    scrape_website_sitemap,
)

logger = logging.getLogger(__name__)


def _get_chroma_client(client_db_path: Path) -> chromadb.PersistentClient:
    client_db_path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(
        path=str(client_db_path),
        settings=ChromaSettings(anonymized_telemetry=False),
    )


def _collection_metadata(provider: EmbeddingProvider) -> dict[str, str | int]:
    return {
        "embedding_model": provider.embedding_model,
        "embedding_dim": provider.embedding_dimension,
        "hnsw:space": "cosine",
    }


def _verify_collection_embedding_compat(
    collection: chromadb.Collection,
    provider: EmbeddingProvider,
) -> None:
    meta = collection.metadata or {}
    stored_model = meta.get("embedding_model")
    stored_dim = meta.get("embedding_dim")
    if stored_model and stored_model != provider.embedding_model:
        raise ValueError(
            f"Existing index uses embedding model '{stored_model}', but current config uses "
            f"'{provider.embedding_model}'. Re-index with force_reindex=true."
        )
    if stored_dim and int(stored_dim) != int(provider.embedding_dimension):
        raise ValueError(
            f"Existing index uses embedding dimension {stored_dim}, but current config uses "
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


def _get_existing_url_hashes(collection: chromadb.Collection) -> dict[str, str]:
    existing = collection.get(include=["metadatas"])
    url_hashes: dict[str, str] = {}
    for meta in existing.get("metadatas") or []:
        if isinstance(meta, dict):
            src = meta.get("source_url")
            h = meta.get("content_hash")
            if src and h:
                url_hashes[str(src)] = str(h)
    return url_hashes


def _upsert_chunks(
    collection: chromadb.Collection,
    chunks: list[DocumentChunk],
    client_id: str,
    embedding_provider: EmbeddingProvider,
) -> int:
    texts_to_embed = [c.enriched_text for c in chunks]
    vectors = embedding_provider.embed_documents(texts_to_embed)

    ids = [f"{client_id}:{c.chunk_index}:{uuid4().hex[:8]}" for c in chunks]
    metadatas = [
        {
            "client_id": client_id,
            "source_url": c.source_url,
            "page_title": c.page_title[:300],
            "section_title": c.section_title[:300],
            "parent_text": c.parent_text,
            "content_hash": c.content_hash,
            "chunk_index": c.chunk_index,
            "product_links": "|".join(c.product_links),
        }
        for c in chunks
    ]

    # Add in safe batches for Chroma SQLite variable limits
    batch_size = 200
    for start in range(0, len(chunks), batch_size):
        end = start + batch_size
        collection.add(
            ids=ids[start:end],
            embeddings=vectors[start:end],
            documents=texts_to_embed[start:end],
            metadatas=metadatas[start:end],
        )
    return len(chunks)


def index_website_data(
    url: str | list[str],
    client_id: str,
    use_sitemap: bool = False,
    force_reindex: bool = False,
    settings: Settings | None = None,
    embedding_provider: EmbeddingProvider | None = None,
) -> dict:
    """Scrape, chunk, embed, and store website content in ChromaDB for a tenant."""
    validate_client_id(client_id)
    cfg = settings or get_settings()
    provider = embedding_provider or get_llm_client(cfg)

    client_db_path = cfg.resolved_vector_db_path / client_id
    chroma_client = _get_chroma_client(client_db_path)

    # Check compatibility before scraping if an index already exists
    existing_collection = None
    try:
        existing_collection = chroma_client.get_collection(name=client_id)
    except Exception:
        existing_collection = None

    if existing_collection is not None and not force_reindex and existing_collection.count() > 0:
        _verify_collection_embedding_compat(existing_collection, provider)

    # 1. Scrape FIRST so a failed scrape never destroys live tenant data
    pages = _scrape_target(url, use_sitemap=use_sitemap)
    if not pages:
        raise ValueError("No extractable content found at the provided URL(s).")

    # 2. Incremental content-hash check when not force-reindexing
    if not force_reindex and existing_collection is not None and existing_collection.count() > 0:
        stored_hashes = _get_existing_url_hashes(existing_collection)
        changed_pages: dict[str, ScrapedPage] = {}
        stale_urls: list[str] = []

        for page_url, page in pages.items():
            if stored_hashes.get(page_url) != page.content_hash:
                changed_pages[page_url] = page
                if page_url in stored_hashes:
                    stale_urls.append(page_url)

        if not changed_pages:
            logger.info("All %d page(s) unchanged for %s; skipping embeddings.", len(pages), client_id)
            return {
                "status": "already_indexed",
                "chunks_indexed": 0,
                "message": f"Data for {client_id} is already up to date. Use force_reindex=True to rebuild.",
            }

        chunks = chunk_scraped_pages(changed_pages)
        if not chunks:
            raise ValueError("Scraped pages produced zero text chunks.")

        for stale_url in stale_urls:
            existing_collection.delete(where={"source_url": stale_url})

        indexed_count = _upsert_chunks(existing_collection, chunks, client_id, provider)
        logger.info("Incrementally indexed %d chunks for %s", indexed_count, client_id)
        return {
            "status": "success",
            "chunks_indexed": indexed_count,
            "message": f"Indexed {indexed_count} updated/new chunks for {client_id}",
        }

    # 3. Full fresh index (or force_reindex)
    chunks = chunk_scraped_pages(pages)
    if not chunks:
        raise ValueError("Scraped pages produced zero text chunks.")

    if existing_collection is not None:
        chroma_client.delete_collection(name=client_id)

    collection = chroma_client.create_collection(
        name=client_id,
        metadata=_collection_metadata(provider),
    )
    indexed_count = _upsert_chunks(collection, chunks, client_id, provider)
    logger.info("Indexed %d chunks for %s", indexed_count, client_id)
    return {
        "status": "success",
        "chunks_indexed": indexed_count,
        "message": f"Indexed {indexed_count} chunks for {client_id}",
    }
