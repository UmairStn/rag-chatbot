"""Offline tests for bounded agentic RAG tools, max_steps enforcement, citations, and leads."""

import pytest

from core.config import Settings
from services.chatbot import chat_with_agent_session
from services.indexer import index_website_data
from services.llm_client import ChatProvider, EmbeddingProvider, ToolCall, ToolTurnResult
from services.scraper import ScrapedPage
from tests.fakes import InMemoryRAGRepository


class ScriptedToolLLM(EmbeddingProvider, ChatProvider):
    """Deterministic tool-calling fake LLM client."""

    def __init__(self, script_fn) -> None:
        self._script_fn = script_fn
        self.tool_calls_made = 0
        self.generate_calls = 0

    @property
    def embedding_model(self) -> str:
        return "models/gemini-embedding-001"

    @property
    def embedding_dimension(self) -> int:
        return 4

    @property
    def chat_model(self) -> str:
        return "models/gemini-2.5-flash"

    @property
    def supports_tools(self) -> bool:
        return True

    def _vec(self, text: str) -> list[float]:
        low = text.lower()
        return [
            1.0 if ("warranty" in low or "refund" in low) else 0.1,
            1.0 if ("charger" in low or "bolt" in low or "sku" in low) else 0.1,
            0.2,
            0.2,
        ]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

    def generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        history: list[dict[str, str]] | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        self.generate_calls += 1
        return f"Synthesized answer from context: {system_prompt[:60]}"

    def generate_with_tools(
        self,
        system_prompt: str,
        contents: list[dict],
        tools: list[dict],
        temperature: float = 0.2,
    ) -> ToolTurnResult:
        self.tool_calls_made += 1
        return self._script_fn(self.tool_calls_made, contents)


@pytest.mark.asyncio
async def test_agentic_tools_products_business_info_citations_and_lead_capture(monkeypatch):
    settings = Settings(
        GOOGLE_API_KEY="test-key",
        API_KEY="admin-key",
        AGENTIC_RAG_ENABLED=True,
        AGENT_MAX_STEPS=3,
    )
    repo = InMemoryRAGRepository()
    await repo.upsert_tenant(
        "shop_001",
        name="Acme Shop",
        business_info={"hours": "Mon-Fri 9am-6pm", "email": "support@acme.example.com"},
    )

    sample_page = ScrapedPage(
        url="https://acme.example.com/products/bolt-sku-900",
        title="Bolt SKU-900",
        description="USB-C Charger",
        markdown="# Bolt SKU-900\n\nIncludes 24-month warranty and 30-day returns.",
        json_ld_items=[
            {
                "type": "Product",
                "name": "Bolt SKU-900",
                "price": "49.99",
                "currency": "USD",
                "availability": "InStock",
                "url": "https://acme.example.com/products/bolt-sku-900",
                "description": "Fast 65W USB-C charger",
            }
        ],
        product_links=["https://acme.example.com/products/bolt-sku-900"],
    )
    monkeypatch.setattr("services.indexer.scrape_website", lambda url: sample_page)

    seed_llm = ScriptedToolLLM(lambda *_: ToolTurnResult(text="ok"))
    await index_website_data(
        "https://acme.example.com/products/bolt-sku-900",
        "shop_001",
        settings=settings,
        embedding_provider=seed_llm,
        repo=repo,
    )

    # 1. Product query invokes search_products and returns grounded product citations + message_id
    def product_script(step: int, contents: list[dict]) -> ToolTurnResult:
        if step == 1:
            return ToolTurnResult(
                text=None,
                tool_calls=[ToolCall(name="search_products", args={"query": "Bolt", "max_price": 60})],
            )
        tool_resp = contents[-1]["parts"][0]["functionResponse"]["response"]
        assert tool_resp["products"][0]["name"] == "Bolt SKU-900"
        return ToolTurnResult(text="Bolt SKU-900 costs $49.99 USD and is in stock.")

    out1 = await chat_with_agent_session(
        "How much is Bolt under $60?",
        "shop_001",
        settings=settings,
        llm_client=ScriptedToolLLM(product_script),
        repo=repo,
    )
    assert "$49.99" in out1.answer
    assert out1.message_id is not None
    assert out1.citations and out1.citations[0]["url"] == "https://acme.example.com/products/bolt-sku-900"
    assert out1.product_links == ["https://acme.example.com/products/bolt-sku-900"]

    # 2. Business info query invokes get_business_info
    def biz_script(step: int, contents: list[dict]) -> ToolTurnResult:
        if step == 1:
            return ToolTurnResult(text=None, tool_calls=[ToolCall(name="get_business_info", args={})])
        tool_resp = contents[-1]["parts"][0]["functionResponse"]["response"]
        assert tool_resp["business_info"]["hours"] == "Mon-Fri 9am-6pm"
        return ToolTurnResult(text="We are open Mon-Fri 9am-6pm.")

    out2 = await chat_with_agent_session(
        "What are your hours?",
        "shop_001",
        session_id=out1.session_id,
        settings=settings,
        llm_client=ScriptedToolLLM(biz_script),
        repo=repo,
    )
    assert "Mon-Fri" in out2.answer

    # 3. Missing answer + visitor email triggers capture_lead and saves to leads table
    def lead_script(step: int, contents: list[dict]) -> ToolTurnResult:
        if step == 1:
            return ToolTurnResult(
                text=None,
                tool_calls=[
                    ToolCall(
                        name="capture_lead",
                        args={
                            "name": "Alex",
                            "email": "alex@buyer.com",
                            "inquiry": "Bulk order quote for 200 chargers",
                        },
                    )
                ],
            )
        tool_resp = contents[-1]["parts"][0]["functionResponse"]["response"]
        assert tool_resp["status"] == "captured"
        return ToolTurnResult(text="Saved your request! Our team will email alex@buyer.com.")

    out3 = await chat_with_agent_session(
        "I need a bulk quote for 200 chargers, email me at alex@buyer.com",
        "shop_001",
        session_id=out1.session_id,
        settings=settings,
        llm_client=ScriptedToolLLM(lead_script),
        repo=repo,
    )
    assert "alex@buyer.com" in out3.answer
    assert len(repo.leads) == 1
    assert repo.leads[0]["email"] == "alex@buyer.com"


@pytest.mark.asyncio
async def test_agentic_loop_enforces_max_steps_bound(monkeypatch):
    settings = Settings(
        GOOGLE_API_KEY="test-key",
        API_KEY="admin-key",
        AGENTIC_RAG_ENABLED=True,
        AGENT_MAX_STEPS=3,
    )
    repo = InMemoryRAGRepository()
    sample_page = ScrapedPage(
        url="https://acme.example.com/faq",
        title="FAQ",
        description="FAQ",
        markdown="# Warranty\n\n24-month warranty covers hardware defects.",
    )
    monkeypatch.setattr("services.indexer.scrape_website", lambda url: sample_page)

    seed_llm = ScriptedToolLLM(lambda *_: ToolTurnResult(text="ok"))
    await index_website_data(
        "https://acme.example.com/faq",
        "shop_001",
        settings=settings,
        embedding_provider=seed_llm,
        repo=repo,
    )

    # Pathological LLM keeps emitting tool calls forever -> bounded at max_steps=3 + synthesis
    runaway_llm = ScriptedToolLLM(
        lambda step, contents: ToolTurnResult(
            text=None,
            tool_calls=[ToolCall(name="search_knowledge_base", args={"query": "warranty"})],
        )
    )
    out = await chat_with_agent_session(
        "What is the warranty?",
        "shop_001",
        settings=settings,
        llm_client=runaway_llm,
        repo=repo,
    )
    assert runaway_llm.tool_calls_made == 3
    assert runaway_llm.generate_calls == 1
    assert "Synthesized answer" in out.answer
