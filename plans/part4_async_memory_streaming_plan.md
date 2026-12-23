# Part 4 Implementation Plan — Async Resumable Ingestion, Encrypted Expiring Memory, Streaming & Lifecycle APIs

**Status:** Draft for approval  
**Scope:** Part 4 of [MASTER_PLAN.md](file:///c:/Project/chatbot-rag/plans/MASTER_PLAN.md) (`MASTER_PLAN.md` remains untouched)  
**Builds On:** Part 2 PostgreSQL + `pgvector` schema & Part 3 multi-tenant auth, SSRF guard, and rate limiting

---

## 1. Goals & Design Principles

1. **Non-blocking, Batch-Committed, Resumable Async Ingestion (`202 Accepted`):**
   - Move scraping, chunking, and embedding into tracked background tasks (`ingest_jobs`: `pending` → `running` → `completed` / `failed`).
   - Process large websites (e.g., 100–500+ e-commerce pages) in **batches of 10–20 pages** (`INGEST_BATCH_SIZE=15`), committing each batch to Postgres and updating live progress (`total_urls`, `pages_scraped`, `pages_skipped`, `chunks_indexed`, `progress_percent`) for progress-bar polling (`GET /api/v1/ingest/{job_id}`).
   - **Resume from where it stopped:** If a 500-page job fails or stops at page 240, re-running ingestion for that site skips the 240 already-committed pages **before scraping or embedding** (unless `force_reindex=True` or sitemap `<lastmod>` is newer) and continues straight from page 241.
   - Cut e-commerce waste via expanded noise URL filters, configurable `max_urls` / `include_paths` / `exclude_paths`, sitemap `<lastmod>` checks, and cross-page boilerplate vector reuse.
2. **Cost-Efficient Multi-Turn Memory with Auto-Expiration & Encryption:**
   - Persist sessions in `chat_sessions` + `chat_messages` with a **bounded sliding window** (last 6 messages / 3 turns).
   - Use **conditional query rewriting** (skip LLM rewrite on Turn 1, greetings, and standalone queries; only rewrite ambiguous follow-ups like *"how much is the second one?"*).
   - Enforce **`expires_at` session TTL** (`SESSION_TTL_HOURS`, default `24h`) + periodic background cleanup task + manual session clear endpoint.
   - Encrypt `chat_messages.content` at the application layer using **Fernet (`cryptography`)** with `CHAT_ENCRYPTION_KEY`.
3. **Real-Time SSE Token Streaming:** Support `stream: true` on `/api/v1/chat` and `/api/v1/public/chat` via Gemini `:streamGenerateContent?alt=sse` while keeping JSON `ChatResponse` as the default when `stream: false`.
4. **Optional Playwright Fallback for JS SPAs:** Keep fast static `httpx` scraping as default, with an optional Playwright headless fallback (`ENABLE_PLAYWRIGHT_FALLBACK=False` by default) gated by SSRF rules.
5. **Deep `/health` & Tenant Data Lifecycle APIs:** Verify Postgres + `pgvector` readiness in `/health` and add `GET /api/v1/admin/tenants`, `DELETE /api/v1/admin/tenants/{client_id}/data`, and `DELETE /api/v1/public/sessions/{session_id}`.
6. **100% Offline `pytest` Coverage:** All new features remain testable offline via `InMemoryRAGRepository`, mocked Gemini SSE streams, and FastAPI dependency overrides.

---

## 2. Dependencies, Config & Database Migration

### 2.1 Python Dependencies (`backend/requirements.txt`)
- **Add:** `cryptography>=43.0.0` (Fernet symmetric encryption for chat history).
- **Optional (documented, not required for core container):** `playwright>=1.48.0` (gated by `ENABLE_PLAYWRIGHT_FALLBACK` and Docker build arg `INSTALL_PLAYWRIGHT=false` so image size stays lean unless enabled).

### 2.2 Configuration (`backend/core/config.py`, `.env.template`)
- `ingest_batch_size: int` (`INGEST_BATCH_SIZE`, default `15` pages committed per batch)
- `max_ingest_urls: int` (`MAX_INGEST_URLS`, default `250` hard server cap per job)
- `session_ttl_hours: int` (`SESSION_TTL_HOURS`, default `24`)
- `session_cleanup_interval_seconds: int` (`SESSION_CLEANUP_INTERVAL_SECONDS`, default `3600`)
- `chat_history_window: int` (`CHAT_HISTORY_WINDOW`, default `6` messages / 3 turns)
- `chat_encryption_key: str` (`CHAT_ENCRYPTION_KEY`, optional Fernet base64 key; when set, encrypts all `chat_messages.content` with `"fernet:v1:"` prefix)
- `enable_playwright_fallback: bool` (`ENABLE_PLAYWRIGHT_FALLBACK`, default `False`)

### 2.3 Alembic Migration (`backend/migrations/versions/002_part4_session_ttl_and_job_progress.py` + `backend/db/models.py`)
- **`chat_sessions`:** Add `expires_at` (`DateTime(timezone=True)`, nullable=False) + index `ix_chat_sessions_expires_at`.
- **`ingest_jobs`:** Add `total_urls` (`Integer`, default `0`) and `pages_skipped` (`Integer`, default `0`) so `GET /api/v1/ingest/{job_id}` can report exact progress percentages (`(pages_scraped + pages_skipped) / total_urls`).

---

## 3. Encrypted Expiring Memory & Repository Extensions

### 3.1 Message Encryption (`backend/core/crypto.py`)
- Wrap `cryptography.fernet.Fernet`:
  - `encrypt_text(plaintext: str, key: str) -> str`: returns `"fernet:v1:" + token` when `key` is configured, or plaintext when `key` is unset (logs startup warning if unset).
  - `decrypt_text(stored: str, key: str) -> str`: decrypts `"fernet:v1:"` payloads; gracefully returns legacy unprefixed strings if key was enabled later; raises clear error on invalid key.

### 3.2 Repository Additions (`backend/repositories/rag_repository.py` + `backend/tests/fakes.py`)
- **Resumable Batch Ingest & Progress:**
  - `find_active_ingest_job(tenant_id, source_urls) -> IngestJobRecord | None` (prevents duplicate concurrent scrapes burning double Gemini quota).
  - `create_ingest_job(tenant_id, source_urls, use_sitemap, force_reindex, total_urls=0) -> IngestJobRecord`
  - `update_ingest_job_progress(job_id, *, status=None, total_urls=None, pages_scraped=None, pages_skipped=None, chunks_indexed=None, error_message=None, started_at=None, completed_at=None)`
  - `get_ingest_job(tenant_id, job_id) -> IngestJobRecord | None`
  - `get_document_resume_state(tenant_id) -> dict[str, tuple[str, datetime]]` (returns `{source_url: (content_hash, updated_at)}` for pre-scrape resume & `<lastmod>` skipping).
  - `save_batch_pages(tenant_id, pages, chunks_by_url, embedding_model, embedding_dim) -> int` (commits one batch of 10–20 pages atomically into `documents`, `document_chunks`, and `products`).
  - `get_embeddings_by_chunk_hashes(...)`: check both `chunk_hash` (full enriched chunk) and optional `body_hash` / exact boilerplate `chunk_text` reuse across product pages when safe.
  - `delete_stale_documents(tenant_id, older_than: datetime) -> int` (cleans up removed URLs after a full `force_reindex` finishes).
- **Expiring Encrypted Chat Memory:**
  - `get_or_create_chat_session(tenant_id, external_session_id, ttl_hours) -> ChatSessionRecord` (ignores expired sessions where `expires_at <= now()`, creates fresh or extends `expires_at`).
  - `get_recent_chat_messages(tenant_id, session_id, limit=6) -> list[ChatHistoryTurn]` (decrypts content).
  - `append_chat_turn(tenant_id, session_id, user_text, assistant_text, sources, product_links)` (encrypts content before saving).
  - `delete_chat_session(tenant_id, external_session_id) -> bool`
  - `purge_expired_sessions() -> int` (`DELETE FROM chat_sessions WHERE expires_at <= now()`, cascading to `chat_messages`).
- **Tenant Lifecycle & Health:**
  - `list_tenants(limit=50, offset=0) -> list[TenantSummary]` (with document/chunk counts).
  - `delete_tenant_data(client_id) -> dict` (deletes `documents`, `document_chunks`, `products`, `ingest_jobs`, `chat_sessions` for tenant while preserving `tenants` & `api_keys`).
  - `check_health() -> tuple[bool, bool]` (`(db_ok, pgvector_ok)`).

---

## 4. Resumable Batch Ingestion Worker & Optional JS Fallback

### 4.1 E-Commerce URL Filtering & Controls (`backend/api/models/schemas.py`, `scraper.py`)
- Extend `IngestRequest` with optional controls (all backward-compatible):
  - `max_urls: int = 100` (clamped by `Settings.max_ingest_urls`)
  - `include_paths: list[str] | None = None`
  - `exclude_paths: list[str] | None = None`
  - `resume: bool = True` (skips URLs already committed in `documents` from interrupted/previous runs when `force_reindex=False` and sitemap `<lastmod>` is not newer)
  - `render_js: bool = False` (uses Playwright fallback only if `ENABLE_PLAYWRIGHT_FALLBACK=True`)
- Expand `SKIP_URL_PATTERNS` in [scraper.py](file:///c:/Project/chatbot-rag/backend/services/scraper.py) to drop common e-commerce noise (`/cart`, `/checkout`, `/account`, `/login`, `/register`, `/wishlist`, `/search`, `?page=`, `?currency=`, `?orderby=`, `?add-to-cart=`).
- Parse optional `<lastmod>` timestamps from `sitemap.xml` alongside `<loc>`.

### 4.2 Batch-Committed Background Runner (`backend/services/ingest_runner.py` + `backend/api/routes/ingest.py`)
- `POST /api/v1/ingest` (and deprecated `/ingest`):
  1. Authenticates tenant (`require_tenant_key` + `enforce_tenant_ownership`) and validates initial URL(s) (`validate_safe_urls`).
  2. Checks `find_active_ingest_job` — if identical URLs are already `pending`/`running`, returns `202 Accepted` with the existing `job_id`.
  3. Creates `IngestJob(status="pending")` and launches a tracked background task opening its **own** `AsyncSession` (`get_session_factory()`) so the request session can close immediately.
  4. Returns HTTP **`202 Accepted`** with `IngestAcceptedResponse(status="pending", job_id=..., client_id=..., message=...)`.
- **Background Worker Pipeline (`run_ingest_job`):**
  1. Marks job `running` (`started_at = now()`).
  2. Discovers target URLs (explicit URLs or sitemap + `<lastmod>`), applies `include_paths`/`exclude_paths`, `SKIP_URL_PATTERNS`, and SSRF check, then sets `total_urls`.
  3. **Resume / `<lastmod>` pre-filter (0 scrape & 0 embedding calls):**
     - If `resume=True` and `not force_reindex` (and existing embedding model/dim match): skips URLs already present in `documents` whose `<lastmod>` is missing or `<= document.updated_at`, incrementing `pages_skipped` immediately!
  4. Loops over remaining URLs in batches of `INGEST_BATCH_SIZE` (default `15`):
     - Scrapes batch (`httpx`, plus optional Playwright fallback if enabled & needed).
     - Checks page `content_hash` for any non-skipped URLs.
     - Chunks batch, checks `chunk_hash` / boilerplate vector reuse, and calls `embed_documents` only for missing vectors.
     - Commits batch atomically via `save_batch_pages(...)` and updates `ingest_jobs` (`pages_scraped`, `pages_skipped`, `chunks_indexed`) after **every** batch!
  5. On `force_reindex=True` (when model/dim match): uses a `reindex_watermark` timestamp and deletes stale documents older than the watermark after the final batch (if model/dim changed, clears old mismatched documents before committing batch 1).
  6. Marks job `completed` (or `failed` with `error_message` while **keeping all previously committed batches** so the next run resumes cleanly from the failed batch!).
- **`GET /api/v1/ingest/{job_id}`:**
  - Authenticated via `require_tenant_key`; returns `IngestJobStatusResponse` (`job_id`, `status`, `total_urls`, `pages_scraped`, `pages_skipped`, `chunks_indexed`, `progress_percent`, `error_message`, `started_at`, `completed_at`).
- Graceful shutdown in `api/main.py` `lifespan`: cancels/awaits active background tasks and the hourly `purge_expired_sessions` loop cleanly.

### 4.3 Optional Playwright SPA Fallback (`backend/services/js_renderer.py`)
- When `ENABLE_PLAYWRIGHT_FALLBACK=True` (or `render_js=True` and enabled):
  - `scraper.py` fetches with fast `httpx` first and only invokes headless Chromium if Markdown is sparse (`< 200` chars) or SPA shells (`#root`, `#__next`) are detected.
  - Intercepts Chromium requests via `page.route("**/*", ...)` to enforce `validate_safe_url()` on subrequests/redirects too.

---

## 5. Multi-Turn RAG, Conditional Rewrite & SSE Streaming

### 5.1 Gemini Client Multi-Turn & Streaming (`backend/services/llm_client.py`)
- Extend `ChatProvider` / `GeminiRestClient`:
  - `generate(system_prompt, user_message, temperature=0.2, history=None, max_output_tokens=None)` — maps `history` into Gemini `contents` (`user` / `model` roles).
  - `async def stream_generate(system_prompt, user_message, temperature=0.2, history=None) -> AsyncIterator[str]` — calls `:streamGenerateContent?alt=sse` via `httpx.AsyncClient` and yields incremental text deltas (with `429`/5xx retry before stream starts).

### 5.2 History-Aware Chatbot Pipeline (`backend/services/chatbot.py`)
1. Validate `client_id` & non-empty `user_query`.
2. Load/create `chat_session` (`session_id = request.session_id or uuid4()`) and fetch last `CHAT_HISTORY_WINDOW` (6) decrypted turns.
3. Greeting fast-path (`_is_simple_greeting`): responds immediately and persists encrypted turn without embedding/LLM calls.
4. **Conditional Query Rewrite:**
   - Only run a short `max_output_tokens=64` rewrite call when `history` is non-empty **and** `_needs_contextual_rewrite(user_query)` detects referential/short follow-ups (`<= 8` words or pronouns/ordinals like `"it"`, `"that"`, `"this"`, `"they"`, `"second"`, `"first"`, `"price"`).
   - Otherwise embed `user_query` directly (**0 extra LLM calls**).
5. Run `hybrid_search_candidates()` + `fuse_and_expand_results()` using the contextualized query.
6. **Non-streaming (`stream=False`):** Call `generate(..., history=history)`, encrypt & persist turn, return `(answer, product_links, session_id)`.
7. **Streaming (`stream=True`):** Yield SSE events:
   - `event: meta` (`session_id`, `product_links`)
   - `event: token` (`text` delta)
   - `event: done` (`session_id`, `answer`, `product_links`) after encrypting & saving the completed turn to `chat_messages`.

---

## 6. Tenant Lifecycle & Deep `/health` Endpoints

- **`GET /health` (`backend/api/main.py`):**
  - Calls `check_health()` dependency (executes `SELECT 1` and verifies `pg_extension` has `vector`).
  - Returns `200 OK` (`{"status": "healthy", "database": "connected", "pgvector": "enabled", ...}`) or `503 Service Unavailable` if Postgres/`pgvector` is down.
- **`GET /api/v1/admin/tenants` (`admin.py`):** Paginated list of tenants with document and chunk counts.
- **`DELETE /api/v1/admin/tenants/{client_id}/data` (`admin.py`):** Deletes all documents, chunks, products, ingest jobs, and chat sessions for `client_id` (retaining tenant + API keys).
- **`DELETE /api/v1/public/sessions/{session_id}` (`public.py`):** Domain-guarded (`verify_widget_origin`) endpoint letting a widget visitor clear their own session immediately.

---

## 7. Documentation & Offline Verification Plan

1. **Docs:** Update [API_AND_WIDGET.md](file:///c:/Project/chatbot-rag/docs/API_AND_WIDGET.md), [ARCHITECTURE.md](file:///c:/Project/chatbot-rag/docs/ARCHITECTURE.md), and [README.md](file:///c:/Project/chatbot-rag/README.md) with `202` async resumable batch ingest + progress polling, `session_id` + `stream=true` SSE format, `CHAT_ENCRYPTION_KEY`, `SESSION_TTL_HOURS`, and lifecycle endpoints.
2. **Offline Tests (`backend/tests/`):**
   - `test_crypto_and_sessions.py`: Fernet roundtrip encryption (verifying stored rows start with `fernet:v1:` and contain no plaintext), `expires_at` TTL expiration & `purge_expired_sessions()`, and `DELETE /api/v1/public/sessions/{session_id}`.
   - `test_ingest_resumable.py`: Multi-batch ingestion (e.g., 25 URLs with `batch_size=10`), live progress tracking (`total_urls`, `pages_scraped`, `progress_percent`), simulated mid-job failure at batch 2 preserving batch 1's committed docs/chunks, and re-running `resume=True` skipping batch 1 (`pages_skipped=10`, 0 duplicate embeddings) and completing from batch 2!
   - `test_retrieval_and_chat.py`: Multi-turn follow-up test (*"how much is the second one?"* triggers conditional rewrite while Turn 1 & standalone queries skip rewrite = 0 extra calls), `session_id` tenant isolation, and SSE streaming chunks + persistence.
   - `test_api_routes.py`: `POST /api/v1/ingest` returning `202 Accepted` + `job_id`, duplicate-job deduplication, `GET /api/v1/ingest/{job_id}` polling, `GET /api/v1/admin/tenants`, `DELETE /api/v1/admin/tenants/{client_id}/data`, and `/health` returning `200` vs `503`.
   - `test_db_models.py`: Verify `expires_at` on `chat_sessions`, `total_urls` / `pages_skipped` on `ingest_jobs`, and `002_part4_session_ttl_and_job_progress.py` Alembic migration chain.
