import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Check, Copy, KeyRound, Plus, Save, Trash2 } from "lucide-react";
import {
  createTenantKey,
  getTenantDetail,
  listTenantKeys,
  revokeTenantKey,
  updateTenantSettings,
} from "../api";
import type { AdminSession, ApiKeyInfo } from "../types";

interface WidgetStudioTabProps {
  session: AdminSession;
  clientId: string;
  onUnauthorized: () => void;
}

const COLOR_PRESETS = [
  { label: "Dark Blue", hex: "#1e3a8a" },
  { label: "Black", hex: "#09090b" },
  { label: "Royal Blue", hex: "#1d4ed8" },
  { label: "Slate", hex: "#0f172a" },
] as const;

const HEX_COLOR_RE = /^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i;

function normalizeHexColor(raw: string, fallback = "#1e3a8a"): string {
  const trimmed = raw.trim();
  if (!trimmed) return fallback;
  const candidate = trimmed.startsWith("#") ? trimmed : `#${trimmed}`;
  return HEX_COLOR_RE.test(candidate) ? candidate.toLowerCase() : fallback;
}

export function WidgetStudioTab({ session, clientId, onUnauthorized }: WidgetStudioTabProps) {
  const [name, setName] = useState("");
  const [domainsText, setDomainsText] = useState("");
  const [title, setTitle] = useState("AI Assistant");
  const [greeting, setGreeting] = useState("Hello! How can I help you today?");
  const [primaryColor, setPrimaryColor] = useState("#1e3a8a");
  const [includeColorInScript, setIncludeColorInScript] = useState(true);
  const [placeholder, setPlaceholder] = useState("Type your message...");
  const [hours, setHours] = useState("");
  const [bizEmail, setBizEmail] = useState("");
  const [bizPhone, setBizPhone] = useState("");
  const [bizAddress, setBizAddress] = useState("");

  const [keys, setKeys] = useState<ApiKeyInfo[]>([]);
  const [newKeyName, setNewKeyName] = useState("server");
  const [createdSecret, setCreatedSecret] = useState<string | null>(null);
  const [copiedSnippet, setCopiedSnippet] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadTenant = useCallback(async () => {
    try {
      const [detail, keyList] = await Promise.all([
        getTenantDetail(session.apiUrl, session.token, clientId),
        listTenantKeys(session.apiUrl, session.token, clientId),
      ]);
      setName(detail.name);
      setDomainsText((detail.allowed_domains || []).join("\n"));
      setTitle(detail.widget_config?.title || `${detail.name} Assistant`);
      setGreeting(detail.widget_config?.greeting || "Hello! How can I help you today?");
      setPrimaryColor(detail.widget_config?.primary_color || "#1e3a8a");
      setPlaceholder(detail.widget_config?.placeholder || "Type your message...");
      setHours(detail.business_info?.hours || "");
      setBizEmail(detail.business_info?.email || "");
      setBizPhone(detail.business_info?.phone || "");
      setBizAddress(detail.business_info?.address || "");
      setKeys(keyList);
    } catch (err: unknown) {
      if ((err as { status?: number })?.status === 401) onUnauthorized();
      else setError(err instanceof Error ? err.message : "Failed to load tenant settings.");
    }
  }, [session.apiUrl, session.token, clientId, onUnauthorized]);

  useEffect(() => {
    setCreatedSecret(null);
    setNotice(null);
    setError(null);
    void loadTenant();
  }, [loadTenant]);

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setSaving(true);
    setNotice(null);
    setError(null);
    try {
      const domains = domainsText
        .split(/\r?\n|,/)
        .map((d) => d.trim())
        .filter(Boolean);

      const normalizedColor = normalizeHexColor(primaryColor);
      setPrimaryColor(normalizedColor);

      await updateTenantSettings(session.apiUrl, session.token, clientId, {
        name,
        allowed_domains: domains,
        widget_config: {
          title,
          greeting,
          primary_color: normalizedColor,
          placeholder,
        },
        business_info: {
          hours,
          email: bizEmail,
          phone: bizPhone,
          address: bizAddress,
        },
      });
      await loadTenant();
      setNotice("Saved widget settings, allowed domains, and business info.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSaving(false);
    }
  }

  async function handleMintKey() {
    setError(null);
    try {
      const created = await createTenantKey(session.apiUrl, session.token, clientId, newKeyName || "default");
      setCreatedSecret(created.api_key);
      void loadTenant();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create API key.");
    }
  }

  async function handleRevokeKey(keyId: string) {
    try {
      await revokeTenantKey(session.apiUrl, session.token, clientId, keyId);
      void loadTenant();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to revoke API key.");
    }
  }

  const resolvedColor = normalizeHexColor(primaryColor);
  const colorPickerValue = /^#[0-9a-f]{6}$/i.test(resolvedColor) ? resolvedColor : "#1e3a8a";
  const colorAttrLine = includeColorInScript ? `\n  data-primary-color="${resolvedColor}"` : "";
  const embedSnippet = `<script\n  src="${session.apiUrl}/widget/rag-chat-widget.umd.js"\n  data-api-url="${session.apiUrl}"\n  data-client-id="${clientId}"${colorAttrLine}\n></script>`;

  async function handleCopySnippet() {
    try {
      await navigator.clipboard.writeText(embedSnippet);
      setCopiedSnippet(true);
      window.setTimeout(() => setCopiedSnippet(false), 1800);
    } catch {
      // clipboard blocked in headless test env
    }
  }

  return (
    <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
      <div className="xl:col-span-2 space-y-6">
        <form
          onSubmit={handleSave}
          className="bg-white border border-slate-200 rounded-xl p-6 space-y-5"
        >
          <h2 className="text-base font-semibold text-zinc-950">
            Domains, Widget Branding & Business Info
          </h2>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="tenant-name" className="block text-xs font-medium text-zinc-900 mb-1">
                Tenant Display Name
              </label>
              <input
                id="tenant-name"
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
              />
            </div>
            <div>
              <label htmlFor="widget-color" className="block text-xs font-medium text-zinc-900 mb-1">
                Widget Primary Color (Hex)
              </label>
              <div className="flex gap-2">
                <input
                  id="widget-color"
                  type="color"
                  value={colorPickerValue}
                  onChange={(e) => setPrimaryColor(e.target.value)}
                  className="w-11 h-9 p-0.5 border border-slate-300 rounded-lg bg-white cursor-pointer"
                />
                <input
                  type="text"
                  aria-label="Widget Primary Color Hex Text"
                  value={primaryColor}
                  onChange={(e) => setPrimaryColor(e.target.value)}
                  className="flex-1 px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
                />
              </div>
              <div className="flex flex-wrap items-center gap-1.5 mt-2">
                {COLOR_PRESETS.map((preset) => (
                  <button
                    key={preset.hex}
                    type="button"
                    onClick={() => setPrimaryColor(preset.hex)}
                    className={`inline-flex items-center gap-1.5 px-2 py-1 rounded border text-[11px] font-medium cursor-pointer ${
                      resolvedColor === preset.hex
                        ? "border-blue-900 bg-slate-100 text-zinc-950"
                        : "border-slate-200 bg-white text-slate-700 hover:border-slate-400"
                    }`}
                  >
                    <span
                      className="w-2.5 h-2.5 rounded-full inline-block"
                      style={{ backgroundColor: preset.hex }}
                    />
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label htmlFor="widget-title" className="block text-xs font-medium text-zinc-900 mb-1">
                Widget Title
              </label>
              <input
                id="widget-title"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
              />
            </div>
            <div>
              <label htmlFor="widget-placeholder" className="block text-xs font-medium text-zinc-900 mb-1">
                Input Placeholder
              </label>
              <input
                id="widget-placeholder"
                type="text"
                value={placeholder}
                onChange={(e) => setPlaceholder(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
              />
            </div>
          </div>

          <div>
            <label htmlFor="widget-greeting" className="block text-xs font-medium text-zinc-900 mb-1">
              Initial Greeting
            </label>
            <input
              id="widget-greeting"
              type="text"
              value={greeting}
              onChange={(e) => setGreeting(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
            />
          </div>

          <div>
            <label htmlFor="allowed-domains" className="block text-xs font-medium text-zinc-900 mb-1">
              Allowed Website Domains (one per line)
            </label>
            <textarea
              id="allowed-domains"
              rows={3}
              value={domainsText}
              onChange={(e) => setDomainsText(e.target.value)}
              placeholder={"https://client-shop.com\nhttps://www.client-shop.com"}
              className="w-full px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg bg-white text-zinc-950 focus:outline-none focus:border-blue-900"
            />
          </div>

          <div className="pt-2 border-t border-slate-200">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500 mb-3">
              Structured Business Info (used by get_business_info tool)
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <input
                type="text"
                value={hours}
                onChange={(e) => setHours(e.target.value)}
                placeholder="Hours (e.g. Mon-Fri 9am-6pm)"
                className="px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950"
              />
              <input
                type="email"
                value={bizEmail}
                onChange={(e) => setBizEmail(e.target.value)}
                placeholder="Support Email"
                className="px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950"
              />
              <input
                type="text"
                value={bizPhone}
                onChange={(e) => setBizPhone(e.target.value)}
                placeholder="Support Phone"
                className="px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950"
              />
              <input
                type="text"
                value={bizAddress}
                onChange={(e) => setBizAddress(e.target.value)}
                placeholder="Store / Office Address"
                className="px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white text-zinc-950"
              />
            </div>
          </div>

          {error && (
            <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
              {error}
            </div>
          )}
          {notice && (
            <div className="text-xs text-blue-900 bg-slate-100 border border-slate-200 rounded-lg px-3 py-2">
              {notice}
            </div>
          )}

          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-900 hover:bg-blue-800 disabled:opacity-60 text-white text-sm font-medium cursor-pointer"
          >
            <Save className="w-4 h-4" />
            {saving ? "Saving..." : "Save Configuration"}
          </button>
        </form>

        <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-zinc-950 flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-blue-900" />
              Tenant Server API Keys (`sk_live_...`)
            </h2>
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={newKeyName}
                onChange={(e) => setNewKeyName(e.target.value)}
                placeholder="key label"
                className="px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
              />
              <button
                type="button"
                onClick={handleMintKey}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-zinc-950 hover:bg-zinc-800 text-white text-xs font-medium cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                Mint Key
              </button>
            </div>
          </div>

          {createdSecret && (
            <div className="bg-slate-100 border border-blue-900 rounded-lg p-3 text-xs space-y-1">
              <div className="font-semibold text-zinc-950">Copy your new API key now (shown once):</div>
              <code className="block font-mono text-blue-900 break-all">{createdSecret}</code>
            </div>
          )}

          {keys.length === 0 ? (
            <p className="text-xs text-slate-500">No tenant keys created yet.</p>
          ) : (
            <div className="divide-y divide-slate-200">
              {keys.map((k) => (
                <div key={k.id} className="py-2.5 flex items-center justify-between text-xs">
                  <div>
                    <span className="font-mono font-semibold text-zinc-950">{k.key_prefix}...</span>
                    <span className="ml-2 text-slate-600">{k.name}</span>
                    {!k.is_active && (
                      <span className="ml-2 px-1.5 py-0.5 rounded bg-slate-200 text-slate-600">
                        Revoked
                      </span>
                    )}
                  </div>
                  {k.is_active && (
                    <button
                      type="button"
                      onClick={() => void handleRevokeKey(k.id)}
                      className="text-red-700 hover:underline inline-flex items-center gap-1 cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      Revoke
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="space-y-6">
        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
          <h2 className="text-sm font-semibold text-zinc-950">Live Widget Preview</h2>
          <div
            data-testid="widget-preview"
            className="border border-slate-200 rounded-xl overflow-hidden bg-slate-50"
          >
            <div
              className="px-4 py-3 text-white flex items-center justify-between"
              style={{ backgroundColor: primaryColor }}
            >
              <span className="text-sm font-semibold truncate">{title}</span>
              <span className="text-xs opacity-80">×</span>
            </div>
            <div className="p-4 space-y-3 min-h-[160px]">
              <div className="inline-block max-w-[85%] bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs text-zinc-900">
                {greeting}
              </div>
              <div className="flex justify-end">
                <div
                  className="inline-block max-w-[85%] rounded-xl px-3 py-2 text-xs text-white"
                  style={{ backgroundColor: primaryColor }}
                >
                  What are your top products?
                </div>
              </div>
            </div>
            <div className="p-3 bg-white border-t border-slate-200 flex items-center gap-2">
              <input
                type="text"
                readOnly
                value=""
                placeholder={placeholder}
                className="flex-1 px-3 py-1.5 text-xs border border-slate-300 rounded-full bg-white text-zinc-950"
              />
              <span
                className="w-7 h-7 rounded-full text-white text-xs flex items-center justify-center"
                style={{ backgroundColor: primaryColor }}
              >
                ➤
              </span>
            </div>
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-950">Embed Snippet</h2>
            <button
              type="button"
              onClick={handleCopySnippet}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-zinc-950 hover:bg-zinc-800 text-white text-xs cursor-pointer"
            >
              {copiedSnippet ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
              {copiedSnippet ? "Copied" : "Copy"}
            </button>
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-slate-600 cursor-pointer">
            <input
              type="checkbox"
              checked={includeColorInScript}
              onChange={(e) => setIncludeColorInScript(e.target.checked)}
              className="accent-blue-900"
            />
            <span>
              Include <code>data-primary-color</code> in <code>&lt;script&gt;</code> snippet (uncheck to control remotely via Admin only)
            </span>
          </label>
          <pre
            data-testid="embed-snippet"
            className="p-3 rounded-lg bg-zinc-950 text-slate-100 text-xs font-mono overflow-x-auto"
          >
            {embedSnippet}
          </pre>
        </div>
      </div>
    </div>
  );
}
