"""Offline tests for batch-committed resumable ingestion jobs and progress tracking."""

import pytest

from core.config import Settings
from services.ingest_runner import run_ingest_job
from services.scraper import ScrapedPage
from tests.fakes import InMemoryRAGRepository
from tests.test_retrieval_and_chat import FakeLLMClient


def _make_page(url: str, label: str) -> ScrapedPage:
    return ScrapedPage(
        url=url,
        title=f"Page {label}",
        description=f"Description {label}",
        markdown=f"# {label}\n\nDetailed specs for product {label} with 24-month warranty.",
        product_links=[url],
    )


@pytest.mark.asyncio
async def test_batch_ingest_progress_and_resume_after_mid_job_failure(monkeypatch):
    settings = Settings(
        GOOGLE_API_KEY="test-key",
        API_KEY="admin-key",
        INGEST_BATCH_SIZE=2,
        MAX_INGEST_URLS=50,
    )
    repo = InMemoryRAGRepository()
    tenant = await repo.get_or_create_tenant("shop_001")
    fake_llm = FakeLLMClient()

    urls = [f"https://shop.example.com/products/p{i}" for i in range(1, 6)]
    monkeypatch.setattr(
        "services.ingest_runner._discover_urls_with_lastmod",
        lambda *args, **kwargs: (urls, {}),
    )

    call_count = [0]

    def flaky_scrape(batch_urls, *args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 2:
            raise RuntimeError("Simulated upstream outage during batch 2")
        return {u: _make_page(u, u.rsplit("/", 1)[-1]) for u in batch_urls}

    monkeypatch.setattr("services.ingest_runner.scrape_multiple_urls", flaky_scrape)

    # First run: Batch 1 (p1, p2) commits, Batch 2 fails -> job marked failed, p1 & p2 preserved
    job1 = await repo.create_ingest_job(tenant.id, urls, use_sitemap=False, force_reindex=False)
    await run_ingest_job(
        job_id=job1.id,
        tenant_id=tenant.id,
        client_id="shop_001",
        url=urls,
        settings=settings,
        embedding_provider=fake_llm,
        repo=repo,
    )

    status1 = await repo.get_ingest_job(tenant.id, job1.id)
    assert status1 is not None
    assert status1.status == "failed"
    assert status1.total_urls == 5
    assert status1.pages_scraped == 2
    assert "Simulated upstream outage" in (status1.error_message or "")
    assert len(repo.documents) == 2
    embedded_after_run1 = fake_llm.embedded_texts_count

    # Second run (resume=True): skips p1 & p2 BEFORE scraping/embedding, processes p3..p5!
    scraped_batches_run2: list[list[str]] = []

    def healthy_scrape(batch_urls, *args, **kwargs):
        scraped_batches_run2.append(list(batch_urls))
        return {u: _make_page(u, u.rsplit("/", 1)[-1]) for u in batch_urls}

    monkeypatch.setattr("services.ingest_runner.scrape_multiple_urls", healthy_scrape)

    job2 = await repo.create_ingest_job(tenant.id, urls, use_sitemap=False, force_reindex=False)
    await run_ingest_job(
        job_id=job2.id,
        tenant_id=tenant.id,
        client_id="shop_001",
        url=urls,
        resume=True,
        settings=settings,
        embedding_provider=fake_llm,
        repo=repo,
    )

    status2 = await repo.get_ingest_job(tenant.id, job2.id)
    assert status2 is not None
    assert status2.status == "completed"
    assert status2.total_urls == 5
    assert status2.pages_skipped == 2
    assert status2.pages_scraped == 3
    assert status2.progress_percent == 100.0
    assert [u for batch in scraped_batches_run2 for u in batch] == urls[2:]
    assert len(repo.documents) == 5
    # Only the 3 new pages were embedded
    assert fake_llm.embedded_texts_count - embedded_after_run1 == 3
