# Part 5 Implementation Plan — Real Shadow DOM Configurable Widget (`widget/src/`)

**Status:** Draft for approval  
**Scope:** Part 5 of [MASTER_PLAN.md](file:///c:/Project/chatbot-rag/plans/MASTER_PLAN.md) (`MASTER_PLAN.md` remains untouched)  
**Builds On:** Part 3 & Part 4 public widget APIs (`GET /api/v1/public/widget-config/{client_id}`, `POST /api/v1/public/chat` with `session_id` + SSE `stream: true`, `DELETE /api/v1/public/sessions/{session_id}`)

---

## 1. Goals & What Gets Fixed

1. **Real Source & Build Pipeline (`widget/src/`):** Replace the orphaned prebuilt `widget/rag-chat-widget.umd.js` with TypeScript source + Vite build pipeline outputting `widget/rag-chat-widget.umd.js` (keeping [widget.Dockerfile](file:///c:/Project/chatbot-rag/docker/widget.Dockerfile) compatible while also exposing `GET /widget/rag-chat-widget.umd.js` from FastAPI if desired).
2. **True Shadow DOM Isolation:** Mount all DOM & CSS inside `attachShadow({ mode: "open" })` so host site styles never break the widget and widget styles never leak into `document.head`.
3. **Dynamic Tenant Branding (Remove Legacy Hardcodes):**
   - Remove `"SettleUp Assistant"`, `"find your perfect home"`, and the hardcoded `http://localhost:3000` default.
   - Auto-load `title`, `greeting`, `primary_color`, and `placeholder` from `GET /api/v1/public/widget-config/{client_id}` with `window.RAGChatBot` / `<script data-*>` overrides taking precedence.
4. **SSE Streaming, Session Memory, Retry & Mobile UX:**
   - Stream responses token-by-token from `POST /api/v1/public/chat` (`stream: true`) with an animated typing indicator.
   - Persist `session_id` per `clientId` in browser storage + add a "New chat / Clear" button calling `DELETE /api/v1/public/sessions/{session_id}`.
   - Render clickable product cards (putting the previously dead `extractProductName()` helper to real use) and verified citations.
   - Add inline Retry button on failed requests and responsive mobile layout (`<= 480px` full-screen sheet).
5. **Automated Offline Widget Tests (`Vitest` + `jsdom`):** Unit-test config resolution, SSE parsing, XSS escaping, Shadow DOM isolation, streaming UI, and retry behavior without needing a live backend.

---

## 2. Project Structure & Build Setup (`widget/`)

- **`widget/package.json`:**
  - `devDependencies`: `vite`, `typescript`, `vitest`, `jsdom`
  - `scripts`: `"build": "vite build"`, `"typecheck": "tsc --noEmit"`, `"test": "vitest run"`
- **`widget/tsconfig.json`:** Strict ES2020 + DOM TypeScript config.
- **`widget/vite.config.ts`:**
  - Library mode (`formats: ["umd"]`, `name: "RAGChatWidget"`, `fileName: () => "rag-chat-widget.umd.js"`).
  - Outputs directly to `widget/` (`outDir: "."`, `emptyOutDir: false` so `src/` and `package.json` are preserved, updating `widget/rag-chat-widget.umd.js` in place for Nginx/FastAPI).
  - Inline all CSS as TypeScript template strings inside Shadow DOM (zero external `.css` file required by host websites).

---

## 3. Widget Source Architecture (`widget/src/`)

| Module | Responsibility |
| :--- | :--- |
| `widget/src/types.ts` | Interfaces for `WidgetUserConfig`, `WidgetThemeConfig`, `ChatMessage`, and SSE events (`meta`, `token`, `done`, `error`) |
| `widget/src/config.ts` | Reads `window.RAGChatBot` and `<script data-client-id data-api-url ...>` attributes; normalizes `apiUrl` (supports passing either base origin `http://localhost:8000` or `http://localhost:8000/api/v1/public`) |
| `widget/src/storage.ts` | Safe `localStorage`/`sessionStorage` wrapper for `session_id` per `clientId` (graceful no-op if storage is blocked in strict iframes) |
| `widget/src/format.ts` | Strict `escapeHtml()`, safe Markdown rendering (bold, bullet/numbered lists, clickable `https://` links), and `extractProductTitle(url)` for readable product cards |
| `widget/src/api.ts` | `fetchWidgetConfig()`, `streamPublicChat()` (`fetch` + `ReadableStream` SSE parser handling split chunks and JSON fallback), and `clearPublicSession()` |
| `widget/src/styles.ts` | Scoped CSS injected into `shadowRoot` (`--rag-primary` dynamic color, dark/light contrast, typing dots animation, product cards, mobile `@media (max-width: 480px)`) |
| `widget/src/widget.ts` | `RagChatWidget` class creating `#rag-chatbot-root` + `attachShadow({ mode: "open" })`, hydrating config, managing state, streaming tokens, retry button, session clear, and `destroy()` |
| `widget/src/index.ts` | Auto-mounts on DOM ready (guarded against double-mounting) and attaches `window.RAGChatBotWidget` control handle |

---

## 4. Backend & Docker Compatibility

- **Optional Direct Script Route (`backend/api/main.py`):**
  - Serve `GET /widget/rag-chat-widget.umd.js` directly from FastAPI (with `Access-Control-Allow-Origin: *` and `Cache-Control`) when `widget/rag-chat-widget.umd.js` exists, so deployments can serve both the widget script and API from a single backend container if desired—while keeping `docker/widget.Dockerfile` (`:8080`) working unchanged.
- **Zero changes required** to existing Part 3/4 backend RAG, database, or auth endpoints—the widget uses `/api/v1/public/widget-config/{client_id}`, `/api/v1/public/chat`, and `/api/v1/public/sessions/{session_id}` as built.

---

## 5. Offline Testing & Documentation Plan

1. **Vitest + `jsdom` Suite (`widget/tests/`):**
   - `config.test.ts`: `apiUrl` normalization, `data-*` attribute + `window.RAGChatBot` override merging.
   - `format.test.ts`: XSS neutralization (`<script>` / `onerror=`), Markdown formatting, `extractProductTitle()` product card labels.
   - `api.test.ts`: Chunked `ReadableStream` SSE parsing (`meta`, partial `token` frames, `done`, `error`) and `DELETE /sessions/{session_id}`.
   - `widget.test.ts`: Real `attachShadow({ mode: "open" })` mounting in `jsdom`, verifying zero `<style>` tags in `document.head`, auto-loaded tenant title/greeting/color/placeholder, typing indicator + streamed tokens, `session_id` persistence, Retry button on failed fetch, and Clear Chat reset.
2. **Backend Tests (`backend/tests/test_api_routes.py`):**
   - Test `GET /widget/rag-chat-widget.umd.js` returns `200` JS with CORS `*`.
3. **Documentation & Session Log:**
   - Update [API_AND_WIDGET.md](file:///c:/Project/chatbot-rag/docs/API_AND_WIDGET.md), [ARCHITECTURE.md](file:///c:/Project/chatbot-rag/docs/ARCHITECTURE.md), [ROADMAP.md](file:///c:/Project/chatbot-rag/docs/ROADMAP.md), [README.md](file:///c:/Project/chatbot-rag/README.md), and `docs/sessions/` with the new embed snippet (`<script data-client-id="..." data-api-url="...">` or `window.RAGChatBot`) and build/test commands (`npm run build`, `npm test`).
