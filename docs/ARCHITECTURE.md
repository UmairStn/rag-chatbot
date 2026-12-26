# Architecture Overview

This document describes the **actual current architecture** of `chatbot-rag` as implemented in the repository.

## High-Level System

```text
┌────────────────────────────┐   Bearer JWT / X-API-Key        ┌──────────────────────────┐
│  Owner Admin Dashboard     │ ────────────────────────────────▶ │  FastAPI Backend (:8000) │
│  dashboard/ (:5173)        │   (separate hosted backend URL)    │  backend/api/main.py     │
└────────────────────────────┘                                    └────────────┬─────────────┘
                                                                               ▲
┌────────────────────────────┐   Origin-locked /api/v1/public/*                │
│  Customer Website          │ ────────────────────────────────────────────────┘
│  rag-chat-widget.umd.js    │   (zero API secrets in browser)
│  served from Nginx (:8080) │
└────────────────────────────┘
                                           ┌───────────────────────────────────┴───────────────────────────────────┐
                                           ▼                                                                       ▼
                          ┌─────────────────────────────────┐                                     ┌─────────────────────────────────┐
                          │  Resumable Async Ingestion      │                                     │  Multi-Turn Streaming RAG       │
                          │  POST /api/v1/ingest (202)      │                                     │  POST /api/v1/(public/)chat     │
                          │  ingest_runner.py + scraper.py  │                                     │  chatbot.py + llm_client.py     │
                          │  - SSRF + JS SPA fallback       │                                     │  - Expiring Fernet chat memory  │
                          │  - 15-page committed batches    │                                     │  - Conditional followup rewrite │
                          │  - Resume & chunk_hash reuse    │                                     │  - SQL HNSW+FTS + BM25 RRF/SSE  │
                          └────────────────┬────────────────┘                                     └────────────────┬────────────────┘
                                           │                                                                       │
                                           └───────────────────────────────┬───────────────────────────────────────┘
                                                                           ▼
                                                        ┌─────────────────────────────────────┐
                                                        │  PostgreSQL 16 + pgvector           │
                                                        │  tenants, api_keys, documents,      │
                                                        │  document_chunks (vector+tsvector), │
                                                        │  products, ingest_jobs, sessions    │
                                                        └─────────────────────────────────────┘
```

## Components

### 1. API Layer, Auth & Security (`backend/api/`, `backend/core/`)
- **`backend/api/main.py`**: Initializes FastAPI with `lifespan` checks, hourly expired-session cleanup (`_session_cleanup_loop`), tracked background ingestion task cleanup, `slowapi` rate-limit exception handling, `CORSMiddleware`, `public_widget_cors_middleware`, and deep `GET /health` checking Postgres + `pgvector`.
- **`backend/core/jwt_auth.py` & `backend/api/middleware/auth.py`**:
  - `require_admin_key`: Constant-time `hmac.compare_digest` check against master `Settings.api_key` **or** `Authorization: Bearer <ADMIN_JWT>` signed by `/api/v1/auth/login` for `/api/v1/admin/*` and `/api/v1/auth/me`.
  - `require_tenant_key` + `enforce_tenant_ownership`: Validates hashed `sk_live_...` keys from `api_keys` and blocks cross-tenant access (`403`).
  - `verify_widget_origin`: Validates `Origin`/`Referer` against `tenant.allowed_domains` for `/api/v1/public/*`.
- **`backend/core/ssrf.py`**: Blocks non-HTTP(S) schemes, embedded credentials, internal hostnames (`localhost`, `*.local`, `*.internal`, metadata endpoints), and private/loopback/link-local/IPv4-mapped IPv6 addresses across initial URLs, redirects, sitemaps, and optional Playwright subrequests.
- **`backend/core/crypto.py`**: Fernet (`cryptography`) app-layer encryption (`fernet:v1:` prefix) for `chat_messages.content`.
- **`backend/core/rate_limit.py`**: Per-IP and per-tenant `slowapi` rate limiting protecting Gemini quota.
- **`backend/core/security.py`**: `sk_live_...` key generation, SHA-256 hashing, and strict `Origin` domain/wildcard matching.
- **`backend/api/routes/`**: `auth.py` (`/api/v1/auth/login`, `/api/v1/auth/me`), `admin.py` (`/api/v1/admin/*` including tenant list, ingestion polling, decrypted analytics, lead status updates, & data wipe), `public.py` (`/api/v1/public/*` including SSE streaming & session clear), `ingest.py` (`202` async `/api/v1/ingest` + `GET /{job_id}`), and `chat.py` (`/api/v1/chat` with `session_id` + SSE `stream`).

### 2. Persistence & Migrations (`backend/db/`, `backend/repositories/`, `backend/migrations/`)
- **`backend/db/models.py`**: SQLAlchemy 2.0 ORM models for `tenants` (with `business_info`), `api_keys`, `ingest_jobs` (with `total_urls`, `pages_skipped`), `documents`, `document_chunks` (`Vector(768)` HNSW + generated `TSVECTOR` GIN + `chunk_hash` index), `products`, `chat_sessions` (with `expires_at` TTL), `chat_messages` (with `sources` + `feedback_score`), and `leads`.
- **`backend/db/session.py`**: Async SQLAlchemy `AsyncEngine` (`asyncpg`) and `get_db_session()` dependency.
- **`backend/repositories/rag_repository.py`**: `RAGRepository` protocol and `PostgresRAGRepository` handling tenant/API key management, resumable batch commits (`save_batch_pages`), `chunk_hash` embedding reuse, `ingest_jobs` progress tracking, encrypted expiring chat sessions, structured `products` queries, `leads` persistence, `feedback_score` updates, and SQL CTE hybrid retrieval (`pgvector` cosine + `tsvector` FTS RRF).
- **`backend/migrations/`**: Async Alembic migrations (`001_initial_schema.py`, `002_part4_session_ttl_and_job_progress.py`, `003_part6_leads_and_business_info.py`).

### 3. RAG & AI Services (`backend/services/`)
- **`llm_client.py`**: `EmbeddingProvider` and `ChatProvider` abstractions backed by `GeminiRestClient` using `httpx` directly against Gemini REST endpoints (`:batchEmbedContents`, `:embedContent`, `:generateContent`, `:streamGenerateContent?alt=sse`) with multi-turn `contents`, Gemini `functionDeclarations` tool calling (`generate_with_tools`), `RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY` task types, sliding-window TPM pacing, and `429`/5xx retries.
- **`agent_tools.py`**: Structured tools (`search_knowledge_base`, `search_products`, `get_business_info`, `capture_lead`) recording strictly grounded `citations` and verified `product_links`.
- **`scraper.py` & `js_renderer.py`**: SSRF-safe HTML-to-Markdown + JSON-LD (`Product`, `FAQPage`) extraction with bounded manual redirect validation (`_safe_get`), sitemap `<lastmod>` parsing, e-commerce URL noise filtering, and optional Playwright SPA fallback (`ENABLE_PLAYWRIGHT_FALLBACK`).
- **`chunker.py`**: Structure-aware Markdown heading splitter creating parent sections (~900 tokens) and overlapping child chunks (~300 tokens) with contextual headers plus structured JSON-LD chunks.
- **`indexer.py` & `ingest_runner.py`**: `ingest_runner.py` orchestrates resumable batch-committed background jobs (`INGEST_BATCH_SIZE=15`), `<lastmod>` / resume pre-filtering, live progress updates, and safe `force_reindex` watermark cleanup.
- **`chatbot.py`**: Fast-paths greetings, manages expiring encrypted `chat_sessions` / `chat_messages`, runs bounded agentic tool calling (`max_steps <= 3`) or conditional rewrite + Postgres hybrid search, and returns/streams grounded responses with `citations`, `product_links`, and `message_id`.

### 4. Widget (`widget/src/` → `widget/rag-chat-widget.umd.js`)
- Vite + TypeScript source (`config.ts`, `api.ts`, `storage.ts`, `format.ts`, `styles.ts`, `widget.ts`, `index.ts`) compiled to a single self-contained UMD bundle (`widget/rag-chat-widget.umd.js`).
- Served either directly by FastAPI (`GET /widget/rag-chat-widget.umd.js`) or by Nginx (`docker/widget.Dockerfile`, `docker/nginx.conf`).
- Mounts inside real Shadow DOM (`attachShadow({ mode: "open" })`), hydrates branding from `GET /api/v1/public/widget-config/{client_id}`, persists `session_id`, streams SSE tokens from `POST /api/v1/public/chat`, renders clickable product cards, and supports inline retry + session reset (`DELETE /api/v1/public/sessions/{session_id}`).

### 5. Owner-Only Admin Dashboard (`dashboard/src/`)
- React 19 + TypeScript + Tailwind v4 SPA (`LoginView`, `OverviewTab`, `IngestionTab`, `WidgetStudioTab`, `LeadsTab`) using strictly solid Black / White / Dark Blue surfaces with zero CSS gradients.
- Connects to any configured/hosted Backend API URL (`VITE_API_URL` default + editable at login), authenticates via `POST /api/v1/auth/login`, manages tenants, polls resumable crawl jobs, previews branding alongside generated `<script data-api-url="...">` snippets, views decrypted unanswered/downvoted questions, and marks leads contacted.
- Packaged for static Nginx serving in `docker/dashboard.Dockerfile` (`:${DASHBOARD_PORT:-5173}`).

## Remaining Roadmap Items

See [ROADMAP.md](ROADMAP.md) for the next planned phase (Production CI/CD & DevOps).
