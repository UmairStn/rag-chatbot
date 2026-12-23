# Product Roadmap & Technical Audit

This document tracks completed milestones and remaining architecture upgrades required to turn `chatbot-rag` into a production-ready, multi-tenant SaaS product.

---

## Completed

### Part 1 — AI & RAG Core
- Standardized on Gemini free tier via provider-abstracted `httpx` REST client (`backend/services/llm_client.py`) with batch embeddings, TPM pacing, and `429`/5xx retries.
- Removed `langchain==0.1.16`, OpenRouter hardcodes, `Price: Rs X,XXX` / `power bank` assumptions, and embedding model mismatches.
- Upgraded extraction (`scraper.py`: HTML-to-Markdown + JSON-LD), chunking (`chunker.py`: heading-aware parent–child + contextual headers), indexing (`indexer.py`: `content_hash` deduplication + safe re-indexing), and retrieval (`chatbot.py`: hybrid Vector + BM25 RRF + parent expansion).

### Part 2 — Database & Vector Store Migration (`PostgreSQL + pgvector`)
- Replaced per-tenant local ChromaDB directories with `pgvector/pgvector:pg16`, async SQLAlchemy 2.0 (`asyncpg`), Alembic migrations (`001_initial_schema.py`), and `RAGRepository`.
- Added 8 tenant-scoped tables (`tenants`, `api_keys`, `ingest_jobs`, `documents`, `document_chunks` with HNSW `Vector(768)` + GIN `TSVECTOR`, `products`, `chat_sessions`, `chat_messages`) and `chunk_hash` embedding reuse.

### Part 3 — Multi-Tenant Auth, Allowed-Domain Guard & Security Hardening
- Versioned `/api/v1/` routes separating master Admin keys (`/api/v1/admin/*`), hashed per-tenant `sk_live_...` keys (`/api/v1/ingest`, `/api/v1/chat`), and zero-secret domain-locked Public Widget routes (`/api/v1/public/widget-config/{client_id}`, `/api/v1/public/chat`) with dynamic public CORS.
- Added SSRF URL/DNS/redirect/sitemap validator (`backend/core/ssrf.py`) and `slowapi` per-IP / per-tenant rate limiting (`backend/core/rate_limit.py`).

### Part 4 — Async Resumable Ingestion, Encrypted Expiring Memory & Streaming
- Converted `POST /api/v1/ingest` to async `202 Accepted` batch-committed background jobs (`INGEST_BATCH_SIZE=15`) with live `GET /api/v1/ingest/{job_id}` progress polling, `<lastmod>` + mid-job resume (`resume=True`), e-commerce URL filtering, and optional Playwright SPA fallback.
- Added expiring (`expires_at` TTL + periodic cleanup) Fernet-encrypted (`CHAT_ENCRYPTION_KEY`) multi-turn chat sessions, conditional follow-up query rewriting, Gemini `:streamGenerateContent?alt=sse` streaming (`stream: true`), tenant lifecycle endpoints (`GET /api/v1/admin/tenants`, `DELETE /api/v1/admin/tenants/{client_id}/data`, `DELETE /api/v1/public/sessions/{session_id}`), and deep `/health` DB + `pgvector` checks.

### Part 5 — Real Shadow DOM Configurable Widget (`widget/src/`)
- Built modular TypeScript + Vite UMD pipeline (`widget/src/` → `widget/rag-chat-widget.umd.js`) with offline Vitest + `jsdom` tests (`widget/tests/`).
- Isolated UI and CSS inside `attachShadow({ mode: "open" })`, removed legacy hardcodes, auto-loaded tenant branding from `/api/v1/public/widget-config/{client_id}`, added SSE streaming + typing indicator, `session_id` persistence + clear button, clickable product cards, inline Retry, mobile responsiveness, and `GET /widget/rag-chat-widget.umd.js` on FastAPI.

---

## Remaining Phases

1. **Part 6 — Bounded Agentic RAG & Quality Upgrades**
   - Bounded tool-calling (`search_knowledge_base`, `search_products`, `get_business_info`, `capture_lead`) and `POST /api/v1/public/feedback`.

2. **Part 7 — Admin Dashboard UI (Self-Service SaaS Portal)**
   - React/Next.js + Tailwind dashboard for tenant onboarding, allowed domains, live ingestion progress bars, widget theme preview, and chat/lead analytics.

3. **Part 8 — Production DevOps, CI/CD & CV Polish**
   - GitHub Actions CI (`ruff`, `mypy`, `pytest`, Docker build checks), multi-stage Dockerfiles with `HEALTHCHECK`, structured JSON logging with `X-Request-ID`, and MIT `LICENSE`.
