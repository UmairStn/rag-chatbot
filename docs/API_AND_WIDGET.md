# API & Widget Integration Reference

## Environment Variables (`.env`)

Copy `.env.template` to `.env` in the repository root and set:

| Variable | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Google Gemini API key (free tier or paid via Google AI Studio) |
| `GEMINI_CHAT_MODEL` | Chat model name (default: `gemini-2.5-flash`) |
| `GEMINI_EMBEDDING_MODEL` | Embedding model name (default: `models/gemini-embedding-001`) |
| `EMBEDDING_DIMENSION` | Embedding vector size (default: `768`) |
| `EMBEDDING_TPM_BUDGET` | Per-minute token pacing budget for free-tier embedding batches (default: `25000`) |
| `API_KEY` | Master `X-API-Key` required by `/ingest` and `/chat` |
| `ALLOWED_ORIGINS` | Comma-separated CORS origins allowed by FastAPI |
| `VECTOR_DB_PATH` | Vector storage path (default: `backend/data/vector_db`) |
| `API_HOST` / `API_PORT` / `API_RELOAD` | Uvicorn server settings (defaults: `0.0.0.0`, `8000`, `True`) |
| `ANONYMIZED_TELEMETRY` / `CHROMA_TELEMETRY` | Set `FALSE` to disable Chroma telemetry |

## Running Locally

### Option 1: Docker Compose
```bash
docker compose -f docker/docker-compose.yml up --build
```
- Backend API & Swagger UI: `http://localhost:8000/docs`
- Widget static server: `http://localhost:8080/rag-chat-widget.umd.js`

### Option 2: Backend Directly
```bash
cd backend
pip install -r requirements.txt
python -m api.main
```

### Running Offline Unit Tests
```bash
cd backend
pytest
```

## API Endpoints

Interactive OpenAPI documentation is available at `/docs` and `/redoc`.

### `GET /health`
Returns service health status.

### `POST /ingest`
Requires header `X-API-Key: <API_KEY>`.

```json
{
  "url": "https://example.com",
  "client_id": "shop_001",
  "use_sitemap": false,
  "force_reindex": false
}
```
- `url` accepts a single URL string or a list of URL strings (when `use_sitemap` is `false`).
- `client_id` must be 1–64 characters matching `^[a-zA-Z0-9_-]+$`.
- Incremental calls skip unchanged pages via `content_hash`; set `force_reindex=true` to rebuild the tenant index.

### `POST /chat`
Requires header `X-API-Key: <API_KEY>`.

```json
{
  "query": "What products or services do you offer?",
  "client_id": "shop_001"
}
```

Response:
```json
{
  "status": "success",
  "answer": "...",
  "client_id": "shop_001",
  "product_links": ["https://example.com/product/..."]
}
```

## Widget Integration (Current Behavior)

```html
<script>
  window.RAGChatBot = {
    apiUrl: "http://localhost:3000",
    clientId: "shop_001"
  };
</script>
<script src="http://localhost:8080/rag-chat-widget.umd.js"></script>
```

> **Note:** The current widget bundle does **not** send an `X-API-Key` header and defaults `apiUrl` to `http://localhost:3000`. Domain-locked public widget access (`/public/chat`) is planned in [ROADMAP.md](ROADMAP.md).
