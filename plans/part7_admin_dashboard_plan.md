# Part 7 Implementation Plan — Owner-Only Admin Dashboard UI

**Status:** Draft for approval  
**Scope:** Part 7 of [MASTER_PLAN.md](file:///c:/Project/chatbot-rag/plans/MASTER_PLAN.md) (`MASTER_PLAN.md` remains untouched)  
**Builds On:** Parts 2–6 (PostgreSQL + `pgvector`, multi-tenant `tenants` / `api_keys`, resumable batch `ingest_jobs`, Fernet-decrypted `chat_messages`, `feedback_score`, and `leads`)

---

## 1. Goals & Design Principles

1. **Owner-Only Operator Console (No Public Signup / No User Accounts Table):**
   - The dashboard and backend are strictly for **you (the operator)** to manage all client tenants from one place—clients and end-users never create accounts or log in here.
   - Configured via `.env` (`ADMIN_USERNAME`, `ADMIN_PASSWORD`, `JWT_SECRET_KEY`) with **zero** public signup route and **zero** extra `users` database migration.
2. **Unified Admin Auth (JWT + `X-API-Key`):**
   - `POST /api/v1/auth/login` verifies owner credentials using constant-time `hmac.compare_digest` and issues an HS256 JWT (`PyJWT`, 24h TTL).
   - `GET /api/v1/auth/me` validates the active admin session.
   - Existing `/api/v1/admin/*` endpoints accept **either** `X-API-Key: <MASTER_API_KEY>` (for scripts/automation) **or** `Authorization: Bearer <ADMIN_JWT>` (for the dashboard UI)—zero breaking changes.
3. **Separate Backend URL Support:**
   - Dashboard connects cleanly to a separate backend URL via `VITE_API_URL` (default `http://localhost:8000`, overridable per environment or in the dashboard's Backend URL setting so copy-paste widget `<script>` snippets automatically point to your hosted backend URL).
4. **Strict UI Design System (Zero Gradients):**
   - **No gradients anywhere** (`bg-gradient-*`, `linear-gradient`, `radial-gradient` strictly avoided).
   - Crisp **Black / White / Dark Blue** palette: white/off-white cards (`#ffffff`, `#f8fafc`), `1px` borders (`#e2e8f0`), deep black/slate sidebar & headings (`#09090b`, `#0f172a`), and solid dark blue accents (`#1e3a8a` / `#1d4ed8`) for buttons, active tabs, and progress bars.
5. **Offline Automated Tests:** Backend JWT/admin analytics/ingest tests in `backend/tests/` (`pytest`) and frontend component tests in `dashboard/tests/` (`Vitest` + `@testing-library/react`).

---

## 2. Backend Extensions (`backend/`)

### 2.1 Dependencies & Config (`requirements.txt`, `core/config.py`, `.env.template`)
- **`backend/requirements.txt`:** Add `PyJWT>=2.9.0`.
- **`backend/core/config.py` & `.env.template`:**
  - `admin_username: str` (`ADMIN_USERNAME`, default `"admin"`)
  - `admin_password: str` (`ADMIN_PASSWORD`, falls back to `API_KEY` if unset so local setup works immediately)
  - `jwt_secret_key: str` (`JWT_SECRET_KEY`, falls back to a deterministic SHA-256 derivative of `API_KEY` if unset in dev, with startup warning if empty in production)
  - `jwt_expire_minutes: int` (`JWT_EXPIRE_MINUTES`, default `1440` — 24h)
  - Update `ALLOWED_ORIGINS` default to include `http://localhost:5173,http://127.0.0.1:5173`.

### 2.2 JWT Auth Helpers (`backend/core/jwt_auth.py` + `backend/api/middleware/auth.py`)
- `create_admin_access_token(username, secret, expire_minutes) -> str` (`HS256` via `PyJWT`).
- `decode_admin_access_token(token, secret) -> dict`.
- Update `require_admin_key` (or `require_admin_access`) in `backend/api/middleware/auth.py` to accept **either**:
  - `X-API-Key` matching `Settings.api_key`, **or**
  - `Authorization: Bearer <jwt>` verified against `Settings.jwt_secret_key` (`role == "admin"`).

### 2.3 Repository Additions (`backend/repositories/rag_repository.py` + `tests/fakes.py`)
- `list_ingest_jobs(tenant_id, limit=20) -> list[IngestJobRecord]`
- `get_tenant_analytics(tenant_id, encryption_key="") -> TenantAnalytics`:
  - Counts: `documents`, `chunks`, `products`, `sessions`, `messages`, `thumbs_up`, `thumbs_down`, `leads`.
  - `unanswered_questions`: recent user turns whose assistant reply received `feedback_score == -1` or returned the fallback *"couldn't find relevant information"* message (decrypted via `decrypt_message_content`).
- `update_lead_status(tenant_id, lead_id, status) -> LeadRecord | None` (`"new"` | `"contacted"`).

### 2.4 Auth & Admin Dashboard Endpoints (`backend/api/routes/auth.py` & `admin.py`)
- **`/api/v1/auth` (`auth.py`):**
  - `POST /login` — checks `username` + `password` via `hmac.compare_digest`, returns `{access_token, token_type: "bearer", username, expires_in}`.
  - `GET /me` — returns `{username, role: "admin"}` for valid admin JWT/key.
- **New Admin Endpoints in `/api/v1/admin` (`admin.py`, guarded by unified admin auth):**
  - `POST /tenants/{client_id}/ingest` (`202 Accepted`) — queues `run_ingest_job` for the selected client tenant (reusing SSRF validation & active-job deduplication).
  - `GET /tenants/{client_id}/ingest` — lists recent/active ingestion jobs with live `progress_percent`.
  - `GET /tenants/{client_id}/ingest/{job_id}` — polls single job progress.
  - `GET /tenants/{client_id}/analytics` — returns KPI counts, feedback breakdown, and decrypted unanswered/downvoted questions.
  - `PATCH /tenants/{client_id}/leads/{lead_id}` — marks a captured lead `"new"` or `"contacted"`.

*(Existing `/api/v1/admin/tenants`, `/keys`, `/leads`, and `/data` endpoints already exist and work immediately with the unified Admin JWT!)*

---

## 3. Frontend Dashboard (`dashboard/`)

### 3.1 Tooling & Structure (`dashboard/`)
- `package.json`: React, React DOM, TypeScript, Vite, Tailwind CSS (`tailwindcss`, `@tailwindcss/vite`), Lucide icons (`lucide-react`), Vitest, `@testing-library/react`, `jsdom`.
- **UI Palette:** Solid `#ffffff` / `#f8fafc` surfaces, `#e2e8f0` borders, `#09090b` / `#0f172a` text & sidebar, `#1e3a8a` / `#1d4ed8` primary buttons/badges/progress bars — **zero gradients**.
- **Layout:**
  - **Login Screen:** Clean centered card with Username, Password, and optional Backend API URL field (pre-filled from `VITE_API_URL` or `localStorage`).
  - **Sidebar:** Tenant Switcher dropdown + **"+ New Client Tenant"** modal + navigation tabs (`Overview`, `Train & Ingest`, `Widget & Domains`, `Leads`) + Sign Out.
- **4 Core Tabs (`src/components/`):**
  1. `OverviewTab.tsx`: KPI cards (Documents, Chunks, Products, Messages, 👍/👎 Feedback, Captured Leads) + Unanswered / Downvoted Questions table.
  2. `IngestionTab.tsx`: Website URL / Sitemap / `max_urls` / path-filter form, **live auto-polling progress bar** (`pages_scraped + pages_skipped / total_urls`, `chunks_indexed`), job history table, and "Wipe Tenant Data" confirmation.
  3. `WidgetStudioTab.tsx`:
     - Allowed Domains editor + Business Info editor (`hours`, `email`, `phone`, `address`).
     - Live **Widget Theme Preview** (solid colors, live `title`, `greeting`, `primary_color`, `placeholder`).
     - Copy-paste `<script data-api-url="<BACKEND_URL>" data-client-id="...">` embed snippet + `sk_live_...` API Key mint/revoke manager.
  4. `LeadsTab.tsx`: Captured leads table with status filter (`all` / `new` / `contacted`) and one-click `Mark Contacted` button.

---

## 4. Docker & Ignore Updates

- **`docker/dashboard.Dockerfile` + `docker/dashboard.nginx.conf`:** Multi-stage Node build → `nginx:1.27-alpine` SPA serving (`try_files $uri /index.html`).
- **`docker/docker-compose.yml`:** Add optional `dashboard` service on `${DASHBOARD_PORT:-5173}:80` with `VITE_API_URL` build arg.
- **`.gitignore` & `.dockerignore`:** Exclude `dashboard/node_modules/` and `dashboard/dist/`.

---

## 5. Offline Verification & Documentation Plan

1. **Backend `pytest` (`backend/tests/`):**
   - `test_admin_dashboard_api.py`: Tests `POST /api/v1/auth/login` (`200` JWT, `401` bad creds), `GET /api/v1/auth/me`, Bearer JWT access to `/api/v1/admin/*`, `/tenants/{client_id}/ingest` (`202` + list + poll), `/analytics` (decrypted unanswered questions + feedback counts), and `PATCH /leads/{lead_id}`.
2. **Frontend `Vitest` (`dashboard/tests/`):**
   - Tests Login form + Backend URL configuration, Tenant creation & switcher, Ingestion progress bar polling, Widget Studio live preview + `<script>` copy snippet, Leads status toggle, and verifies no gradient utility classes are used.
3. **Documentation & Session Log:**
   - Update `docs/API_AND_WIDGET.md`, `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `README.md`, and `docs/sessions/`.
