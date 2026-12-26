import { beforeEach, describe, expect, it, vi } from "vitest";
import { resolveWidgetConfig } from "../src/config";
import { RagChatWidget } from "../src/widget";

function sseResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c));
      controller.close();
    },
  });
  return new Response(body, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

describe("RagChatWidget Shadow DOM lifecycle", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
    document.body.innerHTML = "";
    localStorage.clear();
  });

  it("mounts inside Shadow DOM without leaking styles to document.head and hydrates tenant branding", async () => {
    const fakeFetch = vi.fn(async (url: string) => {
      if (url.includes("/widget-config/shop_001")) {
        return new Response(
          JSON.stringify({
            client_id: "shop_001",
            title: "Acme Support",
            greeting: "Hi! Ask Acme anything.",
            primary_color: "#059669",
            placeholder: "Ask about Acme gear...",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response(null, { status: 404 });
    });

    const cfg = resolveWidgetConfig({ apiUrl: "https://api.example.com", clientId: "shop_001" }, document);
    const widget = new RagChatWidget(cfg, fakeFetch as unknown as typeof fetch);

    // Zero <style> injected into host document.head
    expect(document.head.querySelectorAll("style").length).toBe(0);

    const root = document.getElementById("rag-chatbot-root");
    expect(root).not.toBeNull();
    expect(root?.shadowRoot).not.toBeNull();

    await vi.waitFor(() => {
      const title = widget.getShadowRoot().querySelector(".rag-header-title")?.textContent;
      expect(title).toBe("Acme Support");
    });

    const shadow = widget.getShadowRoot();
    expect(shadow.querySelector(".rag-messages")?.textContent).toContain("Hi! Ask Acme anything.");
    expect((shadow.querySelector(".rag-input") as HTMLInputElement).placeholder).toBe(
      "Ask about Acme gear..."
    );
    expect(shadow.querySelector("style")?.textContent).toContain("#059669");
    expect(fakeFetch).toHaveBeenCalledWith(
      "https://api.example.com/api/v1/public/widget-config/shop_001",
      expect.objectContaining({ cache: "no-store" })
    );

    widget.destroy();
  });

  it("lets script data-primary-color override remote widget-config color", async () => {
    document.body.innerHTML = `<script src="https://api.example.com/widget/rag-chat-widget.umd.js" data-client-id="shop_001" data-primary-color="#09090b"></script>`;
    const fakeFetch = vi.fn(async (url: string) => {
      if (url.includes("/widget-config/shop_001")) {
        return new Response(
          JSON.stringify({
            client_id: "shop_001",
            title: "Acme Support",
            greeting: "Hi!",
            primary_color: "#059669",
            placeholder: "Ask...",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response(null, { status: 404 });
    });

    const cfg = resolveWidgetConfig(undefined, document);
    const widget = new RagChatWidget(cfg, fakeFetch as unknown as typeof fetch);

    await vi.waitFor(() => {
      expect(widget.getShadowRoot().querySelector(".rag-header-title")?.textContent).toBe(
        "Acme Support"
      );
    });
    expect(widget.getShadowRoot().querySelector("style")?.textContent).toContain("#09090b");
    expect(widget.getShadowRoot().querySelector("style")?.textContent).not.toContain("#059669");

    widget.destroy();
  });

  it("streams tokens, persists session_id, supports retry on error, and clears session", async () => {
    let chatAttempt = 0;
    const fakeFetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/widget-config/")) {
        return new Response(null, { status: 404 });
      }
      if (init?.method === "DELETE") {
        return new Response(JSON.stringify({ status: "success", deleted: true }), { status: 200 });
      }
      chatAttempt += 1;
      if (chatAttempt === 1) {
        return new Response(JSON.stringify({ message: "Temporary outage" }), {
          status: 502,
          headers: { "Content-Type": "application/json" },
        });
      }
      return sseResponse([
        'event: meta\ndata: {"session_id":"sess_xyz","product_links":["https://shop.example.com/products/bolt-sku-900"],"citations":[{"title":"Bolt Spec","url":"https://shop.example.com/products/bolt-sku-900","section_title":"Pricing"}]}\n\n',
        'event: token\ndata: {"text":"Bolt SKU-900 is $49.99."}\n\n',
        'event: done\ndata: {"session_id":"sess_xyz","message_id":"msg_123","answer":"Bolt SKU-900 is $49.99."}\n\n',
      ]);
    });

    const cfg = resolveWidgetConfig({ apiUrl: "https://api.example.com", clientId: "shop_001" }, document);
    const widget = new RagChatWidget(cfg, fakeFetch as unknown as typeof fetch);
    widget.open();

    const shadow = widget.getShadowRoot();
    const input = shadow.querySelector(".rag-input") as HTMLInputElement;
    const form = shadow.querySelector(".rag-input-area") as HTMLFormElement;

    // 1st attempt fails -> Retry button rendered
    input.value = "How much is Bolt SKU-900?";
    form.dispatchEvent(new Event("submit", { cancelable: true }));

    await vi.waitFor(() => {
      expect(shadow.querySelector(".rag-retry-btn")).not.toBeNull();
    });

    // Click Retry -> succeeds via SSE, renders citations + feedback buttons & persists session_id
    (shadow.querySelector(".rag-retry-btn") as HTMLButtonElement).click();

    await vi.waitFor(() => {
      expect(shadow.querySelector(".rag-messages")?.textContent).toContain("Bolt SKU-900 is $49.99.");
    });

    expect(localStorage.getItem("rag_chatbot_session_shop_001")).toBe("sess_xyz");
    expect(shadow.querySelector(".rag-product-card")?.textContent).toContain("Bolt Sku 900");
    expect(shadow.querySelector(".rag-citation-chip")?.textContent).toContain("Bolt Spec");

    const upBtn = shadow.querySelector('button[aria-label="Helpful"]') as HTMLButtonElement;
    expect(upBtn).not.toBeNull();
    upBtn.click();
    await vi.waitFor(() => {
      expect(fakeFetch).toHaveBeenCalledWith(
        "https://api.example.com/api/v1/public/feedback",
        expect.objectContaining({ method: "POST" })
      );
    });

    // Clear session button resets storage and messages
    (shadow.querySelector(".rag-clear-btn") as HTMLButtonElement).click();
    await vi.waitFor(() => {
      expect(localStorage.getItem("rag_chatbot_session_shop_001")).toBeNull();
    });

    widget.destroy();
  });
});
