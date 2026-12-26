import {
  clearPublicSession,
  fetchWidgetConfig,
  streamPublicChat,
  submitMessageFeedback,
  type FetchLike,
} from "./api";
import { sanitizeHexColor } from "./config";
import {
  escapeHtml,
  formatMessageHtml,
  renderCitationsHtml,
  renderProductCardsHtml,
} from "./format";
import { clearSessionId, loadSessionId, saveSessionId } from "./storage";
import { buildWidgetStyles } from "./styles";
import type { ChatMessage, ResolvedWidgetConfig, WidgetHandle } from "./types";

export class RagChatWidget implements WidgetHandle {
  private readonly hostEl: HTMLDivElement;
  private readonly shadow: ShadowRoot;
  private readonly config: ResolvedWidgetConfig;
  private readonly fetchImpl?: FetchLike;

  private isOpen = false;
  private isSending = false;
  private sessionId: string | null = null;
  private messages: ChatMessage[] = [];

  private styleEl!: HTMLStyleElement;
  private windowEl!: HTMLDivElement;
  private titleEl!: HTMLHeadingElement;
  private messagesEl!: HTMLDivElement;
  private inputEl!: HTMLInputElement;
  private sendBtn!: HTMLButtonElement;

  constructor(config: ResolvedWidgetConfig, fetchImpl?: FetchLike) {
    this.config = { ...config };
    this.fetchImpl = fetchImpl;
    this.sessionId = loadSessionId(this.config.clientId);

    this.hostEl = document.createElement("div");
    this.hostEl.id = "rag-chatbot-root";
    this.shadow = this.hostEl.attachShadow({ mode: "open" });

    this.renderShell();
    document.body.appendChild(this.hostEl);

    this.addGreetingMessage();
    void this.hydrateRemoteConfig();
  }

  private renderShell(): void {
    this.styleEl = document.createElement("style");
    this.styleEl.textContent = buildWidgetStyles(this.config.primaryColor, this.config.position);

    const container = document.createElement("div");
    container.className = "rag-widget";
    container.innerHTML = `
      <button type="button" class="rag-bubble" aria-label="Open chat">💬</button>
      <div class="rag-window" role="dialog" aria-label="Chat assistant">
        <div class="rag-header">
          <h3 class="rag-header-title">${escapeHtml(this.config.title)}</h3>
          <div class="rag-header-actions">
            <button type="button" class="rag-icon-btn rag-clear-btn" title="New conversation" aria-label="New conversation">↺</button>
            <button type="button" class="rag-icon-btn rag-close-btn" title="Close chat" aria-label="Close chat">&times;</button>
          </div>
        </div>
        <div class="rag-messages" aria-live="polite"></div>
        <form class="rag-input-area">
          <input type="text" class="rag-input" placeholder="${escapeHtml(this.config.placeholder)}" />
          <button type="submit" class="rag-send" aria-label="Send message">➤</button>
        </form>
      </div>
    `;

    this.shadow.appendChild(this.styleEl);
    this.shadow.appendChild(container);

    const bubbleBtn = container.querySelector(".rag-bubble") as HTMLButtonElement;
    const clearBtn = container.querySelector(".rag-clear-btn") as HTMLButtonElement;
    const closeBtn = container.querySelector(".rag-close-btn") as HTMLButtonElement;
    const formEl = container.querySelector(".rag-input-area") as HTMLFormElement;

    this.windowEl = container.querySelector(".rag-window") as HTMLDivElement;
    this.titleEl = container.querySelector(".rag-header-title") as HTMLHeadingElement;
    this.messagesEl = container.querySelector(".rag-messages") as HTMLDivElement;
    this.inputEl = container.querySelector(".rag-input") as HTMLInputElement;
    this.sendBtn = container.querySelector(".rag-send") as HTMLButtonElement;

    bubbleBtn.addEventListener("click", () => this.toggle());
    closeBtn.addEventListener("click", () => this.close());
    clearBtn.addEventListener("click", () => void this.clearSession());
    formEl.addEventListener("submit", (e) => {
      e.preventDefault();
      void this.handleSend();
    });
  }

  private async hydrateRemoteConfig(): Promise<void> {
    const remote = await fetchWidgetConfig(
      this.config.publicApiBase,
      this.config.clientId,
      this.fetchImpl
    );
    if (!remote) return;

    const prevGreeting = this.config.greeting;
    if (!this.config.overrides.title && remote.title) {
      this.config.title = remote.title;
      this.titleEl.textContent = remote.title;
    }
    if (!this.config.overrides.placeholder && remote.placeholder) {
      this.config.placeholder = remote.placeholder;
      this.inputEl.placeholder = remote.placeholder;
    }
    if (!this.config.overrides.primaryColor && remote.primary_color) {
      this.config.primaryColor = sanitizeHexColor(remote.primary_color, this.config.primaryColor);
      this.styleEl.textContent = buildWidgetStyles(this.config.primaryColor, this.config.position);
    }
    if (!this.config.overrides.greeting && remote.greeting && remote.greeting !== prevGreeting) {
      this.config.greeting = remote.greeting;
      if (this.messages.length === 1 && this.messages[0].id === "greeting") {
        this.messages[0].text = remote.greeting;
        this.renderMessages();
      }
    }
  }

  private addGreetingMessage(): void {
    this.messages = [
      {
        id: "greeting",
        role: "bot",
        text: this.config.greeting,
      },
    ];
    this.renderMessages();
  }

  private renderMessages(): void {
    this.messagesEl.innerHTML = "";
    for (const msg of this.messages) {
      const wrapper = document.createElement("div");
      wrapper.className = `rag-msg ${msg.role}${msg.isError ? " error" : ""}`;

      const bubble = document.createElement("div");
      bubble.className = "rag-bubble-msg";

      if (msg.role === "bot" && !msg.text && !msg.isError) {
        bubble.innerHTML = `<div class="rag-typing" aria-label="Assistant is typing"><span></span><span></span><span></span></div>`;
      } else {
        const productsHtml =
          msg.productLinks && msg.productLinks.length > 0
            ? renderProductCardsHtml(msg.productLinks)
            : "";
        const citationsHtml =
          msg.citations && msg.citations.length > 0
            ? renderCitationsHtml(msg.citations)
            : "";
        bubble.innerHTML = `${formatMessageHtml(msg.text)}${citationsHtml}${productsHtml}`;

        if (msg.role === "bot" && !msg.isError && msg.messageId && this.sessionId) {
          const fbRow = document.createElement("div");
          fbRow.className = "rag-feedback-row";

          const upBtn = document.createElement("button");
          upBtn.type = "button";
          upBtn.className = `rag-feedback-btn${msg.feedback === 1 ? " active" : ""}`;
          upBtn.setAttribute("aria-label", "Helpful");
          upBtn.textContent = "👍";
          upBtn.addEventListener("click", () => void this.handleFeedback(msg, 1));

          const downBtn = document.createElement("button");
          downBtn.type = "button";
          downBtn.className = `rag-feedback-btn${msg.feedback === -1 ? " active" : ""}`;
          downBtn.setAttribute("aria-label", "Not helpful");
          downBtn.textContent = "👎";
          downBtn.addEventListener("click", () => void this.handleFeedback(msg, -1));

          fbRow.appendChild(upBtn);
          fbRow.appendChild(downBtn);
          bubble.appendChild(fbRow);
        }

        if (msg.isError && msg.retryQuery) {
          const retryBtn = document.createElement("button");
          retryBtn.type = "button";
          retryBtn.className = "rag-retry-btn";
          retryBtn.textContent = "Retry";
          const retryText = msg.retryQuery;
          retryBtn.addEventListener("click", () => {
            void this.sendQuery(retryText, true);
          });
          bubble.appendChild(retryBtn);
        }
      }

      wrapper.appendChild(bubble);
      this.messagesEl.appendChild(wrapper);
    }
    this.messagesEl.scrollTop = this.messagesEl.scrollHeight;
  }

  private async handleSend(): Promise<void> {
    const query = this.inputEl.value.trim();
    if (!query || this.isSending) return;
    this.inputEl.value = "";
    await this.sendQuery(query, false);
  }

  private async sendQuery(query: string, isRetry: boolean): Promise<void> {
    if (this.isSending) return;
    this.isSending = true;
    this.sendBtn.disabled = true;

    if (isRetry) {
      // Remove the trailing failed bot message before retrying
      const last = this.messages[this.messages.length - 1];
      if (last && last.isError) {
        this.messages.pop();
      }
    } else {
      this.messages.push({
        id: `u_${Date.now()}`,
        role: "user",
        text: query,
      });
    }

    const botMsg: ChatMessage = {
      id: `b_${Date.now()}`,
      role: "bot",
      text: "",
      productLinks: [],
    };
    this.messages.push(botMsg);
    this.renderMessages();

    let streamErrorMessage: string | null = null;

    try {
      await streamPublicChat(
        this.config.publicApiBase,
        {
          query,
          client_id: this.config.clientId,
          session_id: this.sessionId,
          stream: this.config.stream,
        },
        {
          onMeta: (meta) => {
            if (meta.session_id) {
              this.sessionId = meta.session_id;
              saveSessionId(this.config.clientId, meta.session_id);
            }
            if (meta.product_links && meta.product_links.length > 0) {
              botMsg.productLinks = meta.product_links;
              this.renderMessages();
            }
            if (meta.citations && meta.citations.length > 0) {
              botMsg.citations = meta.citations;
              this.renderMessages();
            }
          },
          onToken: (tok) => {
            if (tok.text) {
              botMsg.text += tok.text;
              this.renderMessages();
            }
          },
          onDone: (done) => {
            if (done.session_id) {
              this.sessionId = done.session_id;
              saveSessionId(this.config.clientId, done.session_id);
            }
            if (done.message_id) {
              botMsg.messageId = done.message_id;
            }
            if (done.answer && !botMsg.text) {
              botMsg.text = done.answer;
            }
            if (done.product_links && done.product_links.length > 0) {
              botMsg.productLinks = done.product_links;
            }
            if (done.citations && done.citations.length > 0) {
              botMsg.citations = done.citations;
            }
            this.renderMessages();
          },
          onError: (err) => {
            streamErrorMessage = err.message || "Unable to complete response.";
          },
        },
        this.fetchImpl
      );

      if (streamErrorMessage) {
        throw new Error(streamErrorMessage);
      }
      if (!botMsg.text) {
        botMsg.text = "No response received. Please try again.";
        this.renderMessages();
      }
    } catch (err) {
      botMsg.isError = true;
      botMsg.retryQuery = query;
      botMsg.text =
        err instanceof Error && err.message
          ? `Unable to reach assistant: ${err.message}`
          : "Connection error. Please try again.";
      this.renderMessages();
    } finally {
      this.isSending = false;
      this.sendBtn.disabled = false;
    }
  }

  private async handleFeedback(msg: ChatMessage, rating: 1 | -1): Promise<void> {
    if (!msg.messageId || !this.sessionId) return;
    msg.feedback = rating;
    this.renderMessages();
    await submitMessageFeedback(
      this.config.publicApiBase,
      {
        client_id: this.config.clientId,
        session_id: this.sessionId,
        message_id: msg.messageId,
        rating,
      },
      this.fetchImpl
    );
  }

  public open(): void {
    this.isOpen = true;
    this.windowEl.classList.add("open");
    this.inputEl.focus();
  }

  public close(): void {
    this.isOpen = false;
    this.windowEl.classList.remove("open");
  }

  public toggle(): void {
    if (this.isOpen) {
      this.close();
    } else {
      this.open();
    }
  }

  public async clearSession(): Promise<void> {
    if (this.sessionId) {
      const oldId = this.sessionId;
      this.sessionId = null;
      clearSessionId(this.config.clientId);
      await clearPublicSession(this.config.publicApiBase, this.config.clientId, oldId, this.fetchImpl);
    }
    this.addGreetingMessage();
  }

  public destroy(): void {
    this.hostEl.remove();
  }

  public getShadowRoot(): ShadowRoot {
    return this.shadow;
  }
}
