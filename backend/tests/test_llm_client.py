"""Offline unit tests for GeminiRestClient (mocked httpx transport, zero live API calls)."""

import json
import httpx
import pytest

from services.llm_client import GeminiAPIError, GeminiRestClient


def test_embed_documents_batches_and_uses_retrieval_document():
    captured_requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(
            {
                "url": str(request.url),
                "api_key": request.headers.get("x-goog-api-key"),
                "body": body,
            }
        )
        n = len(body["requests"])
        return httpx.Response(
            200,
            json={"embeddings": [{"values": [0.1, 0.2, 0.3]} for _ in range(n)]},
        )

    fake_now = [100.0]

    def clock() -> float:
        return fake_now[0]

    def sleeper(sec: float) -> None:
        fake_now[0] += sec

    client = GeminiRestClient(
        api_key="test-key",
        embedding_model="gemini-embedding-001",
        embedding_dimension=3,
        tpm_budget=100,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock_fn=clock,
        sleep_fn=sleeper,
    )

    # Each text is ~40 chars (~10 tokens); 12 items (~120 tokens) split across batches
    texts = ["A" * 40 for _ in range(12)]
    vectors = client.embed_documents(texts)

    assert len(vectors) == 12
    assert len(captured_requests) >= 2
    first = captured_requests[0]
    assert first["api_key"] == "test-key"
    assert first["url"].endswith("/models/gemini-embedding-001:batchEmbedContents")
    assert first["body"]["requests"][0]["taskType"] == "RETRIEVAL_DOCUMENT"
    assert first["body"]["requests"][0]["outputDimensionality"] == 3


def test_embed_query_uses_retrieval_query():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"embedding": {"values": [0.5, 0.6, 0.7]}})

    client = GeminiRestClient(
        api_key="test-key",
        embedding_model="models/gemini-embedding-001",
        embedding_dimension=3,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    vec = client.embed_query("power bank price")
    assert vec == [0.5, 0.6, 0.7]
    assert captured["url"].endswith("/models/gemini-embedding-001:embedContent")
    assert captured["body"]["taskType"] == "RETRIEVAL_QUERY"
    assert captured["body"]["outputDimensionality"] == 3


def test_tpm_throttling_sleeps_when_budget_exceeded():
    fake_now = [100.0]
    sleeps: list[float] = []

    def clock() -> float:
        return fake_now[0]

    def sleeper(sec: float) -> None:
        sleeps.append(sec)
        fake_now[0] += sec

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={"embeddings": [{"values": [0.1, 0.2]} for _ in body["requests"]]},
        )

    client = GeminiRestClient(
        api_key="test-key",
        tpm_budget=20,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        clock_fn=clock,
        sleep_fn=sleeper,
    )

    # 2 texts of 60 chars (~15 tokens each) -> 2 batches, second waits for 60s window
    vectors = client.embed_documents(["X" * 60, "Y" * 60])
    assert len(vectors) == 2
    assert sleeps and sleeps[0] >= 59.0


def test_retry_on_429_respects_retry_after():
    attempts = [0]
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts[0] += 1
        if attempts[0] == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "2"},
                json={"error": {"message": "Rate limit exceeded"}},
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Grounded answer"}]}}
                ]
            },
        )

    client = GeminiRestClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep_fn=lambda s: sleeps.append(s),
    )

    ans = client.generate("System prompt", "Hello")
    assert ans == "Grounded answer"
    assert attempts[0] == 2
    assert sleeps == [2.0]


def test_generate_raises_on_empty_candidates():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}})

    client = GeminiRestClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(GeminiAPIError, match="no candidates"):
        client.generate("System", "Question")


@pytest.mark.asyncio
async def test_stream_generate_parses_gemini_sse_deltas():
    sse_body = (
        'data: {"candidates":[{"content":{"parts":[{"text":"Hello "}]}}]}\n\n'
        'data: {"candidates":[{"content":{"parts":[{"text":"world!"}]}}]}\n\n'
        "data: [DONE]\n\n"
    )

    async def async_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith(":streamGenerateContent")
        assert request.url.params.get("alt") == "sse"
        body = json.loads(request.content.decode("utf-8"))
        assert len(body["contents"]) == 3  # 2 history turns + current user turn
        return httpx.Response(200, text=sse_body)

    async_client = httpx.AsyncClient(transport=httpx.MockTransport(async_handler))
    client = GeminiRestClient(
        api_key="test-key",
        async_http_client=async_client,
    )
    try:
        deltas: list[str] = []
        async for chunk in client.stream_generate(
            system_prompt="Be concise",
            user_message="Follow up",
            history=[
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hello!"},
            ],
        ):
            deltas.append(chunk)
        assert deltas == ["Hello ", "world!"]
    finally:
        await client.aclose()
        client.close()


def test_generate_with_tools_parses_function_call_and_text():
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append(body)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "functionCall": {
                                        "name": "search_products",
                                        "args": {"query": "charger", "max_price": 50},
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        )

    client = GeminiRestClient(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    turn = client.generate_with_tools(
        system_prompt="Use tools",
        contents=[{"role": "user", "parts": [{"text": "Charger under $50"}]}],
        tools=[{"name": "search_products", "parameters": {"type": "OBJECT", "properties": {}}}],
    )
    assert turn.text is None
    assert len(turn.tool_calls) == 1
    assert turn.tool_calls[0].name == "search_products"
    assert turn.tool_calls[0].args["max_price"] == 50
    assert captured[0]["tools"][0]["functionDeclarations"][0]["name"] == "search_products"
