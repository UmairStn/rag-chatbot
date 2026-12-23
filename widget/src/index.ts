import { resolveWidgetConfig } from "./config";
import type { WidgetHandle, WidgetUserConfig } from "./types";
import { RagChatWidget } from "./widget";

declare global {
  interface Window {
    RAGChatBot?: WidgetUserConfig;
    RAGChatBotWidget?: WidgetHandle;
  }
}

export function mountWidget(customConfig?: WidgetUserConfig): WidgetHandle {
  const existingRoot = document.getElementById("rag-chatbot-root");
  if (existingRoot && window.RAGChatBotWidget) {
    return window.RAGChatBotWidget;
  }
  const resolved = resolveWidgetConfig(customConfig, document);
  const instance = new RagChatWidget(resolved);
  window.RAGChatBotWidget = instance;
  return instance;
}

if (typeof window !== "undefined" && typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      mountWidget();
    });
  } else {
    mountWidget();
  }
}

export { RagChatWidget, resolveWidgetConfig };
