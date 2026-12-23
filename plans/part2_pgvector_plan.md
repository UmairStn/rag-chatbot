# Part 2 Implementation Plan — PostgreSQL + `pgvector` Migration (Solution 1)

**Status:** Draft for approval  
**Scope:** Part 2 of [MASTER_PLAN.md](file:///c:/Project/chatbot-rag/plans/MASTER_PLAN.md) (`MASTER_PLAN.md` remains untouched)  
**Architecture:** Unified Async PostgreSQL (`pgvector/pgvector:pg16`) + SQLAlchemy 2.0 (`asyncpg`) + Alembic + Repository Pattern

---

## 1. Goals & Non-Breaking Guarantees

1. **Replace per-tenant local ChromaDB directories** (`backend/data/vector_db/<client_id>/`) with a single ACID PostgreSQL + `pgvector` database scoped strictly by `tenant_id`.
2. **Preserve Part 1's free-tier Gemini cost optimizations & add chunk-level embedding reuse:**
   - Keep `scraper.py` (HTML-to-Markdown + JSON-LD), `chunker.py` (0-LLM parent–child + contextual headers), and `llm_client.py` (`GeminiRestClient` TPM pacing + `429` retries) untouched.
   - Keep page-level `content_hash` skip logic **and** add `chunk_hash` vector reuse so minor page edits only embed changed chunks.
   - Keep 0-LLM hybrid search (Vector + Keyword RRF + parent expansion) inside Postgres + lightweight top-K Python BM25 re-ranking.
3. **Zero breaking changes to existing API contracts or offline tests:**
   - `POST /ingest`, `POST /chat`, `GET /health`, `X-API-Key` auth, and all Pydantic models in `backend/api/models/schemas.py` keep their exact paths and payloads (route versioning & per-tenant keys stay scoped to Part 3).
   - `pytest` continues to run **100% offline without Docker** via an in-memory `RAGRepository` implementation.

---

## 2. Infrastructure, Dependencies & Configuration

### 2.1 Docker Compose (`docker/docker-compose.yml`)
- Add `postgres` service using image `pgvector/pgvector:pg16`:
  - Environment from `.env` (`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`).
  - Expose port `${POSTGRES_PORT:-5432}:5432` so local Python (`alembic` / `uvicorn`) can also reach it at `localhost:5432`.
  - Persistent named volume `postgres_data:/var/lib/postgresql/data`.
  - Healthcheck: `pg_isready -U ${POSTGRES_USER:-chatbot} -d ${POSTGRES_DB:-chatbot_rag}`.
- Update `backend` service:
  - Add `depends_on: postgres: { condition: service_healthy }`.
  - Inject `DATABASE_URL` (pointing to `@postgres:5432/...` inside the Compose network).
  - Run `alembic upgrade head` on container startup before `uvicorn api.main:app` (so `docker compose up --build` works with zero manual migration steps).
  - Remove the `../backend/data/vector_db:/app/backend/data/vector_db` bind mount and remove the unused `backend_vector_db:` volume.
- Keep `widget` service unchanged (serves `widget/*.umd.js` on port `8080`).

### 2.2 Environment & Settings (`backend/core/config.py`, `.env.template`)
- Add typed settings to `Settings`:
  - `database_url: str` (`DATABASE_URL`, default `"postgresql+asyncpg://chatbot:chatbot@localhost:5432/chatbot_rag"`)
  - `db_pool_size: int` (`DB_POOL_SIZE`, default `5`)
  - `db_max_overflow: int` (`DB_MAX_OVERFLOW`, default `10`)
  - `db_echo: bool` (`DB_ECHO`, default `False`)
- Keep `vector_db_path` unused/optional or remove cleanly once Chroma references are gone; update `.env.template` with Postgres defaults and remove Chroma telemetry flags.

### 2.3 Python Dependencies (`backend/requirements.txt`)
- **Remove:** `chromadb>=0.5.23` (and `rank-bm25>=0.2.2` since `chatbot.py` uses pure-Python `compute_bm25_scores`).
- **Add:**
  - `sqlalchemy[asyncio]>=2.0.35`
  - `asyncpg>=0.30.0`
  - `pgvector>=0.3.6`
  - `alembic>=1.14.0`
  - `greenlet>=3.1.0`

---

## 3. Database Schema & Migrations (`backend/db/` + `backend/migrations/`)

### 3.1 Async Engine & Session (`backend/db/session.py`)
- Create lazy/singleton `AsyncEngine` (`create_async_engine`) and `async_sessionmaker[AsyncSession]` (`expire_on_commit=False`).
- Expose `get_db_session()` async generator for FastAPI `Depends(...)` and `dispose_db_engine()` called inside `api/main.py` `lifespan` shutdown.

### 3.2 Relational + Vector ORM Models (`backend/db/models.py`)
All tenant-owned tables carry `tenant_id` (`UUID`, `FK -> tenants.id`, `ON DELETE CASCADE`) and strict indexes:

| Table | Key Columns | Purpose & Indexes |
| :--- | :--- | :--- |
| `tenants` | `id` (UUID PK), `slug` (unique, `client_id`), `name`, `allowed_domains` (JSONB), `widget_config` (JSONB), `is_active`, `created_at`, `updated_at` | Core tenant record; auto-provisioned by `slug` on `/ingest` until Part 3/7 onboarding is added |
| `api_keys` | `id` (UUID PK), `tenant_id` (FK), `key_prefix`, `key_hash` (unique), `name`, `is_active`, `last_used_at`, `created_at` | Ready for Part 3 hashed `sk_...` tenant keys |
| `ingest_jobs` | `id` (UUID PK), `tenant_id` (FK), `source_urls` (JSONB), `use_sitemap`, `force_reindex`, `status`, `pages_scraped`, `chunks_indexed`, `error_message`, `started_at`, `completed_at`, `created_at` | Records ingestion runs now; powers Part 4 async job queue & status polling |
| `documents` | `id` (UUID PK), `tenant_id` (FK), `source_url`, `title`, `description`, `content_hash`, `embedding_model`, `embedding_dim`, `created_at`, `updated_at` | `UNIQUE(tenant_id, source_url)` for page-level skip & embedding model/dimension checks |
| `document_chunks` | `id` (UUID PK), `tenant_id` (FK), `document_id` (FK), `chunk_index`, `chunk_hash`, `enriched_text`, `parent_text`, `page_title`, `section_title`, `product_links` (JSONB), `embedding` (`Vector(768)`), `search_vector` (`TSVECTOR` generated column) | `HNSW` index (`vector_cosine_ops`) on `embedding`, `GIN` index on `search_vector`, index on `(tenant_id, chunk_hash)` for embedding reuse |
| `products` | `id` (UUID PK), `tenant_id` (FK), `document_id` (FK), `name`, `sku`, `price`, `currency`, `availability`, `url`, `description`, `raw_json_ld` (JSONB), `created_at`, `updated_at` | Stores structured `Product` items extracted from `ScrapedPage.json_ld_items` |
| `chat_sessions` | `id` (UUID PK), `tenant_id` (FK), `external_session_id`, `metadata` (JSONB), `created_at`, `updated_at` | Ready for Part 4 multi-turn memory |
| `chat_messages` | `id` (UUID PK), `tenant_id` (FK), `session_id` (FK), `role`, `content`, `sources` (JSONB), `product_links` (JSONB), `feedback_score`, `created_at` | Ready for Part 4 history & Part 6 feedback |

### 3.3 Alembic Setup (`backend/alembic.ini`, `backend/migrations/`)
- Configure Alembic in `backend/` so `alembic upgrade head` works identically both locally (`cd backend && alembic upgrade head`) and inside `docker/backend.Dockerfile` (`WORKDIR /app/backend`).
- `migrations/env.py` uses `async_engine_from_config` with `Settings.database_url`.
- Initial migration `001_initial_schema.py`:
  - `CREATE EXTENSION IF NOT EXISTS vector;`
  - Creates all 8 tables, `TSVECTOR` generated column (`to_tsvector('english', coalesce(enriched_text, ''))`), `GIN` index, and `HNSW` index (`vector_cosine_ops`).

---

## 4. Repository Layer & Hybrid Search (`backend/repositories/`)

Create `backend/repositories/rag_repository.py` defining a clean `RAGRepository` protocol + `PostgresRAGRepository` implementation:

1. **Tenant & Metadata Helpers:**
   - `get_or_create_tenant(client_id: str) -> TenantRecord` (validates `client_id` via `validate_client_id`, upserts `tenants` row by `slug`).
   - `get_tenant_index_metadata(tenant_id: UUID) -> tuple[str, int] | None` (reads stored `embedding_model`, `embedding_dim` from `documents` to enforce Part 1's mismatch guard).
2. **Cost-Optimized Indexing Operations (single ACID transaction):**
   - `get_document_hashes(tenant_id: UUID) -> dict[str, str]`
   - `get_embeddings_by_chunk_hashes(tenant_id: UUID, chunk_hashes: list[str]) -> dict[str, list[float]]` — reuses existing `vector(768)` embeddings for unchanged chunks on edited pages!
   - `upsert_pages_and_chunks(...)` — updates changed `documents`, cascades delete of stale chunks/products for only those `source_url`s, inserts new `document_chunks` + `products` from `json_ld_items`, and logs an `ingest_jobs` audit row.
   - `replace_tenant_index(...)` — atomically wipes old `documents` (cascading to chunks & products) and writes fresh data **only after** scraping, chunking, and embedding succeed.
3. **Hybrid Retrieval Query (`hybrid_search_chunks`):**
   - Runs a single Postgres SQL CTE scoped to `tenant_id`:
     - **Vector branch:** top `k=30` by cosine distance `embedding <=> :query_vec` (uses `SET LOCAL hnsw.iterative_scan = relaxed_order` if supported / fallback safe).
     - **Full-text branch:** top `k=30` by `websearch_to_tsquery('english', :query)` + `ts_rank_cd(search_vector, ...)` via the `GIN` index.
     - **Fused SQL candidates:** combines candidate IDs with initial RRF (`1/(60 + vec_rank) + 1/(60 + fts_rank)`), returning up to ~40 candidate rows (`id`, `enriched_text`, `parent_text`, `source_url`, `page_title`, `section_title`, `product_links`, `vector_rank`).
   - `chatbot.py` passes those candidate rows straight into `fuse_and_expand_results()` (preserving Part 1's pure-Python `compute_bm25_scores()` + parent deduplication + verified `product_links`), giving **SQL-level scalability + exact Okapi BM25 precision at zero extra API cost**.

---

## 5. Service & Route Integration (Minimal Blast Radius)

1. **`backend/services/indexer.py`:**
   - Convert `index_website_data(...)` to `async def index_website_data(..., repo: RAGRepository | None = None)`.
   - Wrap synchronous scraping (`_scrape_target`) and embedding (`provider.embed_documents`) in `asyncio.to_thread(...)` so the FastAPI event loop stays responsive without rewriting `scraper.py` or `llm_client.py` in Part 2.
   - Add `compute_chunk_hash(chunk.enriched_text)` lookup against `repo.get_embeddings_by_chunk_hashes(...)` before calling `embed_documents` on missing chunks only.
2. **`backend/services/chatbot.py`:**
   - Convert `get_chatbot_response(...)` to `async def get_chatbot_response(..., repo: RAGRepository | None = None)`.
   - Keep `_is_simple_greeting`, `compute_bm25_scores`, `fuse_and_expand_results`, `SYSTEM_PROMPT`, and `_collect_verified_product_links` unchanged.
   - Wrap `client.embed_query` and `client.generate` in `asyncio.to_thread(...)`.
3. **`backend/api/routes/ingest.py` & `backend/api/routes/chat.py`:**
   - Inject `repo: RAGRepository = Depends(get_rag_repository)` (which uses `get_db_session`) and `await` `index_website_data` / `get_chatbot_response`.
   - Keep `/ingest` and `/chat` paths, status codes, `APIKeyValidator`, and `IngestResponse` / `ChatResponse` unchanged.
4. **`backend/api/main.py`:**
   - Dispose the async SQLAlchemy engine in `lifespan` on shutdown.
   - Keep `GET /health` fast and non-breaking for offline tests (deep DB readiness check is scheduled for Part 4, or optionally reported without failing unit tests).
5. **Cleanup:**
   - Remove stale `backend/data/vector_db/` references from code/compose (delete unused local Chroma SQLite artifacts if present).

---

## 6. Verification & Testing Strategy

### 6.1 Offline Automated Tests (`pytest`, zero Docker required)
- **`test_scraper.py`, `test_chunker.py`, `test_llm_client.py`:** Must pass completely unchanged.
- **`test_retrieval_and_chat.py`:**
  - Provide `InMemoryRAGRepository` implementing `RAGRepository`.
  - Verify all existing scenarios: `validate_client_id`, `compute_bm25_scores` + `fuse_and_expand_results`, `content_hash` page skip, **new `chunk_hash` partial-page embedding reuse**, `force_reindex=True` rollback safety when scrape fails, greeting fast-path, `"about"` query fix, JSON-LD `products` persistence, and embedding model/dimension mismatch error.
- **`test_api_routes.py`:**
  - Update monkeypatches for `async def` `index_website_data` / `get_chatbot_response` and verify `/health`, `401` auth check, `/ingest`, and `/chat` responses remain identical.
- **New `test_db_models.py`:**
  - Verify SQLAlchemy model metadata, table names, foreign keys (`ON DELETE CASCADE`), `Vector(768)` column definition, and optional live `pgvector` integration test skipped automatically unless `TEST_DATABASE_URL` is set.

### 6.2 Manual End-to-End Verification (after implementation)
1. `docker compose -f docker/docker-compose.yml up -d postgres`
2. `cd backend && alembic upgrade head`
3. Run `pytest` in `backend/`
4. Start backend & test `POST /ingest` + `POST /chat` against real Postgres + `pgvector` and verify rows in `tenants`, `documents`, `document_chunks`, `products`, and `ingest_jobs`.
