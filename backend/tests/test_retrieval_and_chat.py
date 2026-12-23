"""Offline tests for indexing, chunk_hash reuse, hybrid retrieval, and grounded chat."""

from cryptography.fernet import Fernet
import pytest

from core.config import Settings
from core.validation import validate_client_id
from services.chatbot import (
    chat_with_session,
    compute_bm25_scores,
    fuse_and_expand_results,
    get_chatbot_response,
    stream_chat_with_session,
)
from services.indexer import index_website_data
from services.llm_client import ChatProvider, EmbeddingProvider
from services.scraper import ScrapedPage
from tests.fakes import InMemoryRAGRepository


class FakeLLMClient(EmbeddingProvider, ChatProvider):
    """Deterministic local fake embedding + chat client for offline tests."""

    def __init__(self, model_name: str = "models/gemini-embedding-001", dim: int = 4) -> None:
        self._model_name = model_name
        self._dim = dim
        self.embed_doc_calls = 0
        self.embedded_texts_count = 0
        self.embed_query_calls = 0
        self.generate_calls: list[tuple[str, str, list | None, int | None]] = []

    @property
    def embedding_model(self) -> str:
        return self._model_name

    @property
    def embedding_dimension(self) -> int:
        return self._dim

    @property
    def chat_model(self) -> str:
        return "models/gemini-2.5-flash"

    def _vectorize(self, text: str) -> list[float]:
        low = text.lower()
        return [
            1.0 if ("warranty" in low or "refund" in low or "return" in low) else 0.1,
            1.0 if ("charger" in low or "sku-900" in low or "product" in low) else 0.1,
            1.0 if ("shipping" in low or "delivery" in low) else 0.1,
            0.2,
        ][: self._dim]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embed_doc_calls += 1
        self.embedded_texts_count += len(texts)
        return [self._vectorize(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        self.embed_query_calls += 1
        self.last_embedded_query = text
        return self._vectorize(text)

    def generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        history: list[dict[str, str]] | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        self.generate_calls.append((system_prompt, user_message, history, max_output_tokens))
        if max_output_tokens == 64:
            return "What is the price of Bolt SKU-900?"
        return f"Answered based on context for: {user_message}"

    async def stream_generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        history: list[dict[str, str]] | None = None,
    ):
        self.generate_calls.append((system_prompt, user_message, history, None))
        yield "Streamed "
        yield "grounded answer."


def test_validate_client_id_rejects_path_traversal():
    assert validate_client_id("shop_001") == "shop_001"
    with pytest.raises(ValueError):
        validate_client_id("../etc/passwd")
    with pytest.raises(ValueError):
        validate_client_id("shop 001")


def test_bm25_and_rrf_parent_expansion():
    ids = ["c1", "c2", "c3"]
    docs = [
        "[Page: Home | Section: Charger] Model SKU-900 fast charger",
        "[Page: Home | Section: Charger] More details on Model SKU-900",
        "[Page: FAQ | Section: Warranty] 24-month warranty covers defects",
    ]
    metas = [
        {
            "parent_text": "Full parent section for SKU-900 fast charger with USB-C.",
            "source_url": "https://example.com/products/sku-900",
            "page_title": "Home",
            "section_title": "Charger",
            "product_links": "https://example.com/products/sku-900",
        },
        {
            "parent_text": "Full parent section for SKU-900 fast charger with USB-C.",
            "source_url": "https://example.com/products/sku-900",
            "page_title": "Home",
            "section_title": "Charger",
            "product_links": "https://example.com/products/sku-900",
        },
        {
            "parent_text": "Warranty parent text: 24-month replacement warranty.",
            "source_url": "https://example.com/warranty",
            "page_title": "FAQ",
            "section_title": "Warranty",
            "product_links": "",
        },
    ]

    scores = compute_bm25_scores("SKU-900", docs)
    assert scores[0] > scores[2]

    hits = fuse_and_expand_results(
        all_ids=ids,
        all_docs=docs,
        all_metas=metas,
        vector_ranked_ids=["c3", "c1", "c2"],
        query="SKU-900",
        top_k=5,
    )
    # Deduplicates c1 and c2 because they share the same parent section
    assert len(hits) == 2
    assert hits[0]["section_title"] == "Charger"
    assert hits[0]["product_links"] == ["https://example.com/products/sku-900"]


@pytest.mark.asyncio
async def test_indexer_dedup_chunk_reuse_safe_reindex_and_hybrid_chat(monkeypatch):
    settings = Settings(
        GOOGLE_API_KEY="test-key",
        API_KEY="secret-api-key",
    )
    fake_llm = FakeLLMClient()
    repo = InMemoryRAGRepository()

    sample_page = ScrapedPage(
        url="https://shop.example.com/",
        title="Shop Example",
        description="Official store",
        markdown=(
            "# About Our Store\n\n"
            "We sell verified electronics with a 2-year warranty.\n\n"
            "## Refund & Return Policy\n\n"
            "You can request a refund within 30 days.\n\n"
            "## Featured Charger\n\n"
            "Buy [Bolt SKU-900](https://shop.example.com/products/bolt-sku-900) for fast charging."
        ),
        json_ld_items=[
            {
                "type": "Product",
                "name": "Bolt SKU-900",
                "price": "49.99",
                "currency": "USD",
                "availability": "InStock",
                "url": "https://shop.example.com/products/bolt-sku-900",
                "description": "Fast USB-C charger",
            }
        ],
        product_links=["https://shop.example.com/products/bolt-sku-900"],
    )

    monkeypatch.setattr("services.indexer.scrape_website", lambda url: sample_page)

    # 1. Initial ingest persists chunks + structured product + completed ingest_job
    res1 = await index_website_data(
        "https://shop.example.com/",
        "shop_001",
        settings=settings,
        embedding_provider=fake_llm,
        repo=repo,
    )
    assert res1["status"] == "success"
    assert res1["chunks_indexed"] >= 2
    assert fake_llm.embed_doc_calls == 1
    assert len(repo.products) == 1
    assert repo.products[0]["name"] == "Bolt SKU-900"
    assert repo.ingest_jobs[-1]["status"] == "completed"
    initial_embedded_chunks = fake_llm.embedded_texts_count

    # 2. Re-running with identical content skips embeddings via content_hash
    res2 = await index_website_data(
        "https://shop.example.com/",
        "shop_001",
        settings=settings,
        embedding_provider=fake_llm,
        repo=repo,
    )
    assert res2["status"] == "already_indexed"
    assert fake_llm.embed_doc_calls == 1

    # 3. Editing only one section reuses embeddings for unchanged chunks via chunk_hash
    edited_page = ScrapedPage(
        url="https://shop.example.com/",
        title="Shop Example",
        description="Official store",
        markdown=(
            "# About Our Store\n\n"
            "We sell verified electronics with a 2-year warranty.\n\n"
            "## Refund & Return Policy\n\n"
            "You can request a refund within 30 days.\n\n"
            "## Featured Charger\n\n"
            "Buy [Bolt SKU-900](https://shop.example.com/products/bolt-sku-900) for fast charging.\n\n"
            "## Shipping Info\n\n"
            "Free express delivery on orders over $50."
        ),
        json_ld_items=sample_page.json_ld_items,
        product_links=sample_page.product_links,
    )
    monkeypatch.setattr("services.indexer.scrape_website", lambda url: edited_page)
    res3 = await index_website_data(
        "https://shop.example.com/",
        "shop_001",
        settings=settings,
        embedding_provider=fake_llm,
        repo=repo,
    )
    assert res3["status"] == "success"
    # Only the 1 new Shipping Info chunk should have been embedded
    assert fake_llm.embedded_texts_count - initial_embedded_chunks == 1

    # 4. Failing scrape during force_reindex preserves live data and logs failed job
    def failing_scrape(url):
        raise ValueError("Scrape failed")

    monkeypatch.setattr("services.indexer.scrape_website", failing_scrape)
    with pytest.raises(ValueError, match="Scrape failed"):
        await index_website_data(
            "https://shop.example.com/",
            "shop_001",
            force_reindex=True,
            settings=settings,
            embedding_provider=fake_llm,
            repo=repo,
        )
    assert repo.ingest_jobs[-1]["status"] == "failed"
    assert len(repo.chunks) > 0

    # 5. Greeting skips embedding & generation calls
    greeting_ans, greeting_links = await get_chatbot_response(
        "Hello!", "shop_001", settings=settings, llm_client=fake_llm, repo=repo
    )
    assert "Hello" in greeting_ans
    assert greeting_links == []
    assert fake_llm.embed_query_calls == 0

    # 6. Question containing 'about' is NOT hijacked (old bug fixed)
    ans, links = await get_chatbot_response(
        "Tell me about your refund policy and Bolt SKU-900",
        "shop_001",
        settings=settings,
        llm_client=fake_llm,
        repo=repo,
    )
    assert "Answered based on context" in ans
    assert "https://shop.example.com/products/bolt-sku-900" in links
    assert fake_llm.embed_query_calls == 1
    assert "30 days" in fake_llm.generate_calls[0][0]

    # 7. Tenant isolation: another tenant cannot read shop_001's data
    with pytest.raises(ValueError, match="No indexed data found"):
        await get_chatbot_response(
            "Tell me about Bolt SKU-900",
            "other_tenant",
            settings=settings,
            llm_client=fake_llm,
            repo=repo,
        )

    # 8. Mismatched embedding model raises clear ValueError
    other_model_client = FakeLLMClient(model_name="models/other-embedding-model")
    with pytest.raises(ValueError, match="force_reindex=true"):
        await get_chatbot_response(
            "What is the warranty?",
            "shop_001",
            settings=settings,
            llm_client=other_model_client,
            repo=repo,
        )


@pytest.mark.asyncio
async def test_multi_turn_conditional_rewrite_encryption_and_streaming(monkeypatch):
    enc_key = Fernet.generate_key().decode("utf-8")
    settings = Settings(
        GOOGLE_API_KEY="test-key",
        API_KEY="secret-api-key",
        CHAT_ENCRYPTION_KEY=enc_key,
        SESSION_TTL_HOURS=24,
    )
    fake_llm = FakeLLMClient()
    repo = InMemoryRAGRepository()

    sample_page = ScrapedPage(
        url="https://shop.example.com/products/bolt-sku-900",
        title="Bolt SKU-900",
        description="Fast charger",
        markdown="# Bolt SKU-900\n\nBolt SKU-900 fast USB-C charger costs $49.99 with 2-year warranty.",
        product_links=["https://shop.example.com/products/bolt-sku-900"],
    )
    monkeypatch.setattr("services.indexer.scrape_website", lambda url: sample_page)
    await index_website_data(
        "https://shop.example.com/products/bolt-sku-900",
        "shop_001",
        settings=settings,
        embedding_provider=fake_llm,
        repo=repo,
    )

    # Turn 1: standalone query -> 0 rewrite calls (only 1 generate call)
    ans1, _, session_id = await chat_with_session(
        "Tell me about Bolt SKU-900 charger specs",
        "shop_001",
        settings=settings,
        llm_client=fake_llm,
        repo=repo,
    )
    assert "Answered based on context" in ans1
    assert len(fake_llm.generate_calls) == 1

    # Turn 2: ambiguous follow-up -> triggers conditional rewrite (max_output_tokens=64) + answer
    ans2, links2, session_id2 = await chat_with_session(
        "How much is it?",
        "shop_001",
        session_id=session_id,
        settings=settings,
        llm_client=fake_llm,
        repo=repo,
    )
    assert session_id2 == session_id
    assert "Answered based on context" in ans2
    assert "https://shop.example.com/products/bolt-sku-900" in links2
    assert fake_llm.last_embedded_query == "What is the price of Bolt SKU-900?"
    assert len(fake_llm.generate_calls) == 3  # 1 from turn1 + 1 rewrite + 1 answer

    # Turn 3: SSE streaming persists encrypted turn cleanly
    events = []
    async for ev in stream_chat_with_session(
        "Tell me about Bolt SKU-900 warranty coverage details",
        "shop_001",
        session_id=session_id,
        settings=settings,
        llm_client=fake_llm,
        repo=repo,
    ):
        events.append(ev)

    assert [e["event"] for e in events] == ["meta", "token", "token", "done"]
    assert events[-1]["data"]["answer"] == "Streamed grounded answer."
    assert len(repo.chat_messages) == 6
    assert all(m["content"].startswith("fernet:v1:") for m in repo.chat_messages)
