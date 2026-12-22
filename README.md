# 🤖 RAG Chatbot — Multi-Tenant Website AI Assistant

An AI-powered Retrieval-Augmented Generation (RAG) chatbot platform that learns from any website, serves grounded answers through a FastAPI backend powered by Google Gemini, and embeds on third-party sites via a lightweight JavaScript widget.

![RAG Chatbot Widget](docs/assets/ragChatBot.png)

## ✨ Overview

- **Backend API (`backend/`)**: FastAPI service for scraping website content into Markdown + JSON-LD, building heading-aware parent–child chunks, generating Gemini embeddings, storing tenant-scoped vectors in ChromaDB, and answering queries via hybrid Vector + BM25 search and Gemini Flash.
- **Embeddable Widget (`widget/`)**: Single UMD JavaScript bundle served via Nginx for dropping a chat UI onto any site.
- **Docker Setup (`docker/`)**: Compose configuration for running the backend and widget containers together.

## 🔁 Pipeline Flow

```text
Ingestion: Website URL(s) / Sitemap -> Markdown + JSON-LD Scraper -> Parent-Child Chunker -> Batched Gemini Embeddings -> ChromaDB
Chat:      User Query -> Query Embedding + Local BM25 -> RRF Hybrid Search -> Parent Expansion -> Grounded Gemini Answer (+ Product Links)
```

## 🚀 Quick Start

1. Copy `.env.template` to `.env` and fill in your keys (`GOOGLE_API_KEY` and `API_KEY`).
2. Start with Docker Compose:
   ```bash
   docker compose -f docker/docker-compose.yml up --build
   ```
   Or run the backend directly:
   ```bash
   cd backend
   pip install -r requirements.txt
   python -m api.main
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
