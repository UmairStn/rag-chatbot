"""
Provider-abstracted LLM and embedding client backed by direct Gemini REST calls.

Designed for Google AI Studio free-tier friendliness:
- Zero heavy AI SDK dependencies (pure httpx)
- Batch embedding requests (:batchEmbedContents) up to 100 items per call
- Sliding-window token-per-minute (TPM) pacing under EMBEDDING_TPM_BUDGET
- Exponential backoff with Retry-After support on 429/5xx errors
- Unified embedding model + dimension + taskType across indexing and querying
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
import json
import logging
import time
from typing import Any, Callable

import httpx

from core.config import Settings, get_settings

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
MAX_BATCH_EMBED_ITEMS = 100
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class GeminiAPIError(RuntimeError):
    """Raised when the Gemini REST API returns an error or unusable payload."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class EmbeddingProvider(ABC):
    """Interface for text embedding providers."""

    @property
    @abstractmethod
    def embedding_model(self) -> str:
        """Configured embedding model identifier."""

    @property
    @abstractmethod
    def embedding_dimension(self) -> int:
        """Output vector dimensionality."""

    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of document chunks for retrieval storage."""

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed a single user search query."""


@dataclass(frozen=True)
class ToolCall:
    """Structured tool invocation returned by Gemini function calling."""

    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolTurnResult:
    """Result of one tool-enabled chat model turn."""

    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw_parts: list[dict[str, Any]] = field(default_factory=list)


class ChatProvider(ABC):
    """Interface for chat completion providers."""

    @property
    @abstractmethod
    def chat_model(self) -> str:
        """Configured chat model identifier."""

    @property
    def supports_tools(self) -> bool:
        """Whether this provider implements structured function calling."""
        return False

    @abstractmethod
    def generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        history: list[dict[str, str]] | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        """Generate a chat response from system instructions, optional history, and user input."""

    def generate_with_tools(
        self,
        system_prompt: str,
        contents: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        temperature: float = 0.2,
    ) -> ToolTurnResult:
        """Optional tool-calling turn; providers with supports_tools=True override this."""
        raise NotImplementedError("Tool calling is not supported by this ChatProvider.")

    async def stream_generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        history: list[dict[str, str]] | None = None,
    ) -> AsyncIterator[str]:
        """Stream text tokens asynchronously (defaults to single-chunk fallback)."""
        text = await asyncio.to_thread(
            self.generate,
            system_prompt,
            user_message,
            temperature,
            history,
        )
        if text:
            yield text


def _normalize_model_path(model: str) -> str:
    cleaned = model.strip()
    return cleaned if cleaned.startswith("models/") else f"models/{cleaned}"


def estimate_tokens(text: str) -> int:
    """Fast conservative token estimate (~4 chars/token) for rate-limit pacing."""
    if not text:
        return 1
    return max(1, (len(text) + 3) // 4)


class GeminiRestClient(EmbeddingProvider, ChatProvider):
    """Direct REST client for Google Gemini embeddings and chat generation."""

    def __init__(
        self,
        api_key: str,
        chat_model: str = "gemini-2.5-flash",
        embedding_model: str = "models/gemini-embedding-001",
        embedding_dimension: int = 768,
        tpm_budget: int = 25000,
        http_client: httpx.Client | None = None,
        async_http_client: httpx.AsyncClient | None = None,
        max_retries: int = 4,
        base_retry_delay: float = 1.5,
        clock_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ValueError("GOOGLE_API_KEY is required for GeminiRestClient.")

        self._api_key = api_key
        self._chat_model = _normalize_model_path(chat_model)
        self._embedding_model = _normalize_model_path(embedding_model)
        self._embedding_dimension = embedding_dimension
        self._tpm_budget = max(0, tpm_budget)
        self._max_retries = max_retries
        self._base_retry_delay = base_retry_delay
        self._clock = clock_fn
        self._sleep = sleep_fn
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            timeout=httpx.Timeout(60.0, connect=10.0)
        )
        self._owns_async_client = async_http_client is None
        self._async_client = async_http_client
        # Sliding 60s window of (timestamp, tokens) for free-tier TPM pacing
        self._token_window: deque[tuple[float, int]] = deque()

    @property
    def chat_model(self) -> str:
        return self._chat_model

    @property
    def supports_tools(self) -> bool:
        return True

    @property
    def embedding_model(self) -> str:
        return self._embedding_model

    @property
    def embedding_dimension(self) -> int:
        return self._embedding_dimension

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    async def aclose(self) -> None:
        if self._owns_async_client and self._async_client is not None:
            await self._async_client.aclose()
            self._async_client = None

    def _get_async_client(self) -> httpx.AsyncClient:
        if self._async_client is None:
            self._async_client = httpx.AsyncClient(
                timeout=httpx.Timeout(60.0, connect=10.0)
            )
        return self._async_client

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

    def _throttle_tokens(self, tokens_needed: int) -> None:
        if self._tpm_budget <= 0:
            return

        while True:
            now = self._clock()
            while self._token_window and (now - self._token_window[0][0]) >= 60.0:
                self._token_window.popleft()

            used = sum(tok for _, tok in self._token_window)
            if used + tokens_needed <= self._tpm_budget or not self._token_window:
                self._token_window.append((now, tokens_needed))
                return

            oldest_ts = self._token_window[0][0]
            wait_seconds = max(0.05, 60.0 - (now - oldest_ts))
            logger.info("TPM budget reached (%s/%s); sleeping %.2fs", used, self._tpm_budget, wait_seconds)
            self._sleep(wait_seconds)

    def _post_with_retry(self, url: str, payload: dict) -> dict:
        last_error: Exception | None = None

        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(url, headers=self._headers(), json=payload)
            except httpx.RequestError as exc:
                last_error = exc
                if attempt < self._max_retries:
                    delay = min(30.0, self._base_retry_delay * (2**attempt))
                    logger.warning("Gemini network error (%s); retrying in %.1fs", exc, delay)
                    self._sleep(delay)
                    continue
                raise GeminiAPIError(f"Network error calling Gemini API: {exc}") from exc

            if response.status_code == 200:
                return response.json()

            if response.status_code in RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                retry_after = response.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    delay = min(60.0, float(retry_after))
                else:
                    delay = min(30.0, self._base_retry_delay * (2**attempt))
                logger.warning(
                    "Gemini HTTP %s; retrying in %.1fs (attempt %s/%s)",
                    response.status_code,
                    delay,
                    attempt + 1,
                    self._max_retries,
                )
                self._sleep(delay)
                continue

            error_detail = self._extract_error_message(response)
            raise GeminiAPIError(
                f"Gemini API request failed ({response.status_code}): {error_detail}",
                status_code=response.status_code,
            )

        raise GeminiAPIError(f"Gemini API request failed after retries: {last_error}")

    @staticmethod
    def _extract_error_message(response: httpx.Response) -> str:
        try:
            data = response.json()
            if isinstance(data, dict) and "error" in data:
                err = data["error"]
                if isinstance(err, dict):
                    return str(err.get("message") or err)
                return str(err)
        except Exception:
            pass
        return response.text[:300]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        url = f"{GEMINI_API_BASE}/{self._embedding_model}:batchEmbedContents"
        max_batch_tokens = min(self._tpm_budget, 20000) if self._tpm_budget > 0 else 20000

        batches: list[list[str]] = []
        current_batch: list[str] = []
        current_tokens = 0

        for text in texts:
            tok = estimate_tokens(text)
            if current_batch and (
                len(current_batch) >= MAX_BATCH_EMBED_ITEMS
                or current_tokens + tok > max_batch_tokens
            ):
                batches.append(current_batch)
                current_batch = []
                current_tokens = 0
            current_batch.append(text)
            current_tokens += tok

        if current_batch:
            batches.append(current_batch)

        all_vectors: list[list[float]] = []
        for batch in batches:
            batch_tokens = sum(estimate_tokens(t) for t in batch)
            self._throttle_tokens(batch_tokens)

            payload = {
                "requests": [
                    {
                        "model": self._embedding_model,
                        "content": {"parts": [{"text": item}]},
                        "taskType": "RETRIEVAL_DOCUMENT",
                        "outputDimensionality": self._embedding_dimension,
                    }
                    for item in batch
                ]
            }
            data = self._post_with_retry(url, payload)
            embeddings = data.get("embeddings", [])
            if len(embeddings) != len(batch):
                raise GeminiAPIError(
                    f"Expected {len(batch)} embeddings from Gemini, got {len(embeddings)}"
                )
            for item in embeddings:
                values = item.get("values")
                if not values:
                    raise GeminiAPIError("Gemini embedding response missing vector values")
                all_vectors.append(values)

        return all_vectors

    def embed_query(self, text: str) -> list[float]:
        if not text or not text.strip():
            raise ValueError("Query text cannot be empty.")

        url = f"{GEMINI_API_BASE}/{self._embedding_model}:embedContent"
        payload = {
            "model": self._embedding_model,
            "content": {"parts": [{"text": text}]},
            "taskType": "RETRIEVAL_QUERY",
            "outputDimensionality": self._embedding_dimension,
        }
        data = self._post_with_retry(url, payload)
        values = data.get("embedding", {}).get("values")
        if not values:
            raise GeminiAPIError("Gemini query embedding response missing vector values")
        return values

    @staticmethod
    def _build_chat_payload(
        system_prompt: str,
        user_message: str,
        temperature: float,
        history: list[dict[str, str]] | None = None,
        max_output_tokens: int | None = None,
    ) -> dict:
        contents: list[dict] = []
        for turn in history or []:
            role = "model" if turn.get("role") in ("assistant", "model") else "user"
            text = str(turn.get("content") or "").strip()
            if text:
                contents.append({"role": role, "parts": [{"text": text}]})
        contents.append({"role": "user", "parts": [{"text": user_message}]})

        gen_cfg: dict[str, object] = {"temperature": temperature}
        if max_output_tokens is not None:
            gen_cfg["maxOutputTokens"] = max_output_tokens

        return {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": gen_cfg,
        }

    def generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        history: list[dict[str, str]] | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        url = f"{GEMINI_API_BASE}/{self._chat_model}:generateContent"
        payload = self._build_chat_payload(
            system_prompt=system_prompt,
            user_message=user_message,
            temperature=temperature,
            history=history,
            max_output_tokens=max_output_tokens,
        )
        data = self._post_with_retry(url, payload)
        candidates = data.get("candidates") or []
        if not candidates:
            feedback = data.get("promptFeedback", {})
            raise GeminiAPIError(f"Gemini returned no candidates (feedback: {feedback})")

        parts = candidates[0].get("content", {}).get("parts") or []
        text_chunks = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
        answer = "\n".join(text_chunks).strip()
        if not answer:
            finish_reason = candidates[0].get("finishReason", "UNKNOWN")
            raise GeminiAPIError(f"Gemini returned empty text (finishReason={finish_reason})")
        return answer

    def generate_with_tools(
        self,
        system_prompt: str,
        contents: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        temperature: float = 0.2,
    ) -> ToolTurnResult:
        url = f"{GEMINI_API_BASE}/{self._chat_model}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "tools": [{"functionDeclarations": tools}],
            "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
            "generationConfig": {"temperature": temperature},
        }
        data = self._post_with_retry(url, payload)
        candidates = data.get("candidates") or []
        if not candidates:
            feedback = data.get("promptFeedback", {})
            raise GeminiAPIError(f"Gemini returned no candidates (feedback: {feedback})")

        parts = candidates[0].get("content", {}).get("parts") or []
        tool_calls: list[ToolCall] = []
        text_chunks: list[str] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if "functionCall" in part and isinstance(part["functionCall"], dict):
                fc = part["functionCall"]
                name = str(fc.get("name") or "").strip()
                raw_args = fc.get("args")
                args = dict(raw_args) if isinstance(raw_args, dict) else {}
                if name:
                    tool_calls.append(ToolCall(name=name, args=args))
            elif part.get("text"):
                text_chunks.append(str(part["text"]))

        text = "\n".join(text_chunks).strip() or None
        return ToolTurnResult(text=text, tool_calls=tool_calls, raw_parts=list(parts))

    async def stream_generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.2,
        history: list[dict[str, str]] | None = None,
    ) -> AsyncIterator[str]:
        url = f"{GEMINI_API_BASE}/{self._chat_model}:streamGenerateContent?alt=sse"
        payload = self._build_chat_payload(
            system_prompt=system_prompt,
            user_message=user_message,
            temperature=temperature,
            history=history,
        )
        async_client = self._get_async_client()

        for attempt in range(self._max_retries + 1):
            try:
                async with async_client.stream(
                    "POST", url, headers=self._headers(), json=payload
                ) as response:
                    if response.status_code == 200:
                        async for raw_line in response.aiter_lines():
                            line = raw_line.strip()
                            if not line or not line.startswith("data:"):
                                continue
                            data_str = line[5:].strip()
                            if not data_str or data_str == "[DONE]":
                                continue
                            try:
                                chunk = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            candidates = chunk.get("candidates") or []
                            if not candidates:
                                continue
                            parts = candidates[0].get("content", {}).get("parts") or []
                            for part in parts:
                                if isinstance(part, dict) and part.get("text"):
                                    yield str(part["text"])
                        return

                    body_bytes = await response.aread()
                    if (
                        response.status_code in RETRYABLE_STATUS_CODES
                        and attempt < self._max_retries
                    ):
                        retry_after = response.headers.get("Retry-After")
                        delay = (
                            min(60.0, float(retry_after))
                            if retry_after and retry_after.isdigit()
                            else min(30.0, self._base_retry_delay * (2**attempt))
                        )
                        await asyncio.sleep(delay)
                        continue

                    raise GeminiAPIError(
                        f"Gemini SSE stream failed ({response.status_code}): {body_bytes.decode('utf-8', 'ignore')[:300]}",
                        status_code=response.status_code,
                    )
            except httpx.RequestError as exc:
                if attempt < self._max_retries:
                    delay = min(30.0, self._base_retry_delay * (2**attempt))
                    await asyncio.sleep(delay)
                    continue
                raise GeminiAPIError(f"Network error streaming Gemini API: {exc}") from exc


_singleton_client: GeminiRestClient | None = None


def get_llm_client(settings: Settings | None = None) -> GeminiRestClient:
    """Return a shared GeminiRestClient instance configured from Settings."""
    global _singleton_client
    cfg = settings or get_settings()
    if _singleton_client is None:
        _singleton_client = GeminiRestClient(
            api_key=cfg.google_api_key,
            chat_model=cfg.gemini_chat_model,
            embedding_model=cfg.gemini_embedding_model,
            embedding_dimension=cfg.embedding_dimension,
            tpm_budget=cfg.embedding_tpm_budget,
        )
    return _singleton_client


def reset_llm_client() -> None:
    """Close and clear the cached client singleton (useful in tests)."""
    global _singleton_client
    if _singleton_client is not None:
        _singleton_client.close()
        _singleton_client = None


async def reset_llm_client_async() -> None:
    """Close sync and async HTTP clients on application shutdown."""
    global _singleton_client
    if _singleton_client is not None:
        await _singleton_client.aclose()
        _singleton_client.close()
        _singleton_client = None
