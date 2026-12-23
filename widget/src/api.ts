import type {
  PublicWidgetConfigResponse,
  SseDonePayload,
  SseErrorPayload,
  SseMetaPayload,
  SseTokenPayload,
} from "./types";

export interface StreamChatCallbacks {
  onMeta?: (payload: SseMetaPayload) => void;
  onToken?: (payload: SseTokenPayload) => void;
  onDone?: (payload: SseDonePayload) => void;
  onError?: (payload: SseErrorPayload) => void;
}

export type FetchLike = typeof fetch;

function getFetch(customFetch?: FetchLike): FetchLike {
  if (customFetch) return customFetch;
  return globalThis.fetch.bind(globalThis);
}

export async function fetchWidgetConfig(
  publicApiBase: string,
  clientId: string,
  customFetch?: FetchLike
): Promise<PublicWidgetConfigResponse | null> {
  try {
    const resp = await getFetch(customFetch)(
      `${publicApiBase}/widget-config/${encodeURIComponent(clientId)}`,
      {
        method: "GET",
        headers: { Accept: "application/json" },
      }
    );
    if (!resp.ok) {
      return null;
    }
    return (await resp.json()) as PublicWidgetConfigResponse;
  } catch {
    return null;
  }
}

export async function clearPublicSession(
  publicApiBase: string,
  clientId: string,
  sessionId: string,
  customFetch?: FetchLike
): Promise<void> {
  try {
    await getFetch(customFetch)(
      `${publicApiBase}/sessions/${encodeURIComponent(sessionId)}?client_id=${encodeURIComponent(
        clientId
      )}`,
      { method: "DELETE" }
    );
  } catch {
    // Ignore cleanup errors on client side
  }
}

function dispatchSseBlock(rawBlock: string, callbacks: StreamChatCallbacks): void {
  const lines = rawBlock.split(/\r?\n/);
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }

  if (dataLines.length === 0) return;
  const rawData = dataLines.join("\n");
  if (rawData === "[DONE]") return;

  let parsed: Record<string, unknown>;
  try {
    parsed = JSON.parse(rawData) as Record<string, unknown>;
  } catch {
    return;
  }

  if (eventName === "meta") {
    callbacks.onMeta?.(parsed as SseMetaPayload);
  } else if (eventName === "token") {
    callbacks.onToken?.(parsed as SseTokenPayload);
  } else if (eventName === "done") {
    callbacks.onDone?.(parsed as SseDonePayload);
  } else if (eventName === "error") {
    callbacks.onError?.(parsed as SseErrorPayload);
  }
}

export async function streamPublicChat(
  publicApiBase: string,
  payload: {
    query: string;
    client_id: string;
    session_id?: string | null;
    stream?: boolean;
  },
  callbacks: StreamChatCallbacks,
  customFetch?: FetchLike
): Promise<void> {
  const resp = await getFetch(customFetch)(`${publicApiBase}/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: payload.stream === false ? "application/json" : "text/event-stream, application/json",
    },
    body: JSON.stringify({
      query: payload.query,
      client_id: payload.client_id,
      session_id: payload.session_id || undefined,
      stream: payload.stream ?? true,
    }),
  });

  if (!resp.ok) {
    let errMsg = `Request failed (${resp.status})`;
    try {
      const errBody = (await resp.json()) as { message?: string; detail?: string };
      errMsg = errBody.message || errBody.detail || errMsg;
    } catch {
      // keep status text fallback
    }
    throw new Error(errMsg);
  }

  const contentType = (resp.headers.get("content-type") || "").toLowerCase();
  if (!contentType.includes("text/event-stream") || !resp.body) {
    const jsonData = (await resp.json()) as {
      status?: string;
      answer?: string;
      session_id?: string;
      product_links?: string[];
      message?: string;
    };
    if (jsonData.status && jsonData.status !== "success") {
      throw new Error(jsonData.message || "Chat request failed.");
    }
    callbacks.onDone?.({
      session_id: jsonData.session_id,
      answer: jsonData.answer || "",
      product_links: jsonData.product_links || [],
    });
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIdx = buffer.search(/\r?\n\r?\n/);
    while (sepIdx !== -1) {
      const match = buffer.match(/\r?\n\r?\n/);
      const sepLen = match ? match[0].length : 2;
      const block = buffer.slice(0, sepIdx);
      buffer = buffer.slice(sepIdx + sepLen);
      if (block.trim()) {
        dispatchSseBlock(block, callbacks);
      }
      sepIdx = buffer.search(/\r?\n\r?\n/);
    }
  }

  buffer += decoder.decode();
  if (buffer.trim()) {
    dispatchSseBlock(buffer, callbacks);
  }
}
