# Product Roadmap & Technical Audit

This document tracks remaining architecture upgrades required to turn `chatbot-rag` into a production-ready, multi-tenant SaaS product.

---

## Completed (AI & RAG Core)
- Standardized on Gemini free tier via provider-abstracted `httpx` REST client (`backend/services/llm_client.py`) with batch embeddings, TPM pacing, and `429`/5xx retries.
- Removed `langchain==0.1.16`, OpenRouter hardcodes, `Price: Rs X,XXX` / `power bank` assumptions, and embedding model mismatches.
- Upgraded extraction (`scraper.py`: HTML-to-Markdown + JSON-LD), chunking (`chunker.py`: heading-aware parent–child + contextual headers), indexing (`indexer.py`: `content_hash` deduplication + safe re-indexing), and retrieval (`chatbot.py`: hybrid Vector + BM25 RRF + parent expansion).
- Added offline `pytest` unit test suite (`backend/tests/`).

---

## Next Phase — Multi-Tenant Auth, Database & Security

1. **Multi-Tenant Auth & Domain-Locked Widget Access**
   - Replace the single global `API_KEY` with per-tenant records in a database:
     - **Admin / Server keys** (for `POST /ingest`, tenant management, analytics) — hashed in DB, scoped per tenant.
     - **Public widget flow** (`POST /api/v1/public/chat`): validate `Origin` / `Referer` against the tenant's registered `allowed_domains` so no secret API key is ever exposed in browser JS.
   - Add per-IP & per-tenant rate limiting (`slowapi`).

2. **Database & Vector Store Migration (PostgreSQL + `pgvector`)**
   - Replace local per-tenant `backend/data/vector_db/<client_id>/` SQLite directories with PostgreSQL + `pgvector` for `tenants`, `api_keys`, `ingest_jobs`, `documents`, `document_chunks` (vector + `tsvector`), `products`, `chat_sessions`, and `chat_messages`.
   - Move scraping/indexing to async background jobs (`GET /api/v1/ingest/{job_id}`).
   - Add SSRF validation on ingested URLs (block private/loopback/link-local IPs and non-HTTP schemes).

---

## Later Phase — Widget Rebuild, Streaming & SaaS Features

3. **Rebuild Widget from Real Source (`widget/src/`)**
   - Vite/Rollup build producing one configurable bundle with true **Shadow DOM** (`attachShadow({ mode: 'open' })`).
   - Fetch tenant branding (`title`, `greeting`, `primaryColor`, `placeholder`) from backend instead of hardcoded copy.
   - Add SSE streaming, typing indicator, session persistence, mobile responsiveness, and retry handling.

4. **Conversation Memory, CI/CD & Admin Dashboard**
   - Multi-turn session history & query contextualization.
   - GitHub Actions CI (`ruff` + `pytest` + Docker build).
   - Self-service dashboard for tenant onboarding, domain allowlists, URL ingestion, and chat analytics.
