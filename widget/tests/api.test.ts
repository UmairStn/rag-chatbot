import { describe, expect, it, vi } from "vitest";
import { clearPublicSession, fetchWidgetConfig, streamPublicChat } from "../src/api";

function makeStreamResponse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) {
        controller.enqueue(encoder.encode(c));
      }
      controller.close();
    },
  });
  return new Response(body, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

describe("widget API client", () => {
  it("parses split SSE chunks into meta, token, and done callbacks", async () => {
    const fakeFetch = vi.fn(async () =>
      makeStreamResponse([
        'event: meta\ndata: {"session_id":"sess_1","product_links":["https://shop.example.com/products/a"]}\n\n',
        'event: token\ndata: {"text":"Hello "}\n\nevent: tok',
        'en\ndata: {"text":"world!"}\n\n',
        'event: done\ndata: {"session_id":"sess_1","answer":"Hello world!"}\n\n',
      ])
    );

    const events: string[] = [];
    let streamed = "";
    let resolvedSession = "";

    await streamPublicChat(
      "https://api.example.com/api/v1/public",
      { query: "hi", client_id: "shop_001", stream: true },
      {
        onMeta: (m) => {
          events.push("meta");
          resolvedSession = m.session_id || "";
        },
        onToken: (t) => {
          events.push("token");
          streamed += t.text || "";
        },
        onDone: () => {
          events.push("done");
        },
      },
      fakeFetch as unknown as typeof fetch
    );

    expect(events).toEqual(["meta", "token", "token", "done"]);
    expect(streamed).toBe("Hello world!");
    expect(resolvedSession).toBe("sess_1");
  });

  it("handles fetchWidgetConfig and clearPublicSession cleanly", async () => {
    const fakeFetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "DELETE") {
        expect(url).toContain("/sessions/s1?client_id=shop_001");
        return new Response(JSON.stringify({ status: "success", deleted: true }), { status: 200 });
      }
      return new Response(
        JSON.stringify({
          client_id: "shop_001",
          title: "Acme Bot",
          greeting: "Welcome!",
          primary_color: "#16a34a",
          placeholder: "Ask Acme...",
        }),
        { status: 200 }
      );
    });

    const cfg = await fetchWidgetConfig(
      "https://api.example.com/api/v1/public",
      "shop_001",
      fakeFetch as unknown as typeof fetch
    );
    expect(cfg?.title).toBe("Acme Bot");

    await clearPublicSession(
      "https://api.example.com/api/v1/public",
      "shop_001",
      "s1",
      fakeFetch as unknown as typeof fetch
    );
    expect(fakeFetch).toHaveBeenCalledTimes(2);
  });
});
