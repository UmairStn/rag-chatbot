# Part 6 Implementation Plan — Bounded Agentic RAG, Citations, Leads & Feedback

**Status:** Draft for approval  
**Scope:** Part 6 of [MASTER_PLAN.md](file:///c:/Project/chatbot-rag/plans/MASTER_PLAN.md) (`MASTER_PLAN.md` remains untouched)  
**Builds On:** Parts 2–5 (`products` & `chat_messages.feedback_score` already exist in [models.py](file:///c:/Project/chatbot-rag/backend/db/models.py); Shadow DOM widget already streams `meta`/`token`/`done` events)

---

## 1. Goals & Design Principles

1. **Bounded Agentic Tool-Calling (`max_steps <= 3`):** Replace the single static retrieval path with a bounded Gemini function-calling workflow over 4 structured tools:
   - `search_knowledge_base` — hybrid `pgvector` + `tsvector` + BM25 RRF + parent expansion
   - `search_products` — structured SQL search over `products` (name, SKU, price, availability) with knowledge-base fallback
   - `get_business_info` — reads structured `tenant.business_info` (hours, email, phone, address, policies) with zero vector overhead
   - `capture_lead` — saves visitor contact info + inquiry into `leads` when the website lacks the answer or the user requests follow-up
2. **Strict Grounded Citations & Verified Links:** Track structured `citations` (`title`, `url`, `section_title`) directly from tool outputs, return `citations` + `message_id` in `ChatResponse` and SSE `done` events, and strip any unverified URLs.
3. **User Feedback Loop (`POST /api/v1/public/feedback`):** Allow widget visitors (origin-guarded + rate-limited) to rate assistant responses (`+1` / `-1` stored on `chat_messages.feedback_score`), and expose `GET /api/v1/admin/tenants/{client_id}/leads` for Part 7's dashboard.
4. **Free-Tier Quota Protection:** Keep greeting fast-path at 0 LLM calls, enforce `AGENT_MAX_STEPS=3` (hard-capped `<= 3`), and synthesize streamed responses with a single final `:streamGenerateContent?alt=sse` call after tool resolution.
5. **100% Offline Verification:** Test tool dispatch, `max_steps` enforcement, lead capture, citations, feedback persistence, and widget 👍/👎 UI completely offline via `pytest` and `Vitest`.

---

## 2. Database Schema & Configuration

### 2.1 Alembic Migration (`003_part6_leads_and_business_info.py` + `backend/db/models.py`)
- **`tenants`:** Add `business_info` (`JSONB`, default `{}`) for structured store/contact details (hours, support email, phone, address, shipping/return summary).
- **`leads` (new table, cascades on `tenant_id` delete):**
  - `id` (UUID PK), `tenant_id` (FK -> `tenants.id` `ON DELETE CASCADE`, indexed)
  - `session_id` (FK -> `chat_sessions.id` `ON DELETE SET NULL`, nullable)
  - `name` (`String(255)`), `email` (`String(255)`), `phone` (`String(64)`), `inquiry` (`Text`), `source_query` (`Text`)
  - `status` (`String(32)`, default `"new"`), `created_at` (`DateTime(timezone=True)`)
- **`chat_messages`:** Already has `sources` (`JSONB`), `product_links` (`JSONB`), and `feedback_score` (`SmallInteger`).

### 2.2 Settings (`backend/core/config.py`, `.env.template`)
- `agentic_rag_enabled: bool` (`AGENTIC_RAG_ENABLED`, default `True`)
- `agent_max_steps: int` (`AGENT_MAX_STEPS`, default `3`, clamped `1..3`)
- `rate_limit_feedback: str` (`RATE_LIMIT_FEEDBACK`, default `"30/minute"`)

---

## 3. Repository & Gemini Tool-Calling Extensions

### 3.1 Repository Additions (`backend/repositories/rag_repository.py` + `backend/tests/fakes.py`)
- `search_products(tenant_id, query, max_price=None, in_stock_only=False, limit=10) -> list[ProductRecord]` (case-insensitive `ILIKE` / token matching across `name`, `sku`, `description`, optional numeric price ceiling & availability filter).
- `get_tenant_business_info(tenant_id) -> dict[str, Any]`
- `create_lead(tenant_id, session_id, *, name="", email="", phone="", inquiry="", source_query="") -> LeadRecord`
- `list_leads(tenant_id, limit=50, offset=0) -> list[LeadRecord]`
- `append_chat_turn(...) -> uuid.UUID` (returns the persisted assistant `message_id` so callers/widget can submit feedback against it).
- `record_message_feedback(tenant_id, external_session_id, message_id, rating: int) -> bool` (verifies assistant message belongs to `(tenant_id, session_id)` and updates `feedback_score` to `1` or `-1`).

### 3.2 Gemini Function Calling (`backend/services/llm_client.py`)
- Add `ToolCall` & `ToolTurnResult` dataclasses and `generate_with_tools(system_prompt, contents, tools, temperature=0.2)` to `ChatProvider` / `GeminiRestClient`:
  - Sends Gemini REST `tools: [{"functionDeclarations": ...}]` and `toolConfig: {"functionCallingConfig": {"mode": "AUTO"}}`.
  - Parses `functionCall` parts (`name`, `args`) or final `text` response.
  - Default implementation on `ChatProvider` falls back cleanly for simple mocks, while `GeminiRestClient` supports full Gemini REST multi-turn `functionCall` / `functionResponse` payloads.

---

## 4. Bounded Agentic Workflow (`backend/services/agent_tools.py` + `chatbot.py`)

### 4.1 Structured Tools (`backend/services/agent_tools.py`)
1. `search_knowledge_base(query: str)`:
   - Runs conditional rewrite (if needed) + `embed_query` + `hybrid_search_candidates` + `fuse_and_expand_results`.
   - Returns formatted parent chunks, extracted `citations`, and `product_links`.
2. `search_products(query: str, max_price: float | None = None, in_stock_only: bool = False)`:
   - Queries Postgres `products` table; if no structured matches exist, automatically supplements from `search_knowledge_base`.
   - Returns structured product cards (name, SKU, price, currency, availability, url) + `citations` + `product_links`.
3. `get_business_info()`:
   - Returns `tenant.business_info` (hours, email, phone, address, summary) plus a lightweight knowledge fallback if `business_info` is empty.
4. `capture_lead(name: str = "", email: str = "", phone: str = "", inquiry: str = "")`:
   - Validates that at least `email` or `phone` is present (asks politely if missing instead of storing empty rows), writes to `leads`, and returns confirmation.

### 4.2 Bounded Execution Loop (`chatbot.py`)
- Keeps greeting fast-path (0 LLM calls).
- When `AGENTIC_RAG_ENABLED=True`:
  - Runs at most `AGENT_MAX_STEPS` (max `3`) tool-calling steps:
    - Step executes tool calls returned by `generate_with_tools` and appends `functionResponse` parts to `contents`.
    - Collects verified `citations` and `product_links` exclusively from tool outputs.
    - If `max_steps` is reached without a final text answer, runs one grounded synthesis call using collected tool context (or streams it via `stream_generate` when `stream=True`).
- Guarantees no hallucinated citations and caps worst-case API usage cleanly.

---

## 5. API Routes, Schemas & Widget Upgrades

### 5.1 Backend Routes (`schemas.py`, `admin.py`, `public.py`, `chat.py`)
- **`ChatResponse` & SSE `done` event:** Add `message_id: UUID | None = None` and `citations: list[CitationItem] | None = None`.
- **`TenantUpsertRequest` / `TenantUpdateRequest` / `TenantResponse`:** Support `business_info: dict[str, Any]`.
- **`POST /api/v1/public/feedback` (`public.py`):**
  - Guarded by `verify_widget_origin` + `rate_limit_feedback`.
  - Accepts `FeedbackRequest(client_id, session_id, message_id, rating)` (`1` or `-1`), persists `feedback_score`, returns `FeedbackResponse(status="success", message_id, rating)`.
- **`GET /api/v1/admin/tenants/{client_id}/leads` (`admin.py`):**
  - Guarded by `require_admin_key`, returns paginated captured leads for the tenant.

### 5.2 Widget Updates (`widget/src/`)
- Update `types.ts`, `api.ts`, `format.ts`, `styles.ts`, and `widget.ts`:
  - Render compact clickable **Sources** citation chips below grounded bot answers.
  - Render 👍 / 👎 feedback buttons on completed assistant messages (when `message_id` is returned) calling `POST /api/v1/public/feedback` and showing selected state.
  - Rebuild `widget/rag-chat-widget.umd.js` via `npm run build`.

---

## 6. Offline Verification & Docs Plan

1. **Backend `pytest` (`backend/tests/`):**
   - `test_agentic_rag.py` (new): Tests `search_products`, `search_knowledge_base`, `get_business_info`, `capture_lead`, `max_steps <= 3` cap, and strict citation provenance.
   - `test_api_routes.py`: Tests `POST /api/v1/public/feedback` (`200`, `403` bad origin, `404` unknown message), `GET /api/v1/admin/tenants/{client_id}/leads`, and `business_info` on `/api/v1/admin/tenants`.
   - `test_db_models.py` & `test_llm_client.py`: Verifies `leads` + `tenants.business_info` schema, migration `003`, and `GeminiRestClient.generate_with_tools` mocked payload/parsing.
2. **Widget `Vitest` (`widget/tests/`):**
   - Tests rendering citation chips and firing `POST /api/v1/public/feedback` on 👍/👎 click.
3. **Docs & Session Log:**
   - Update `docs/API_AND_WIDGET.md`, `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `README.md`, and `docs/sessions/`.
