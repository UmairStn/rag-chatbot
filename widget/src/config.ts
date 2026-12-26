import type { ResolvedWidgetConfig, WidgetPosition, WidgetUserConfig } from "./types";

const DEFAULT_API_BASE = "http://localhost:8000";
const DEFAULT_TITLE = "AI Assistant";
const DEFAULT_GREETING = "Hello! How can I help you today?";
const DEFAULT_PRIMARY_COLOR = "#1e3a8a";
const DEFAULT_PLACEHOLDER = "Type your message...";
const HEX_COLOR_RE = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/;

export function sanitizeHexColor(value: string | undefined, fallback = DEFAULT_PRIMARY_COLOR): string {
  const cleaned = (value || "").trim();
  if (!cleaned) return fallback;
  const candidate = cleaned.startsWith("#") ? cleaned : `#${cleaned}`;
  return HEX_COLOR_RE.test(candidate) ? candidate.toLowerCase() : fallback;
}

export function normalizeApiBase(rawUrl: string | undefined, fallbackOrigin = DEFAULT_API_BASE): string {
  const trimmed = (rawUrl || "").trim().replace(/\/+$/, "");
  if (!trimmed) {
    return fallbackOrigin.replace(/\/+$/, "");
  }
  return trimmed
    .replace(/\/api\/v1\/public\/chat$/i, "")
    .replace(/\/api\/v1\/public$/i, "")
    .replace(/\/chat$/i, "")
    .replace(/\/+$/, "");
}

function readScriptAttributes(doc: Document): Partial<WidgetUserConfig> & { scriptOrigin?: string } {
  const current = doc.currentScript as HTMLScriptElement | null;
  const candidate =
    current ||
    (doc.querySelector('script[src*="rag-chat-widget"]') as HTMLScriptElement | null);
  if (!candidate) {
    return {};
  }

  let scriptOrigin: string | undefined;
  if (candidate.src) {
    try {
      const parsed = new URL(candidate.src, doc.location?.href || DEFAULT_API_BASE);
      if (parsed.pathname.includes("/widget/")) {
        scriptOrigin = parsed.origin;
      }
    } catch {
      scriptOrigin = undefined;
    }
  }

  const ds = candidate.dataset || {};
  const position: WidgetPosition | undefined =
    ds.position === "bottom-left" || ds.position === "bottom-right" ? ds.position : undefined;

  return {
    apiUrl: ds.apiUrl || undefined,
    clientId: ds.clientId || undefined,
    title: ds.title || undefined,
    greeting: ds.greeting || undefined,
    primaryColor: ds.primaryColor || undefined,
    placeholder: ds.placeholder || undefined,
    stream: ds.stream === "false" ? false : ds.stream === "true" ? true : undefined,
    position,
    scriptOrigin,
  };
}

export function resolveWidgetConfig(
  globalConfig?: WidgetUserConfig,
  doc: Document | undefined = typeof document !== "undefined" ? document : undefined
): ResolvedWidgetConfig {
  const winCfg =
    globalConfig ??
    (typeof window !== "undefined"
      ? (window as unknown as { RAGChatBot?: WidgetUserConfig }).RAGChatBot
      : undefined) ??
    {};

  const attrCfg = doc ? readScriptAttributes(doc) : {};
  const apiBase = normalizeApiBase(
    winCfg.apiUrl ?? attrCfg.apiUrl,
    attrCfg.scriptOrigin || DEFAULT_API_BASE
  );

  const clientId = (winCfg.clientId ?? attrCfg.clientId ?? "default").trim() || "default";
  const titleOverride = winCfg.title ?? attrCfg.title;
  const greetingOverride = winCfg.greeting ?? attrCfg.greeting;
  const colorOverride = winCfg.primaryColor ?? attrCfg.primaryColor;
  const placeholderOverride = winCfg.placeholder ?? attrCfg.placeholder;
  const position: WidgetPosition =
    winCfg.position ?? attrCfg.position ?? "bottom-right";

  const validColorOverride = colorOverride
    ? sanitizeHexColor(colorOverride, "") || undefined
    : undefined;

  return {
    apiBase,
    publicApiBase: `${apiBase}/api/v1/public`,
    clientId,
    title: (titleOverride || "").trim() || DEFAULT_TITLE,
    greeting: (greetingOverride || "").trim() || DEFAULT_GREETING,
    primaryColor: validColorOverride || DEFAULT_PRIMARY_COLOR,
    placeholder: (placeholderOverride || "").trim() || DEFAULT_PLACEHOLDER,
    stream: winCfg.stream ?? attrCfg.stream ?? true,
    position,
    overrides: {
      title: titleOverride,
      greeting: greetingOverride,
      primaryColor: validColorOverride,
      placeholder: placeholderOverride,
    },
  };
}
