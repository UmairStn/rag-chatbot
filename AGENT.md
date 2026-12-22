# AGENT.md

Guidance for coding agents working in this repository.

## Project Overview
- Purpose: Multi-tenant RAG chatbot system with a FastAPI backend and an embeddable chat widget (`widget/rag-chat-widget.umd.js`).
- Key parts:
  - `backend/`: FastAPI app, scraping, indexing, and chat services.
  - `widget/`: Embeddable widget bundle served by Nginx.
  - `docker/`: Container definitions and `docker-compose.yml`.
  - `docs/`: Consolidated architecture, API/widget reference, and roadmap docs.

## Repo Map
- `backend/api/main.py`: FastAPI app entrypoint.
- `backend/api/routes/ingest.py`: `POST /ingest`.
- `backend/api/routes/chat.py`: `POST /chat`.
- `backend/api/middleware/auth.py`: Constant-time `X-API-Key` validation.
- `backend/services/`: `llm_client.py`, `scraper.py`, `chunker.py`, `indexer.py`, `chatbot.py`.
- `backend/core/`: `config.py`, `validation.py`.
- `backend/tests/`: Offline `pytest` unit test suite.
- `widget/rag-chat-widget.umd.js`: Embeddable widget bundle.

## Setup & Common Commands
```bash
cp .env.template .env
cd backend
pip install -r requirements.txt
python -m api.main
```
- Unit tests: `cd backend && pytest`
- API docs: `http://localhost:8000/docs`
- Docker Compose: `docker compose -f docker/docker-compose.yml up --build`

## Environment Variables (`.env`)
- `API_KEY`: API auth key (required).
- `GOOGLE_API_KEY`: Gemini API key (required).
- `GEMINI_CHAT_MODEL` / `GEMINI_EMBEDDING_MODEL` / `EMBEDDING_DIMENSION` / `EMBEDDING_TPM_BUDGET`: Gemini model & free-tier pacing settings.
- `ALLOWED_ORIGINS`: Comma-separated CORS origins.

## Behavior & Conventions
- Keep multi-tenant isolation enforced via `client_id` across ingestion, storage, and retrieval.
- Prefer existing API models and request shapes in `backend/api/models/schemas.py` unless updating both docs and callers together.
- Never commit `.env` files or real API keys.
- **Session & Documentation Tracking:**
  - When the user says **"record the session"** (or asks to log/track work), append a new `## Session N — HH:MM (<Topic>)` entry to `docs/sessions/YYYY-MM-DD.md` using the template in `docs/sessions/README.md`.
  - Whenever architecture, endpoints, or configuration change, also update `docs/ARCHITECTURE.md` and `docs/API_AND_WIDGET.md` so living docs stay accurate.

## Documentation References
- `README.md`: Project overview and quick start.
- `plans/MASTER_PLAN.md`: High-level 8-part master plan for turning the project into a production/CV SaaS.
- `docs/ARCHITECTURE.md`: Current architecture and component details.
- `docs/API_AND_WIDGET.md`: API and widget integration reference.
- `docs/ROADMAP.md`: Technical audit and prioritized production roadmap.
- `docs/sessions/`: Daily chronological session work logs (`YYYY-MM-DD.md`).
