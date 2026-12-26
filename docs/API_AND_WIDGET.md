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
| `ADMIN_USERNAME` | Owner login username for Admin Dashboard `/api/v1/auth/login` (default: `admin`) |
| `ADMIN_PASSWORD` | Owner login password (falls back to `API_KEY` if unset) |
| `JWT_SECRET_KEY` | HS256 signing secret for Admin JWTs (falls back to SHA-256 of `API_KEY` if unset) |
| `JWT_EXPIRE_MINUTES` | Admin JWT lifetime in minutes (default: `1440`) |
| `VITE_API_URL` | Default hosted Backend API URL compiled into `dashboard` (`http://localhost:8000`) |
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
| `AGENTIC_RAG_ENABLED` | Enable bounded Gemini tool calling (`max_steps <= 3`) (default: `True`) |
| `AGENT_MAX_STEPS` | Maximum tool-calling turns per query (`1..3`, default: `3`) |
| `RATE_LIMIT_FEEDBACK` | Rate limit on `POST /api/v1/public/feedback` (default: `30/minute`) |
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
- Owner Admin Dashboard: `http://localhost:5173`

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
cd ../dashboard && npm test
```

### Building the Dashboard & Embeddable Widget
```bash
cd dashboard && npm install && npm run typecheck && npm run build
cd ../widget && npm install && npm run typecheck && npm run build
```

## API Endpoints (`/api/v1/`)

Interactive OpenAPI documentation is available at `/docs` and `/redoc`.

### 0. System Health (`GET /health`)
Checks live PostgreSQL connectivity (`SELECT 1`) and `pgvector` extension readiness. Returns `200 OK` (`database: connected`, `pgvector: enabled`) or `503 Service Unavailable`.

### 0b. Owner Admin Dashboard Auth (`/api/v1/auth/*`)
- **`POST /api/v1/auth/login`** — Accepts `{username, password}` verified against `ADMIN_USERNAME` / `ADMIN_PASSWORD` (or `API_KEY` fallback) and returns `{access_token, token_type: "bearer", username, expires_in}`.
- **`GET /api/v1/auth/me`** — Returns `{username, role: "admin"}` for valid Admin JWT or `X-API-Key`.

### 1. Admin Tenant, Key & Data Lifecycle (`/api/v1/admin/*`)
Requires header `X-API-Key: <MASTER_API_KEY>` or `Authorization: Bearer <ADMIN_JWT>`.

- **`POST /api/v1/admin/tenants`** — Create or update a tenant (`client_id`, `name`, `allowed_domains`, `widget_config`, `business_info`).
- **`GET /api/v1/admin/tenants`** — List tenants with indexed document and chunk counts (`limit`, `offset`).
- **`GET /api/v1/admin/tenants/{client_id}`** — Fetch tenant details.
- **`PATCH /api/v1/admin/tenants/{client_id}`** — Update `allowed_domains`, `widget_config`, `business_info`, or `is_active`.
- **`POST /api/v1/admin/tenants/{client_id}/ingest`** — Trigger async `202 Accepted` website ingestion for a tenant from the dashboard.
- **`GET /api/v1/admin/tenants/{client_id}/ingest`** — List recent ingestion jobs for a tenant.
- **`GET /api/v1/admin/tenants/{client_id}/ingest/{job_id}`** — Poll live progress for a specific tenant ingestion job.
- **`GET /api/v1/admin/tenants/{client_id}/analytics`** — Fetch document/chunk/product/session/message/lead counts, thumbs-up/down totals, and decrypted unanswered/downvoted questions.
- **`GET /api/v1/admin/tenants/{client_id}/leads`** — List captured visitor leads for a tenant.
- **`PATCH /api/v1/admin/tenants/{client_id}/leads/{lead_id}`** — Update a lead's `status` (`"new"` or `"contacted"`).
- **`DELETE /api/v1/admin/tenants/{client_id}/data`** — Delete all indexed documents, chunks, products, ingest jobs, chat sessions, and leads for a tenant (retains tenant & API keys).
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
- **`POST /api/v1/public/chat`** — Accepts `{query, client_id, session_id, stream}` and returns `ChatResponse` (with `message_id`, `citations`, and `product_links`) or SSE stream (`stream: true`).
- **`POST /api/v1/public/feedback`** — Accepts `{client_id, session_id, message_id, rating}` (`1` or `-1`) and updates `chat_messages.feedback_score`.
- **`DELETE /api/v1/public/sessions/{session_id}?client_id=...`** — Clears the visitor's active chat session.

## Widget Integration (Shadow DOM v2)

### Option 1: Script attributes (Recommended)
```html
<script
  src="http://localhost:8000/widget/rag-chat-widget.umd.js"
  data-api-url="http://localhost:8000"
  data-client-id="shop_001"
  data-primary-color="#1e3a8a"
></script>
```
*(Omit `data-primary-color` if you prefer controlling the theme color remotely from the Admin Dashboard without re-editing the embed tag.)*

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
