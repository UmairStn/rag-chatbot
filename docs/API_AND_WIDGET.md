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
| `API_KEY` | Master Admin `X-API-Key` for `/api/v1/admin/*` tenant & key management |
| `ALLOWED_ORIGINS` | Comma-separated CORS origins for private/admin routes |
| `RATE_LIMIT_ENABLED` | Enable `slowapi` rate limiting (`True` / `False`) |
| `RATE_LIMIT_PUBLIC_CHAT_IP` | Per-IP rate limit on `POST /api/v1/public/chat` (default: `20/minute`) |
| `RATE_LIMIT_PUBLIC_CHAT_TENANT` | Per-tenant rate limit on `POST /api/v1/public/chat` (default: `60/minute`) |
| `RATE_LIMIT_INGEST` | Rate limit on `POST /api/v1/ingest` (default: `5/minute`) |
| `RATE_LIMIT_CHAT` | Rate limit on `POST /api/v1/chat` (default: `60/minute`) |
| `RATE_LIMIT_WIDGET_CONFIG` | Rate limit on `GET /api/v1/public/widget-config/{client_id}` (default: `120/minute`) |
| `ALLOW_PRIVATE_INGEST_URLS` | Allow scraping private/localhost URLs (default: `False` for SSRF safety) |
| `INGEST_BATCH_SIZE` | Pages committed per batch during async ingestion (default: `15`) |
| `MAX_INGEST_URLS` | Hard server cap on URLs processed per ingestion job (default: `250`) |
| `SESSION_TTL_HOURS` | Expiration TTL for chat sessions in hours (default: `24`) |
| `SESSION_CLEANUP_INTERVAL_SECONDS` | Background interval for purging expired sessions (default: `3600`) |
| `CHAT_HISTORY_WINDOW` | Number of recent messages loaded for multi-turn context (default: `6`) |
| `CHAT_ENCRYPTION_KEY` | Optional Fernet key encrypting `chat_messages.content` at rest (`fernet:v1:...`) |
| `ENABLE_PLAYWRIGHT_FALLBACK` | Enable headless Chromium fallback for JS-rendered SPAs (default: `False`) |
| `API_HOST` / `API_PORT` / `API_RELOAD` | Uvicorn server settings (defaults: `0.0.0.0`, `8000`, `True`) |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` / `POSTGRES_PORT` | Docker PostgreSQL container credentials and host port (`5432`) |
| `DATABASE_URL` | Async SQLAlchemy connection string (`postgresql+asyncpg://...`) |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_ECHO` | Async SQLAlchemy pool tuning (`5` / `10` / `False`) |

## Running Locally & Production

### Option 1: Docker Compose (Recommended)
```bash
docker compose -f docker/docker-compose.yml up --build
```
- PostgreSQL + `pgvector`: `localhost:5432` (runs `alembic upgrade head` automatically when `backend` starts)
- Backend API & Swagger UI: `http://localhost:8000/docs`
- Widget static server: `http://localhost:8080/rag-chat-widget.umd.js`

### Option 2: Postgres in Docker + Backend Directly
```bash
docker compose -f docker/docker-compose.yml up -d postgres
cd backend
pip install -r requirements.txt
alembic upgrade head
python -m api.main
```

### Production Gunicorn Command
```bash
cd backend
gunicorn api.main:app -k uvicorn.workers.UvicornWorker --workers 2 --bind 0.0.0.0:8000
```

### Running Offline Unit Tests
```bash
cd backend && pytest
cd ../widget && npm test
```

### Building the Embeddable Widget
```bash
cd widget
npm install
npm run typecheck && npm run build
```

## API Endpoints (`/api/v1/`)

Interactive OpenAPI documentation is available at `/docs` and `/redoc`.

### 0. System Health (`GET /health`)
Checks live PostgreSQL connectivity (`SELECT 1`) and `pgvector` extension readiness. Returns `200 OK` (`database: connected`, `pgvector: enabled`) or `503 Service Unavailable`.

### 1. Admin Tenant, Key & Data Lifecycle (`/api/v1/admin/*`)
Requires header `X-API-Key: <MASTER_API_KEY>`.

- **`POST /api/v1/admin/tenants`** — Create or update a tenant (`client_id`, `name`, `allowed_domains`, `widget_config`).
- **`GET /api/v1/admin/tenants`** — List tenants with indexed document and chunk counts (`limit`, `offset`).
- **`GET /api/v1/admin/tenants/{client_id}`** — Fetch tenant details.
- **`PATCH /api/v1/admin/tenants/{client_id}`** — Update `allowed_domains`, `widget_config`, or `is_active`.
- **`DELETE /api/v1/admin/tenants/{client_id}/data`** — Delete all indexed documents, chunks, products, ingest jobs, and chat sessions for a tenant (retains tenant & API keys).
- **`POST /api/v1/admin/tenants/{client_id}/keys`** — Mint a per-tenant `sk_live_...` API key (returned once; stored as a SHA-256 hash).
- **`GET /api/v1/admin/tenants/{client_id}/keys`** — List tenant key prefixes and status.
- **`DELETE /api/v1/admin/tenants/{client_id}/keys/{key_id}`** — Revoke a tenant API key.

### 2. Tenant-Authenticated Endpoints (`sk_live_...`)
Requires header `X-API-Key: <TENANT_SK_LIVE_KEY>` bound to the matching `client_id` (`403` on cross-tenant access).

#### `POST /api/v1/ingest` → `202 Accepted` *(deprecated alias: `POST /ingest`)*
```json
{
  "url": "https://example.com",
  "client_id": "shop_001",
  "use_sitemap": false,
  "force_reindex": false,
  "resume": true,
  "max_urls": 100,
  "include_paths": ["/products/"],
  "exclude_paths": ["/blog/"],
  "render_js": false
}
```
- Validates all URLs, DNS resolutions, redirects, and sitemap child URLs against SSRF rules.
- Deduplicates concurrent active jobs and processes pages in batches (`INGEST_BATCH_SIZE=15`), committing each batch so interrupted jobs resume cleanly when `resume=true`.
- Returns `202 Accepted` with `job_id` for polling.

#### `GET /api/v1/ingest/{job_id}`
Returns live job progress (`status`, `total_urls`, `pages_scraped`, `pages_skipped`, `chunks_indexed`, `progress_percent`, `error_message`, `started_at`, `completed_at`).

#### `POST /api/v1/chat` *(deprecated alias: `POST /chat`)*
```json
{
  "query": "How much is the second one?",
  "client_id": "shop_001",
  "session_id": "optional-session-id",
  "stream": false
}
```
- Maintains a sliding window (`CHAT_HISTORY_WINDOW=6`) of encrypted (`fernet:v1:`) expiring (`SESSION_TTL_HOURS=24`) turns in Postgres.
- Conditionally rewrites ambiguous follow-ups before hybrid search while skipping rewrite calls on Turn 1 and standalone questions.
- When `stream: true`, returns `text/event-stream` SSE events: `meta`, `token`, `done` (or `error`).

### 3. Public Domain-Locked Widget Endpoints (Zero Secrets in Browser)
Requires **no `X-API-Key`**. Enforces `Origin` / `Referer` against the tenant's `allowed_domains` plus dynamic CORS and per-IP / per-tenant rate limits.

- **`GET /api/v1/public/widget-config/{client_id}`** — Returns `{client_id, title, greeting, primary_color, placeholder}`.
- **`POST /api/v1/public/chat`** — Accepts `{query, client_id, session_id, stream}` and returns `ChatResponse` or SSE stream (`stream: true`).
- **`DELETE /api/v1/public/sessions/{session_id}?client_id=...`** — Clears the visitor's active chat session.

## Widget Integration (Shadow DOM v2)

### Option 1: Script attributes (Recommended)
```html
<script
  src="http://localhost:8000/widget/rag-chat-widget.umd.js"
  data-api-url="http://localhost:8000"
  data-client-id="shop_001"
></script>
```

### Option 2: `window.RAGChatBot` overrides (or Nginx `:8080`)
```html
<script>
  window.RAGChatBot = {
    apiUrl: "http://localhost:8000",
    clientId: "shop_001",
    // Optional overrides (otherwise auto-loaded from /api/v1/public/widget-config/{client_id}):
    // title: "Shop Support",
    // primaryColor: "#0ea5e9",
    // position: "bottom-right", // or "bottom-left"
    // stream: true
  };
</script>
<script src="http://localhost:8080/rag-chat-widget.umd.js"></script>
```

- Renders inside `attachShadow({ mode: "open" })` (zero CSS clashes with the host site).
- Automatically fetches tenant `title`, `greeting`, `primary_color`, and `placeholder` from `GET /api/v1/public/widget-config/{client_id}`.
- Persists `session_id` per `clientId`, streams tokens via SSE (`POST /api/v1/public/chat`), displays clickable product cards, provides inline Retry on errors, and clears sessions via `DELETE /api/v1/public/sessions/{session_id}`.
