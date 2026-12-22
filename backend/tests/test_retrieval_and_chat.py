"""Offline tests for indexing, hybrid BM25+Vector RRF retrieval, and grounded chat."""

import pytest

from core.config import Settings
from core.validation import validate_client_id
from services.chatbot import compute_bm25_scores, fuse_and_expand_results, get_chatbot_response
from services.indexer import index_website_data
from services.llm_client import ChatProvider, EmbeddingProvider
from services.scraper import ScrapedPage


class FakeLLMClient(EmbeddingProvider, ChatProvider):
    """Deterministic local fake embedding + chat client for offline tests."""

    def __init__(self, model_name: str = "models/gemini-embedding-001", dim: int = 4) -> None:
        self._model_name = model_name
        self._dim = dim
        self.embed_doc_calls = 0
        self.embed_query_calls = 0
        self.generate_calls: list[tuple[str, str]] = []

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
        return [self._vectorize(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        self.embed_query_calls += 1
        return self._vectorize(text)

    def generate(self, system_prompt: str, user_message: str, temperature: float = 0.2) -> str:
        self.generate_calls.append((system_prompt, user_message))
        return f"Answered based on context for: {user_message}"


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


def test_indexer_dedup_safe_reindex_and_hybrid_chat(tmp_path, monkeypatch):
    settings = Settings(
        GOOGLE_API_KEY="test-key",
        API_KEY="secret-api-key",
        VECTOR_DB_PATH=str(tmp_path / "vector_db"),
    )
    fake_llm = FakeLLMClient()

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
        product_links=["https://shop.example.com/products/bolt-sku-900"],
    )

    monkeypatch.setattr("services.indexer.scrape_website", lambda url: sample_page)

    # 1. Initial ingest
    res1 = index_website_data(
        "https://shop.example.com/",
        "shop_001",
        settings=settings,
        embedding_provider=fake_llm,
    )
    assert res1["status"] == "success"
    assert res1["chunks_indexed"] >= 2
    assert fake_llm.embed_doc_calls == 1

    # 2. Re-running with identical content skips embeddings via content_hash
    res2 = index_website_data(
        "https://shop.example.com/",
        "shop_001",
        settings=settings,
        embedding_provider=fake_llm,
    )
    assert res2["status"] == "already_indexed"
    assert fake_llm.embed_doc_calls == 1

    # 3. Failing scrape during force_reindex preserves live data
    def failing_scrape(url):
        raise ValueError("Scrape failed")

    monkeypatch.setattr("services.indexer.scrape_website", failing_scrape)
    with pytest.raises(ValueError, match="Scrape failed"):
        index_website_data(
            "https://shop.example.com/",
            "shop_001",
            force_reindex=True,
            settings=settings,
            embedding_provider=fake_llm,
        )

    # 4. Greeting skips embedding & generation calls
    greeting_ans, greeting_links = get_chatbot_response(
        "Hello!", "shop_001", settings=settings, llm_client=fake_llm
    )
    assert "Hello" in greeting_ans
    assert greeting_links == []
    assert fake_llm.embed_query_calls == 0

    # 5. Question containing 'about' is NOT hijacked (old bug fixed)
    ans, links = get_chatbot_response(
        "Tell me about your refund policy and Bolt SKU-900",
        "shop_001",
        settings=settings,
        llm_client=fake_llm,
    )
    assert "Answered based on context" in ans
    assert "https://shop.example.com/products/bolt-sku-900" in links
    assert fake_llm.embed_query_calls == 1
    assert "30 days" in fake_llm.generate_calls[0][0]

    # 6. Mismatched embedding model raises clear ValueError
    other_model_client = FakeLLMClient(model_name="models/other-embedding-model")
    with pytest.raises(ValueError, match="force_reindex=true"):
        get_chatbot_response(
            "What is the warranty?",
            "shop_001",
            settings=settings,
            llm_client=other_model_client,
        )
