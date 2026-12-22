# Master Plan — Production Multi-Tenant RAG SaaS

High-level roadmap to turn `chatbot-rag` from an MVP into a complete, CV-ready, real-world SaaS product. Each part below is scoped so you can pick and execute **one part at a time**.

---

## Part 1 — Gemini Free-Tier AI Core & Upgraded RAG Pipeline ✅ *(Completed)*

- **Fixed:** Legacy `langchain==0.1.16` & `convert_system_message_to_human=True` workarounds, hardcoded OpenRouter switch, embedding model mismatch (`openrouter` vs `google`), hardcoded `"Price: Rs X,XXX"` / `"power bank"` / `"about"` heuristics, flat `get_text()` scraping, blind 1000-char slicing, pure vector-only search, and zero automated tests.
- **Result:** Clean `EmbeddingProvider` / `ChatProvider` interface using direct `httpx` Gemini REST calls with TPM pacing & `429` retries, HTML-to-Markdown + JSON-LD scraping, heading-aware parent–child + contextual chunking, `content_hash` deduplication, hybrid Vector + BM25 RRF retrieval, and offline `pytest` coverage.

---

## Part 2 — Database & Vector Store Migration (PostgreSQL + `pgvector`)

- **What to fix:**
  - Replace local per-tenant `backend/data/vector_db/<client_id>/chroma.sqlite3` directories (cannot scale across containers, unsafe for concurrent writes, no relational metadata).
  - Replace missing relational DB (`database.py` had no structured persistence for tenants, domains, keys, jobs, sessions, or products).
  - Remove the unused `backend_vector_db` volume and local bind mount in `docker/docker-compose.yml`.
- **Target Outcome:**
  - Add a `pgvector/pgvector:pg16` PostgreSQL service in Docker with SQLAlchemy (async) + Alembic migrations.
  - Store `tenants`, `api_keys`, `ingest_jobs`, `documents`, `document_chunks` (`vector(768)` + `tsvector` full-text index), `products`, `chat_sessions`, and `chat_messages` in one ACID database scoped strictly by `tenant_id`.

---

## Part 3 — Multi-Tenant Auth, Allowed-Domain Guard & Security Hardening

- **What to fix:**
  - Single shared `API_KEY` across all tenants with zero tenant ownership checks (any key holder can read/overwrite any `client_id`).
  - Broken widget auth model (widget calls missing `:3000` proxy without a key, while old docs suggested putting secrets in `window.RAGChatBot`).
  - No `Origin` / `Referer` allowed-domain validation per tenant.
  - No rate limiting (open to quota abuse on Gemini free tier).
  - No SSRF protection on `POST /ingest` (can target `localhost`, private IPs, or `file://`).
  - Unversioned endpoints (`/ingest`, `/chat`) and `gunicorn` docs missing `-k uvicorn.workers.UvicornWorker`.
- **Target Outcome:**
  - Versioned `/api/v1/` routes.
  - Separate **Admin/Tenant API keys** (hashed `sk_...` keys bound to `tenant_id`) from **Public Widget endpoints** (`POST /api/v1/public/chat`, `GET /api/v1/public/widget-config/{client_id}`) guarded by `tenant.allowed_domains` + `Origin`/`Referer` verification (zero secrets in browser).
  - Per-IP and per-tenant rate limiting (`slowapi`) + SSRF URL/IP validator before scraping.

---

## Part 4 — Async Ingestion, Multi-Turn Chat Memory & Streaming

- **What to fix:**
  - Synchronous `POST /ingest` blocks the FastAPI event loop for minutes on multi-page/sitemap crawls and can time out.
  - Stateless `/chat` has no `session_id` or conversation history (follow-up questions like *"how much is the second one?"* fail).
  - Static HTTP scraper misses JavaScript-rendered SPAs (React/Next/Shopify).
  - No SSE token streaming on `/chat` (users wait on a blank screen).
  - No tenant data lifecycle endpoints (`GET /tenants`, `DELETE /tenants/{id}/data`, `GET /ingest/{job_id}`) and shallow `/health` check (does not verify DB connectivity).
- **Target Outcome:**
  - Background ingestion jobs returning `202 Accepted` + `job_id` with status polling, plus optional Playwright/headless fallback for JS-heavy sites.
  - Persistent `chat_sessions` / `chat_messages` with history-aware query rewriting and SSE streaming responses.
  - Deep `/health` check verifying Postgres + `pgvector` readiness and full tenant/data CRUD endpoints.

---

## Part 5 — Real Shadow DOM Configurable Widget (`widget/src/`)

- **What to fix:**
  - No frontend source code or build pipeline exists (only a prebuilt `rag-chat-widget.umd.js` bundle).
  - Widget does **not** use Shadow DOM (injects CSS into `document.head` and DOM into `document.body`, causing style clashes on host sites).
  - Hardcoded `"SettleUp Assistant"` header and `"find your perfect home"` real-estate copy.
  - Unused `extractProductName()` dead code, fixed `380px` width (breaks on mobile), no typing/loading indicator, no retry on error, no streaming UI, and hardcoded `http://localhost:3000` default.
- **Target Outcome:**
  - Clean `widget/src/` (Vite + TypeScript/JS) building a single configurable `.umd.js` bundle inside real **Shadow DOM** (`attachShadow({ mode: 'open' })`).
  - Auto-loads tenant title, greeting, colors, and placeholder from `/api/v1/public/widget-config/{client_id}` (with `window.RAGChatBot` overrides).
  - Supports SSE streaming, typing indicator, session persistence, clickable citations & product cards, retry button, and mobile responsiveness.

---

## Part 6 — Bounded Agentic RAG & Quality Upgrades

- **What to fix:**
  - Single static retrieval path cannot decide when to query structured products vs. general knowledge vs. business info, or gracefully capture a user lead when the website lacks the answer.
  - No user feedback loop (`thumbs up/down`) or source citation tracking.
- **Target Outcome:**
  - Bounded tool-calling workflow (`max_steps <= 3`) using structured tools (`search_knowledge_base`, `search_products`, `get_business_info`, `capture_lead`), strict grounded citations from tool results, and `POST /api/v1/public/feedback` rating endpoint.

---

## Part 7 — Admin Dashboard UI (Self-Service SaaS Portal)

- **What to fix:**
  - Zero management UI—tenants cannot sign up, configure allowed domains, ingest websites, customize widget branding, or view chat history/leads without `curl` or Swagger.
- **Target Outcome:**
  - Lightweight web dashboard (React/Next.js + Tailwind) with JWT auth for:
    - Tenant & allowed-domain management
    - Website URL / sitemap ingestion + live job progress
    - Live widget theme preview & copy-paste `<script>` embed snippet
    - Usage metrics, unanswered questions, feedback, and captured leads

---

## Part 8 — Production DevOps, CI/CD & CV Polish

- **What to fix:**
  - No GitHub Actions CI pipeline (no automated lint, type check, test, or Docker build checks).
  - Single-stage `backend.Dockerfile` with no `HEALTHCHECK` and no `ruff`/`mypy` config.
  - Plain text logs without request correlation IDs.
  - Missing `LICENSE` file and production README visuals/badges.
- **Target Outcome:**
  - `.github/workflows/ci.yml` running `ruff`, `mypy`, `pytest`, and Docker image build checks.
  - Multi-stage Dockerfiles with `HEALTHCHECK`, structured JSON logging with `X-Request-ID`, MIT `LICENSE`, and a portfolio-ready `README.md` (architecture diagram, live screenshots/GIF, quick start).
