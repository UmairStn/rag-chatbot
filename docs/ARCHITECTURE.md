# Architecture Overview

This document describes the **actual current architecture** of `chatbot-rag` as implemented in the repository.

## High-Level System

```text
┌────────────────────────────┐         POST {apiUrl}/chat          ┌──────────────────────────┐
│  Host Website              │ ──────────────────────────────────▶ │  FastAPI Backend (:8000) │
│  rag-chat-widget.umd.js    │   (currently expects :3000 proxy    │  backend/api/main.py     │
│  served from Nginx (:8080) │    or future domain-locked route)   └────────────┬─────────────┘
└────────────────────────────┘                                                  │
                                           ┌────────────────────────────────────┴───────────────────────────────────┐
                                           ▼                                                                        ▼
                          ┌─────────────────────────────────┐                                     ┌─────────────────────────────────┐
                          │  Ingestion Pipeline             │                                     │  Hybrid RAG Pipeline            │
                          │  POST /ingest                   │                                     │  POST /chat                     │
                          │  scraper -> chunker -> indexer  │                                     │  chatbot.py + llm_client.py     │
                          │  - HTML -> Markdown + JSON-LD   │                                     │  - Query embed (RETRIEVAL_QUERY)│
                          │  - Heading Parent-Child chunks  │                                     │  - Vector + BM25 RRF fusion     │
                          │  - Batch Gemini embed + TPM cap │                                     │  - Parent expansion + 1 Flash   │
                          └────────────────┬────────────────┘                                     └────────────────┬────────────────┘
                                           │                                                                       │
                                           └───────────────────────────────┬───────────────────────────────────────┘
                                                                           ▼
                                                        ┌─────────────────────────────────────┐
                                                        │  Local ChromaDB (per-client dir)    │
                                                        │  backend/data/vector_db/<client_id> │
                                                        └─────────────────────────────────────┘
```

## Components

### 1. API Layer (`backend/api/`)
- **`backend/api/main.py`**: Initializes FastAPI with `lifespan` startup checks, `CORSMiddleware` from `Settings.allowed_origins_list`, `/ingest` and `/chat` routers, `/health`, `/`, and safe error handlers.
- **`backend/api/middleware/auth.py`**: Reads `X-API-Key` and validates it against `Settings.api_key` using constant-time `hmac.compare_digest`.
- **`backend/api/models/schemas.py`**: Pydantic models (`IngestRequest`, `IngestResponse`, `ChatRequest`, `ChatResponse`, `ErrorResponse`).
- **`backend/api/routes/ingest.py`**: `POST /ingest` — calls `index_website_data()`.
- **`backend/api/routes/chat.py`**: `POST /chat` — calls `get_chatbot_response()`.

### 2. Core & Validation (`backend/core/`)
- **`backend/core/config.py`**: `pydantic_settings.BaseSettings` loading root `.env` (Gemini chat/embedding models, `EMBEDDING_DIMENSION`, `EMBEDDING_TPM_BUDGET`, `VECTOR_DB_PATH`).
- **`backend/core/validation.py`**: Strict `client_id` regex validation (`^[a-zA-Z0-9_-]{1,64}$`) preventing path traversal.

### 3. RAG & AI Services (`backend/services/`)
- **`llm_client.py`**: `EmbeddingProvider` and `ChatProvider` abstractions backed by `GeminiRestClient` using `httpx` directly against Gemini REST endpoints (`:batchEmbedContents`, `:embedContent`, `:generateContent`). Enforces consistent `RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY` task types, sliding-window TPM pacing, and `429`/5xx retries.
- **`scraper.py`**: Parses pages into `ScrapedPage` objects—extracting `<title>`, `<meta description>`, `<script type="application/ld+json">` (`Product`, `FAQPage`), and normalized product URLs before removing boilerplate and converting HTML to clean Markdown.
- **`chunker.py`**: Structure-aware Markdown heading splitter creating parent sections (~900 tokens) and overlapping child chunks (~300 tokens) with contextual headers (`[Page | Section | URL]`) plus structured JSON-LD chunks.
- **`indexer.py`**: Stores `embedding_model` and `embedding_dim` metadata on the tenant's ChromaDB collection, skips unchanged pages via `content_hash`, and scrapes/chunks before replacing live data on `force_reindex=True`.
- **`chatbot.py`**: Fast-paths simple greetings, verifies embedding model/dimension compatibility, fuses dense Chroma vector results with local pure-Python BM25 scores via Reciprocal Rank Fusion (RRF), deduplicates & expands hits to parent sections, and generates one grounded Gemini response with verified `product_links`.

### 4. Widget (`widget/rag-chat-widget.umd.js`)
- Self-contained IIFE script served by Nginx (`docker/widget.Dockerfile`, `docker/nginx.conf`).
- Reads `window.RAGChatBot` (`apiUrl`, `clientId`) and calls `POST {apiUrl}/chat` without an `X-API-Key`.

## Remaining Roadmap Items

See [ROADMAP.md](ROADMAP.md) for the next planned phases (PostgreSQL + `pgvector` migration, per-tenant keys + domain-locked public widget endpoint, async ingestion queue, session memory, and Shadow DOM widget rebuild).
