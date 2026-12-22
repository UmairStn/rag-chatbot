# Focused Plan — Free-Tier Gemini REST Architecture & Upgraded RAG Pipeline

## Scope

This plan covers **only** the core AI + RAG fixes requested for this pass:

1. **Standardize on Gemini Free Tier via a clean provider interface + direct `httpx` REST API** (no `langchain==0.1.16`, no `google-genai` SDK lock-in, no hardcoded provider toggles or embedding mismatches).
2. **Upgrade the RAG pipeline** (HTML-to-Markdown + JSON-LD extraction → structure-aware parent–child + contextual chunking → batched/throttled Gemini embeddings → Hybrid Vector + BM25 RRF retrieval & parent expansion).
3. **Clear stale local vector data** (`backend/data/vector_db/`) instead of migrating/re-indexing old chunks.

> **Explicitly deferred to the next phase:** PostgreSQL + `pgvector` migration, per-tenant API keys / allowed-domain guard, async job queues, and rebuilding the `widget/` bundle. Existing `POST /ingest`, `POST /chat`, and ChromaDB `client_id` isolation remain working.

---

## 1. Clean Provider Interface & Free-Tier Gemini REST Client

### Dependencies ([backend/requirements.txt](file:///c:/Project/chatbot-rag/backend/requirements.txt))
- **Remove:** `langchain`, `langchain-community`, `langchain-core`, `langsmith`, `langchain-google-genai`, `langchain-openai` (removes `langchain==0.1.16`, `convert_system_message_to_human=True`, and OpenRouter branches).
- **Add / Keep:** `httpx`, `pydantic-settings`, `markdownify`, `rank-bm25`, `tiktoken`, `chromadb`, `fastapi`, `uvicorn`, `beautifulsoup4`, `pytest`, `pytest-asyncio`.

### Configuration ([backend/core/config.py](file:///c:/Project/chatbot-rag/backend/core/config.py) & [.env.template](file:///c:/Project/chatbot-rag/.env.template))
- Use `pydantic_settings.BaseSettings` reading root `.env` (validating `GOOGLE_API_KEY` on FastAPI startup via `lifespan`):
  - `GOOGLE_API_KEY`
  - `GEMINI_CHAT_MODEL` (default `"gemini-2.5-flash"`)
  - `GEMINI_EMBEDDING_MODEL` (default `"models/gemini-embedding-001"`)
  - `EMBEDDING_DIMENSION` (default `768`)
  - `EMBEDDING_TPM_BUDGET` (default `25000` — stays safely under free-tier 30k TPM)
  - `VECTOR_DB_PATH` (actually respected from `.env`)

### Provider Abstraction + Direct Gemini REST Client (`backend/services/llm_client.py`)
- Define minimal abstract interfaces (`EmbeddingProvider` and `ChatProvider`) so `indexer.py` and `chatbot.py` are decoupled from Google's HTTP details—making it trivial to plug in OpenAI, OpenRouter, or local Ollama later without rewriting RAG logic.
- Implement `GeminiRestClient` using a shared `httpx.Client` / `httpx.AsyncClient` against Gemini's REST API:
  - **Embeddings (`:batchEmbedContents` / `:embedContent`):**
    - `embed_documents(texts)` → `taskType="RETRIEVAL_DOCUMENT"`, `outputDimensionality=768`, batched up to 100 chunks per request.
    - `embed_query(text)` → `taskType="RETRIEVAL_QUERY"`, `outputDimensionality=768` (guaranteed identical model & dimension for indexing and querying).
  - **Chat (`:generateContent`):**
    - Sends `systemInstruction`, `contents`, and `generationConfig` cleanly.
  - **Free-Tier Quota Protection:**
    - Token-budget pacing between embedding batches (`EMBEDDING_TPM_BUDGET`) so large scrapes do not hit the ~30k tokens/min free-tier ceiling.
    - Automatic exponential backoff + `Retry-After` handling on HTTP `429` / `503`.
    - Store `embedding_model` and `embedding_dim` in Chroma collection metadata to detect mismatches immediately.

---

## 2. Upgraded RAG Pipeline ("Part 2" — Optimized for Free-Tier Quota)

### Stage 1 — Clean Extraction ([backend/services/scraper.py](file:///c:/Project/chatbot-rag/backend/services/scraper.py))
- Check `response.raise_for_status()` and handle failed/empty pages safely.
- **Before decomposing HTML:**
  - Extract `<title>` and `<meta name="description">`.
  - Extract `<script type="application/ld+json">` (`Product`, `Offer`, `FAQPage`, `Organization`) for structured product names, prices, currencies, and URLs.
  - Collect `<a href>` product links cleanly.
- **HTML → Clean Markdown:**
  - Decompose noise (`script`, `style`, `nav`, `footer`, `header`, `aside`, `noscript`)—cutting embedded token volume by ~50–70% on typical pages.
  - Convert main content (`<main>`/`<article>` or `<body>`) via `markdownify` (preserving `#` headings, lists, tables, and inline `[name](url)` links) instead of `get_text(separator=' ')`.
- Return a structured `ScrapedPage` dataclass (`url`, `title`, `markdown`, `json_ld_items`, `product_links`, `content_hash`).

### Stage 2 — Zero-LLM Structure-Aware Parent–Child + Contextual Chunking (`backend/services/chunker.py`)
- **0 LLM calls (100% local Python):**
  - Split Markdown by `#`, `##`, `###` headings into **parent sections** (~900 tokens).
  - Split large sections into **child chunks** (~250–350 tokens, ~40-token overlap) on paragraph/sentence boundaries.
  - Prepend `[Page: <title> | Section: <heading> | URL: <url>]` to every child chunk before embedding so chunks retain context without paying LLM summarization tokens.
  - Format JSON-LD structured items as dedicated product chunks (Name, Price, Currency, Availability, URL).

### Stage 3 — Safe Indexing & Content-Hash Deduplication ([backend/services/indexer.py](file:///c:/Project/chatbot-rag/backend/services/indexer.py))
- Validate `client_id` against `^[a-zA-Z0-9_-]+$` (prevents path traversal).
- Scrape & chunk **before** deleting old data when `force_reindex=True`, and reject empty scrapes gracefully.
- Store `content_hash` per `source_url` in Chroma metadata so incremental re-runs skip unchanged pages (saving free-tier embedding quota).
- Store `parent_text`, `source_url`, `page_title`, `section_title`, and section/page-relevant `product_links` in Chroma metadata.

### Stage 4 — Local Hybrid Search + Reranking + 1-Call Grounded Answer ([backend/services/chatbot.py](file:///c:/Project/chatbot-rag/backend/services/chatbot.py))
- **Remove all hardcoded domain hacks:** Delete `_is_store_info_query` (fixes the `"about"`/`"shop"` hijack), `"Price: Rs X,XXX"` prompt hardcode, `"power bank"` token hardcode, and dead URL regex functions.
- **Fast greeting check:** Short greetings/thanks respond naturally without spending embedding or search calls.
- **Hybrid Retrieval + Local Rerank (0 extra LLM calls):**
  1. Run 1 dense vector query in Chroma (`k=15`, using `embed_query` with `RETRIEVAL_QUERY`) filtered by `client_id`.
  2. Score tenant chunks locally with **BM25 (`rank_bm25`)** for exact SKU/model/name/price matches.
  3. Fuse rankings with **Reciprocal Rank Fusion (RRF)** (`score = sum(1 / (60 + rank))`), deduplicate by `(source_url, section_title)`, and apply a relevance cutoff.
  4. Expand top 4–5 matched child chunks to their **`parent_text`** so Gemini sees complete specs/details.
- **Single Grounded Flash Call:**
  - Send top parent sections + user query to Gemini (`gemini-2.5-flash`) with strict grounding instructions (no hallucinated links, honest fallback if context doesn't answer the question).
  - Return `(answer, product_links)` preserving [ChatResponse](file:///c:/Project/chatbot-rag/backend/api/models/schemas.py) with verified links extracted directly from the retrieved chunks.

---

## 3. Data Cleanup & Verification

- **Clear old test data:** Delete stale `backend/data/vector_db/` (`chroma.sqlite3` and `shop_001/`) so the next `/ingest` builds clean, dimension-matched collections.
- **Automated Unit Tests (`backend/tests/` with `pytest`, mocked HTTP & Gemini JSON responses — no live API calls):**
  - `test_llm_client.py`: Verifies `batchEmbedContents` chunking, `RETRIEVAL_DOCUMENT` vs `RETRIEVAL_QUERY`, TPM throttling, and `429` retry handling.
  - `test_scraper.py`: HTML-to-Markdown heading/link preservation, JSON-LD extraction, and HTTP error handling.
  - `test_chunker.py`: Parent–child splitting, contextual headers, and empty-input safety.
  - `test_retrieval_and_chat.py`: Hybrid Vector + BM25 RRF fusion, parent expansion, removal of `"about"` bug, and `/ingest` + `/chat` API route tests.
- **Manual Testing:** No automatic Docker build/startup or live server testing will be run after implementation—you will run Docker and live tests manually.
