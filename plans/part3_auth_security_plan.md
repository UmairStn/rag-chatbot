# Part 3 Implementation Plan — Multi-Tenant Auth, Allowed-Domain Guard & Security Hardening

**Status:** Draft for approval  
**Scope:** Part 3 of [MASTER_PLAN.md](file:///c:/Project/chatbot-rag/plans/MASTER_PLAN.md) (`MASTER_PLAN.md` remains untouched)  
**Builds On:** Part 2 PostgreSQL + `pgvector` schema (`tenants` & `api_keys` tables already exist in [models.py](file:///c:/Project/chatbot-rag/backend/db/models.py))

---

## 1. Goals & Design Principles

1. **Eliminate shared-secret tenant leaks:** Replace the single global `API_KEY` check on `/ingest` and `/chat` with **per-tenant hashed API keys** (`sk_live_...` stored in `api_keys`), enforcing strict ownership (`api_key.tenant_id == request.client_id`).
2. **Fix the broken widget auth model (zero secrets in browser):** Add public widget endpoints (`/api/v1/public/widget-config/{client_id}` and `/api/v1/public/chat`) protected by each tenant's `allowed_domains` + `Origin`/`Referer` verification and dynamic public CORS.
3. **Protect Gemini free-tier quota & server network:**
   - Add per-IP and per-tenant rate limiting (`slowapi`).
   - Add strict SSRF URL + DNS/IP + redirect validation before any HTTP fetch in [scraper.py](file:///c:/Project/chatbot-rag/backend/services/scraper.py).
4. **Standardize `/api/v1/` routes & production server docs:** Version all API endpoints under `/api/v1/` and fix `gunicorn` deployment docs (`-k uvicorn.workers.UvicornWorker`).
5. **100% offline `pytest` coverage:** All auth, domain-matching, rate-limit, and SSRF tests run offline via `InMemoryRAGRepository` / mocked DNS without Docker or live Gemini calls.

---

## 2. Dependencies & Configuration

### 2.1 Python Dependencies (`backend/requirements.txt`)
- **Add:** `slowapi>=0.1.9` (FastAPI/Starlette rate limiting with in-memory storage).

### 2.2 Configuration (`backend/core/config.py` & `.env.template`)
- Keep `API_KEY` as the **Admin Master Key** (for `/api/v1/admin/*` tenant & key management endpoints, with clear naming/docs; optionally support `ADMIN_API_KEY` alias or `API_KEY`).
- Add rate-limit & security settings:
  - `rate_limit_enabled: bool` (`RATE_LIMIT_ENABLED`, default `True`)
  - `rate_limit_public_chat_ip: str` (`RATE_LIMIT_PUBLIC_CHAT_IP`, default `"20/minute"`)
  - `rate_limit_public_chat_tenant: str` (`RATE_LIMIT_PUBLIC_CHAT_TENANT`, default `"60/minute"`)
  - `rate_limit_ingest: str` (`RATE_LIMIT_INGEST`, default `"5/minute"`)
  - `rate_limit_chat: str` (`RATE_LIMIT_CHAT`, default `"60/minute"`)
  - `rate_limit_widget_config: str` (`RATE_LIMIT_WIDGET_CONFIG`, default `"120/minute"`)
  - `allow_private_ingest_urls: bool` (`ALLOW_PRIVATE_INGEST_URLS`, default `False`)

---

## 3. Security & Auth Modules (`backend/core/` & `backend/api/middleware/`)

### 3.1 SSRF URL & Redirect Validator (`backend/core/ssrf.py`)
Protects `POST /api/v1/ingest` and [scraper.py](file:///c:/Project/chatbot-rag/backend/services/scraper.py) against local/internal network probing:
- **Scheme & URL checks:** Allow only `http` / `https`; reject empty hosts, `user:pass@host` credentials, and blocked internal hostnames (`localhost`, `*.local`, `*.internal`, `metadata.google.internal`).
- **DNS + IP range checks:** Resolve hostname via `socket.getaddrinfo` (injectable resolver for offline tests) and reject if **any** resolved IP (including IPv4-mapped IPv6 `::ffff:...`) is:
  - `is_private`, `is_loopback`, `is_link_local` (`169.254.0.0/16` cloud metadata), `is_multicast`, `is_reserved`, or `is_unspecified`.
- **Redirect & Sitemap safety in [scraper.py](file:///c:/Project/chatbot-rag/backend/services/scraper.py):**
  - Replace `follow_redirects=True` with bounded manual redirect handling (max 5 hops) or an `httpx` request hook that validates every redirect `Location` target through `validate_safe_url()` before following.
  - Validate every child `<loc>` URL parsed from `sitemap.xml` / sitemap indexes before scraping.

### 3.2 Tenant API Key & Origin Guard (`backend/core/security.py` + `backend/api/middleware/auth.py`)
- **API Key Helpers:**
  - `generate_tenant_api_key() -> tuple[str, str, str]`: returns `(raw_key, key_prefix, key_hash)` using `sk_live_<token_urlsafe(32)>`, `raw_key[:12]`, and SHA-256 hex digest.
  - `hash_api_key(raw_key: str) -> str`: deterministic SHA-256 hex digest.
- **FastAPI Auth Dependencies:**
  - `require_admin_key`: validates `X-API-Key` against `Settings.api_key` using constant-time `hmac.compare_digest` (protects `/api/v1/admin/*`).
  - `require_tenant_key`: hashes `X-API-Key`, looks up active `ApiKey` + `Tenant` via repository, updates `last_used_at`, and verifies `tenant.slug == requested_client_id` (returns `401` if invalid/revoked, `403` if key belongs to a different tenant).
- **Allowed-Domain Origin Guard (`verify_widget_origin`):**
  - Reads `Origin` header, falling back to `Referer` origin (`scheme://netloc`) if `Origin` is absent.
  - Loads active `Tenant` by `client_id` (returns `404` if unknown/inactive, `403` if `allowed_domains` is empty).
  - Normalizes allowed domain patterns (`https://shop.example.com`, `shop.example.com`, `*.example.com`, `localhost:3000`, `localhost:*`) using strict hostname + port parsing so `evil-example.com` cannot match `example.com`.

### 3.3 Rate Limiting (`backend/core/rate_limit.py`)
- Configure `slowapi.Limiter` using client IP (`get_remote_address`) and per-tenant key extraction (`client_id` from path/JSON body or authenticated tenant slug).
- Register custom `RateLimitExceeded` exception handler in [main.py](file:///c:/Project/chatbot-rag/backend/api/main.py) returning JSON matching `ErrorResponse` (`429 Too Many Requests` + `Retry-After`).

---

## 4. Repository Extensions (`backend/repositories/rag_repository.py`)

No breaking schema changes needed—Part 2's `tenants` and `api_keys` tables already have every required column:
- **Tenant management:**
  - `upsert_tenant(client_id, name, allowed_domains, widget_config, is_active) -> TenantRecord`
  - `get_tenant_config(client_id) -> TenantDetail | None` (includes `allowed_domains`, `widget_config`, `is_active`)
  - `update_tenant_settings(client_id, allowed_domains=..., widget_config=..., is_active=...) -> TenantDetail`
- **API key management:**
  - `create_api_key(tenant_id, key_prefix, key_hash, name) -> ApiKeyRecord`
  - `list_api_keys(tenant_id) -> list[ApiKeyRecord]` (never exposes hashes, only `id`, `key_prefix`, `name`, `is_active`, `last_used_at`, `created_at`)
  - `revoke_api_key(tenant_id, key_id) -> bool`
  - `authenticate_api_key(key_hash) -> AuthenticatedTenant | None` (verifies `api_keys.is_active` and `tenants.is_active`, updates `last_used_at`)
- Implement the same methods in `InMemoryRAGRepository` ([fakes.py](file:///c:/Project/chatbot-rag/backend/tests/fakes.py)) so all unit tests remain 100% offline.

---

## 5. Versioned API Routes & Dynamic Public CORS

### 5.1 Versioned Route Layout (`/api/v1/`)
- **Admin Routes (`backend/api/routes/admin.py`, `prefix="/api/v1/admin"`, guarded by `require_admin_key`):**
  - `POST /api/v1/admin/tenants` — create or update a tenant (`client_id`, `name`, `allowed_domains`, `widget_config`).
  - `PATCH /api/v1/admin/tenants/{client_id}` — update `allowed_domains`, `widget_config`, or `is_active`.
  - `POST /api/v1/admin/tenants/{client_id}/keys` — generate a new `sk_live_...` key (returns plaintext key **once**).
  - `GET /api/v1/admin/tenants/{client_id}/keys` — list tenant keys (`key_prefix`, metadata).
  - `DELETE /api/v1/admin/tenants/{client_id}/keys/{key_id}` — revoke a tenant key.
- **Tenant-Authenticated Routes (`prefix="/api/v1"`):**
  - `POST /api/v1/ingest` — guarded by `require_tenant_key` + tenant ownership check + `validate_safe_url()` SSRF check + rate limit (`5/minute`).
  - `POST /api/v1/chat` — guarded by `require_tenant_key` + tenant ownership check + rate limit (`60/minute`).
- **Public Widget Routes (`backend/api/routes/public.py`, `prefix="/api/v1/public"`, zero API keys):**
  - `GET /api/v1/public/widget-config/{client_id}` — guarded by `verify_widget_origin` + rate limit (`120/minute` per IP); returns `{client_id, title, greeting, primary_color, placeholder}`.
  - `POST /api/v1/public/chat` — guarded by `verify_widget_origin` + per-IP & per-tenant rate limits; returns `ChatResponse`.
- **Legacy `/ingest` and `/chat`:** Keep as `deprecated=True` aliases on the same tenant-authenticated handlers (or remove cleanly if you prefer strict `/api/v1/`-only — plan defaults to keeping `deprecated=True` aliases until Part 4 so existing scripts don't break abruptly, while documenting `/api/v1/` as primary).

### 5.2 Dynamic CORS for Public Widget Endpoints (`backend/api/main.py`)
- Standard `CORSMiddleware` with `Settings.allowed_origins_list` covers admin/private routes.
- For `/api/v1/public/*`, browser widgets run on arbitrary customer domains (`tenant.allowed_domains`):
  - Add a lightweight middleware (or explicit `OPTIONS` handler + response CORS headers on `/api/v1/public/*`) that sets `Access-Control-Allow-Origin: <Origin>` **only if** `<Origin>` matches the target tenant's `allowed_domains` (returning `403` on disallowed origins).

---

## 6. Documentation Updates

- Update [API_AND_WIDGET.md](file:///c:/Project/chatbot-rag/docs/API_AND_WIDGET.md), [ARCHITECTURE.md](file:///c:/Project/chatbot-rag/docs/ARCHITECTURE.md), and [README.md](file:///c:/Project/chatbot-rag/README.md):
  - Document `/api/v1/` routes, Admin key vs Tenant `sk_live_...` key onboarding flow, Public widget endpoints (`/api/v1/public/chat`, `/api/v1/public/widget-config/{client_id}`), rate-limit env vars, SSRF protections, and the `gunicorn api.main:app -k uvicorn.workers.UvicornWorker` production command.

---

## 7. Offline Verification Plan (`backend/tests/`)

1. **`backend/tests/test_security.py` (new):**
   - SSRF validator: blocks `file://`, `ftp://`, `http://localhost`, `http://127.0.0.1`, `http://169.254.169.254`, `http://[::1]`, `http://[::ffff:127.0.0.1]`, DNS resolving to private IPs (`10.x`, `172.16.x`, `192.168.x`), and `302` redirects pointing to `127.0.0.1`; allows public domains/IPs.
   - Domain matching: exact host, port matching, `*.example.com` wildcard, rejects `evil-example.com`, rejects empty `allowed_domains`.
   - API key generation/hashing (`sk_live_` prefix, deterministic SHA-256 hash).
2. **`backend/tests/test_api_routes.py` (expanded):**
   - Admin endpoints: create tenant, mint `sk_live_...` key, list keys (no secret leaked), revoke key (`401` afterwards).
   - Tenant isolation: `tenant_a` key gets `403` when calling `/api/v1/ingest` or `/api/v1/chat` with `client_id="tenant_b"`.
   - Public widget endpoints: `GET /api/v1/public/widget-config/{client_id}` and `POST /api/v1/public/chat` succeed with allowed `Origin` (and return proper `Access-Control-Allow-Origin`), return `403` on missing or disallowed `Origin`.
   - SSRF rejection: `POST /api/v1/ingest` with `http://127.0.0.1:8000` returns `400`.
   - Rate limiting: exceeding configured limit returns `429` with `ErrorResponse` JSON.
3. **Existing tests:** `test_scraper.py`, `test_chunker.py`, `test_llm_client.py`, `test_db_models.py`, and `test_retrieval_and_chat.py` all continue to pass offline.
