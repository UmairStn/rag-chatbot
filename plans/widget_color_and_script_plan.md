# Plan: Widget Color Fix & Dual Admin + `<script>` Color Support

> Status: Proposed (awaiting approval before implementation)  
> Scope: `backend/`, `widget/`, `dashboard/` (does **not** touch `plans/MASTER_PLAN.md`)

---

## Why the Chatbot Looked Purple Instead of Updating

1. **Purple fallback defaults in both backend and widget:**
   - `backend/api/routes/public.py` (`GET /api/v1/public/widget-config/{client_id}`) falls back to `#667eea` (the purple-indigo seen in the screenshot) when a tenant's `widget_config.primary_color` is unset or empty.
   - `widget/src/config.ts` (`DEFAULT_PRIMARY_COLOR`) falls back to `#4f46e5` (indigo/purple) before remote config loads.
2. **Stale browser cache & hex input edge cases:**
   - `GET /api/v1/public/widget-config/{client_id}` and `fetchWidgetConfig()` in `widget/src/api.ts` do not set `Cache-Control: no-store` / `cache: "no-store"`, so browsers can keep serving an older config response after saving in the Admin Dashboard.
   - Typing a hex value without `#` (e.g. `1e3a8a`) or saving non-normalized hex in the Admin Dashboard fails `HEX_COLOR_RE` (`^#[0-9a-fA-F]{3,8}$`) silently and falls back to the default color.
3. **`<script>` snippet missing `data-primary-color`:**
   - `WidgetStudioTab.tsx` currently generates `<script src="..." data-api-url="..." data-client-id="...">` without `data-primary-color`, so users cannot specify or copy the color directly in the embed tag from the dashboard.

---

## Planned Changes

### 1. Replace Purple Fallbacks & Normalize Hex Colors (`backend/`)
- **`backend/api/routes/public.py`**:
  - Change default fallback `primary_color` from `#667eea` to `#1e3a8a` (dark blue).
  - Add `Cache-Control: no-store` header on `GET /api/v1/public/widget-config/{client_id}` so Admin Dashboard color updates take effect immediately on reload.
- **`backend/api/models/schemas.py` & `backend/api/routes/admin.py`**:
  - Normalize `widget_config.primary_color` when saving (`PATCH /api/v1/admin/tenants/{client_id}` / `POST /api/v1/admin/tenants`): trim whitespace, prepend `#` if a bare 3/6/8-digit hex string is submitted, and reject malformed non-hex strings cleanly.

### 2. Support & Prioritize `<script data-primary-color="...">` + No-Cache Config (`widget/`)
- **`widget/src/config.ts`**:
  - Change `DEFAULT_PRIMARY_COLOR` from `#4f46e5` to `#1e3a8a`.
  - Allow `sanitizeHexColor` to normalize bare 3/6/8-digit hex (e.g. `"1e3a8a"` -> `"#1e3a8a"`).
  - Keep clear precedence so **both** methods work seamlessly:
    1. **Script / JS override (highest priority):** `window.RAGChatBot.primaryColor` or `<script data-primary-color="#...">` — overrides the backend color immediately when specified in the embed tag.
    2. **Admin Dashboard config:** Fetched from `GET /api/v1/public/widget-config/{client_id}` whenever `data-primary-color` is omitted from `<script>`.
    3. **Fallback:** `#1e3a8a` (dark blue).
- **`widget/src/api.ts`**:
  - Pass `cache: "no-store"` in `fetchWidgetConfig()` so reloads always fetch the latest Admin Dashboard color.
- **Rebuild bundle**:
  - Run `npm run build` in `widget/` to regenerate `widget/rag-chat-widget.umd.js`.

### 3. Admin Dashboard Color Picker, Presets & `<script>` Generator (`dashboard/`)
- **`dashboard/src/components/WidgetStudioTab.tsx`**:
  - Add one-click solid preset swatches (`#1e3a8a` Dark Blue, `#09090b` Black, `#1d4ed8` Royal Blue, `#0f172a` Slate Black) alongside the custom color picker + hex text input.
  - Normalize hex on submit and reload saved tenant config from the API (`await loadTenant()`) right after saving so the UI reflects persisted DB state.
  - Add a toggle (**Include `data-primary-color` in `<script>` snippet**, enabled by default) so the generated copy-paste `<script>` automatically outputs:
    ```html
    <script
      src="https://.../widget/rag-chat-widget.umd.js"
      data-api-url="https://..."
      data-client-id="biz_teq"
      data-primary-color="#1e3a8a"
    ></script>
    ```
    (Unchecking it produces the dynamic snippet without `data-primary-color` so Admin Dashboard changes control the live site remotely without editing the `<script>` tag.)

### 4. Offline Verification
- **`widget/tests/config.test.ts` & `widget/tests/widget.test.ts`**: Update `DEFAULT_PRIMARY_COLOR` expectations (`#1e3a8a`), verify `data-primary-color` overrides remote color, verify omitting `data-primary-color` applies Admin DB color with `cache: "no-store"`, and verify bare hex normalization.
- **`backend/tests/test_admin_dashboard_api.py`**: Verify `PATCH /api/v1/admin/tenants/{client_id}` saves normalized `primary_color` and `GET /api/v1/public/widget-config/{client_id}` returns it with `Cache-Control: no-store` (plus `#1e3a8a` default when unset).
- **`dashboard/tests/App.test.tsx`**: Verify preset/hex color updates live preview and toggles `data-primary-color` inside `embed-snippet`.
- Run offline checks: `pytest` (`backend/`), `npm test && npm run build` (`widget/`), and `npm run typecheck && npm test && npm run build` (`dashboard/`).

---

## After Implementation (User Manual Step)
Rebuild the Docker images so the updated `backend`, `widget`, and `dashboard` assets are served:
```bash
docker compose -f docker/docker-compose.yml up --build
```
