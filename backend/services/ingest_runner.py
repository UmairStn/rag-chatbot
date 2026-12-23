"""Resumable batch-committed background ingestion runner."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import uuid

from core.config import Settings, get_settings
from core.ssrf import validate_safe_url
from db.session import get_session_factory
from repositories.rag_repository import PostgresRAGRepository, RAGRepository
from services.chunker import chunk_scraped_pages
from services.indexer import _prepare_chunks_by_url, _verify_embedding_compat
from services.llm_client import EmbeddingProvider, get_llm_client
from services.scraper import (
    ScrapedPage,
    fetch_sitemap_entries,
    filter_product_pages,
    scrape_multiple_urls,
)

logger = logging.getLogger(__name__)


def _discover_urls_with_lastmod(
    url: str | list[str],
    use_sitemap: bool,
    max_urls: int,
    include_paths: list[str] | None = None,
    exclude_paths: list[str] | None = None,
) -> tuple[list[str], dict[str, datetime | None]]:
    """Discover target URLs and optional sitemap lastmod timestamps."""
    if use_sitemap:
        if isinstance(url, list):
            raise ValueError(
                "use_sitemap=True cannot be combined with a list of URLs. "
                "Set use_sitemap=False for explicit URL lists."
            )
        entries = fetch_sitemap_entries(url)
        if not entries:
            return [validate_safe_url(url)], {}

        lastmod_by_url = {loc: mod for loc, mod in entries}
        filtered = filter_product_pages(
            [loc for loc, _ in entries],
            include_paths=include_paths,
            exclude_paths=exclude_paths,
        )
        capped = filtered[:max_urls]
        return capped, {u: lastmod_by_url.get(u) for u in capped}

    raw_urls = list(url) if isinstance(url, list) else [url]
    filtered = filter_product_pages(
        raw_urls,
        include_paths=include_paths,
        exclude_paths=exclude_paths,
    )
    capped = filtered[:max_urls]
    return capped, {}


async def run_ingest_job(
    job_id: uuid.UUID,
    tenant_id: uuid.UUID,
    client_id: str,
    url: str | list[str],
    *,
    use_sitemap: bool = False,
    force_reindex: bool = False,
    resume: bool = True,
    max_urls: int = 100,
    include_paths: list[str] | None = None,
    exclude_paths: list[str] | None = None,
    render_js: bool = False,
    settings: Settings | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    repo: RAGRepository | None = None,
) -> None:
    """
    Execute an ingestion job in committed batches of 10-20 pages.

    If interrupted mid-way, already-committed batches stay persisted in Postgres
    so re-running with resume=True skips completed pages before scraping/embedding.
    """
    cfg = settings or get_settings()
    provider = embedding_provider or get_llm_client(cfg)

    if repo is None:
        session_factory = get_session_factory(cfg)
        async with session_factory() as session:
            await run_ingest_job(
                job_id=job_id,
                tenant_id=tenant_id,
                client_id=client_id,
                url=url,
                use_sitemap=use_sitemap,
                force_reindex=force_reindex,
                resume=resume,
                max_urls=max_urls,
                include_paths=include_paths,
                exclude_paths=exclude_paths,
                render_js=render_js,
                settings=cfg,
                embedding_provider=provider,
                repo=PostgresRAGRepository(session),
            )
            return

    effective_max = max(1, min(max_urls, cfg.max_ingest_urls))
    batch_size = max(1, cfg.ingest_batch_size)
    started_at = datetime.now(timezone.utc)
    await repo.update_ingest_job_progress(
        job_id,
        status="running",
        started_at=started_at,
    )

    try:
        existing_meta = await repo.get_tenant_embedding_meta(tenant_id)
        model_mismatch = False
        if existing_meta is not None:
            try:
                _verify_embedding_compat(existing_meta, provider)
            except ValueError:
                if not force_reindex:
                    raise
                model_mismatch = True

        discovered_urls, lastmod_map = await asyncio.to_thread(
            _discover_urls_with_lastmod,
            url,
            use_sitemap,
            effective_max,
            include_paths,
            exclude_paths,
        )
        if not discovered_urls:
            raise ValueError("No eligible URLs found to ingest.")

        total_urls = len(discovered_urls)
        await repo.update_ingest_job_progress(job_id, total_urls=total_urls)

        resume_state = await repo.get_document_resume_state(tenant_id)
        pending_urls: list[str] = []
        pages_skipped = 0

        if not force_reindex and resume and not model_mismatch and resume_state:
            for target_url in discovered_urls:
                existing_entry = resume_state.get(target_url)
                if existing_entry is None:
                    pending_urls.append(target_url)
                    continue
                _, doc_updated_at = existing_entry
                sitemap_lastmod = lastmod_map.get(target_url)
                if sitemap_lastmod is not None and sitemap_lastmod > doc_updated_at:
                    pending_urls.append(target_url)
                else:
                    pages_skipped += 1
        else:
            pending_urls = list(discovered_urls)

        await repo.update_ingest_job_progress(job_id, pages_skipped=pages_skipped)

        pages_scraped = 0
        chunks_indexed = 0
        watermark = datetime.now(timezone.utc)
        cleared_mismatched = False

        for start in range(0, len(pending_urls), batch_size):
            batch_urls = pending_urls[start : start + batch_size]
            scraped_batch = await asyncio.to_thread(
                scrape_multiple_urls,
                batch_urls,
                0.2,
                len(batch_urls),
                None,
                None,
                render_js,
            )

            # Skip unchanged pages by content_hash unless force_reindex
            pages_to_save: dict[str, ScrapedPage] = {}
            for page_url, page in scraped_batch.items():
                existing_entry = resume_state.get(page_url)
                if (
                    not force_reindex
                    and not model_mismatch
                    and existing_entry is not None
                    and existing_entry[0] == page.content_hash
                ):
                    pages_skipped += 1
                else:
                    pages_to_save[page_url] = page

            pages_scraped += len(scraped_batch)

            if pages_to_save:
                chunks = chunk_scraped_pages(pages_to_save)
                if chunks:
                    chunks_by_url, _ = await _prepare_chunks_by_url(
                        chunks=chunks,
                        provider=provider,
                        repo=repo,
                        tenant_id=tenant_id,
                        allow_reuse=not force_reindex and not model_mismatch,
                    )
                    if model_mismatch and not cleared_mismatched:
                        await repo.delete_all_documents(tenant_id)
                        cleared_mismatched = True
                    saved_chunks = await repo.save_batch_pages(
                        tenant_id=tenant_id,
                        pages=pages_to_save,
                        chunks_by_url=chunks_by_url,
                        embedding_model=provider.embedding_model,
                        embedding_dim=provider.embedding_dimension,
                    )
                    chunks_indexed += saved_chunks

            await repo.update_ingest_job_progress(
                job_id,
                pages_scraped=pages_scraped,
                pages_skipped=pages_skipped,
                chunks_indexed=chunks_indexed,
            )

        if force_reindex and not model_mismatch and pages_scraped > 0:
            await repo.delete_stale_documents(tenant_id, older_than=watermark)

        if pages_scraped == 0 and pages_skipped == 0:
            raise ValueError("No extractable content found at the provided URL(s).")

        await repo.update_ingest_job_progress(
            job_id,
            status="completed",
            completed_at=datetime.now(timezone.utc),
        )
        logger.info(
            "Ingest job %s completed for %s: scraped=%d skipped=%d chunks=%d",
            job_id,
            client_id,
            pages_scraped,
            pages_skipped,
            chunks_indexed,
        )
    except Exception as exc:
        logger.warning("Ingest job %s failed for %s: %s", job_id, client_id, exc)
        await repo.update_ingest_job_progress(
            job_id,
            status="failed",
            error_message=str(exc),
            completed_at=datetime.now(timezone.utc),
        )
