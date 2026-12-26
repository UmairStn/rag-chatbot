import { describe, expect, it } from "vitest";
import { normalizeApiBase, resolveWidgetConfig, sanitizeHexColor } from "../src/config";

describe("widget config resolution", () => {
  it("normalizes apiUrl whether passed as origin or full public path", () => {
    expect(normalizeApiBase("https://api.example.com/")).toBe("https://api.example.com");
    expect(normalizeApiBase("https://api.example.com/api/v1/public")).toBe("https://api.example.com");
    expect(normalizeApiBase("https://api.example.com/api/v1/public/chat")).toBe("https://api.example.com");
    expect(normalizeApiBase(undefined)).toBe("http://localhost:8000");
  });

  it("sanitizes and normalizes hex colors and rejects CSS injection", () => {
    expect(sanitizeHexColor("#112233")).toBe("#112233");
    expect(sanitizeHexColor("09090B")).toBe("#09090b");
    expect(sanitizeHexColor("red; background: url(evil)")).toBe("#1e3a8a");
  });

  it("merges window.RAGChatBot and script data-* attributes cleanly", () => {
    document.body.innerHTML = `<script src="https://cdn.myapi.com/widget/rag-chat-widget.umd.js" data-client-id="attr_shop" data-title="Attr Title" data-position="bottom-left" data-primary-color="09090b"></script>`;

    const resolvedFromAttrs = resolveWidgetConfig({}, document);
    expect(resolvedFromAttrs.apiBase).toBe("https://cdn.myapi.com");
    expect(resolvedFromAttrs.publicApiBase).toBe("https://cdn.myapi.com/api/v1/public");
    expect(resolvedFromAttrs.clientId).toBe("attr_shop");
    expect(resolvedFromAttrs.title).toBe("Attr Title");
    expect(resolvedFromAttrs.position).toBe("bottom-left");
    expect(resolvedFromAttrs.primaryColor).toBe("#09090b");
    expect(resolvedFromAttrs.overrides.primaryColor).toBe("#09090b");

    document.body.innerHTML = `<script src="https://cdn.myapi.com/widget/rag-chat-widget.umd.js" data-client-id="attr_shop" data-primary-color="not-a-color"></script>`;
    const invalidAttr = resolveWidgetConfig({}, document);
    expect(invalidAttr.primaryColor).toBe("#1e3a8a");
    expect(invalidAttr.overrides.primaryColor).toBeUndefined();

    const resolvedFromGlobal = resolveWidgetConfig(
      {
        apiUrl: "https://override.example.com/api/v1/public",
        clientId: "global_shop",
        primaryColor: "#0ea5e9",
      },
      document
    );
    expect(resolvedFromGlobal.apiBase).toBe("https://override.example.com");
    expect(resolvedFromGlobal.clientId).toBe("global_shop");
    expect(resolvedFromGlobal.primaryColor).toBe("#0ea5e9");
  });
});
