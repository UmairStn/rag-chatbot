# 🤖 RAG Chatbot — Multi-Tenant Website AI Assistant

An AI-powered Retrieval-Augmented Generation (RAG) chatbot platform that learns from any website, serves grounded answers through a FastAPI backend powered by Google Gemini, and embeds on third-party sites via a lightweight JavaScript widget.

![RAG Chatbot Widget](docs/assets/ragChatBot.png)

## ✨ Overview

- **Backend API (`backend/`)**: Multi-tenant FastAPI service on PostgreSQL + `pgvector` with per-tenant hashed API keys (`sk_live_...`), domain-locked public widget endpoints, SSRF + `slowapi` rate-limit protections, resumable batch background ingestion (`202` + progress polling), encrypted expiring multi-turn chat memory, and Gemini SSE streaming.
- **Embeddable Widget (`widget/`)**: TypeScript + Vite Shadow DOM UMD bundle (`attachShadow({ mode: "open" })`) with tenant branding auto-load, SSE streaming, `session_id` persistence, product cards, and mobile responsiveness—served from FastAPI (`/widget/rag-chat-widget.umd.js`) or Nginx.
- **Docker Setup (`docker/`)**: Compose configuration for running PostgreSQL + `pgvector`, the backend API, and widget containers together.

## 🔁 Pipeline Flow

```text
Ingestion: POST /api/v1/ingest (202) -> SSRF Check -> Sitemap/Batch Scraper -> Parent-Child Chunker -> Gemini Embeddings (chunk_hash reuse) -> PostgreSQL + pgvector
Chat:      POST /api/v1/(public/)chat -> Encrypted Expiring Session -> Conditional Rewrite -> SQL HNSW/tsvector + Local BM25 RRF -> Grounded Gemini JSON / SSE Stream
```

## 🚀 Quick Start

1. Copy `.env.template` to `.env` and fill in your keys (`GOOGLE_API_KEY` and `API_KEY`).
2. Start with Docker Compose:
   ```bash
   docker compose -f docker/docker-compose.yml up --build
   ```
   Or run the backend directly (with Postgres running):
   ```bash
   cd backend
   pip install -r requirements.txt
   alembic upgrade head
   python -m api.main
   ```
   Production server with Gunicorn:
   ```bash
   cd backend
   gunicorn api.main:app -k uvicorn.workers.UvicornWorker --workers 2 --bind 0.0.0.0:8000
   ```
3. Run offline unit tests:
   ```bash
   cd backend
   pytest
   ```
4. Open API docs at `http://localhost:8000/docs`.

## 📖 Documentation

- [Architecture Overview](docs/ARCHITECTURE.md) — Current codebase components and data flow
- [API & Widget Reference](docs/API_AND_WIDGET.md) — Endpoints, environment variables, and widget usage
- [Product Roadmap & Audit](docs/ROADMAP.md) — Planned upgrades for multi-tenancy, database migration, and production readiness
- [Session Work Logs](docs/sessions/README.md) — Daily engineering work logs
