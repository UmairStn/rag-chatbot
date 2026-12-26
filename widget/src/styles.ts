import type { WidgetPosition } from "./types";

export function buildWidgetStyles(primaryColor: string, position: WidgetPosition): string {
  const sideProp = position === "bottom-left" ? "left: 20px;" : "right: 20px;";
  const windowSideProp = position === "bottom-left" ? "left: 0;" : "right: 0;";

  return `
    :host {
      all: initial;
      --rag-primary: ${primaryColor};
      --rag-bg: #ffffff;
      --rag-surface: #f8fafc;
      --rag-border: #e2e8f0;
      --rag-text: #0f172a;
      --rag-muted: #64748b;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: var(--rag-text);
    }

    *, *::before, *::after {
      box-sizing: border-box;
    }

    .rag-widget {
      position: fixed;
      bottom: 20px;
      ${sideProp}
      z-index: 2147483000;
      font-family: inherit;
    }

    .rag-bubble {
      width: 56px;
      height: 56px;
      border-radius: 9999px;
      border: none;
      background: var(--rag-primary);
      color: #ffffff;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.22);
      transition: transform 0.2s ease, box-shadow 0.2s ease;
      font-size: 24px;
    }

    .rag-bubble:hover {
      transform: scale(1.06);
      box-shadow: 0 10px 28px rgba(15, 23, 42, 0.28);
    }

    .rag-window {
      position: absolute;
      bottom: 72px;
      ${windowSideProp}
      width: min(380px, calc(100vw - 24px));
      height: min(580px, calc(100vh - 110px));
      background: var(--rag-bg);
      border: 1px solid var(--rag-border);
      border-radius: 16px;
      display: none;
      flex-direction: column;
      overflow: hidden;
      box-shadow: 0 16px 48px rgba(15, 23, 42, 0.18);
      animation: ragSlideUp 0.22s ease;
    }

    .rag-window.open {
      display: flex;
    }

    .rag-header {
      background: var(--rag-primary);
      color: #ffffff;
      padding: 14px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }

    .rag-header-title {
      margin: 0;
      font-size: 15px;
      font-weight: 600;
      line-height: 1.3;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .rag-header-actions {
      display: flex;
      align-items: center;
      gap: 6px;
    }

    .rag-icon-btn {
      background: rgba(255, 255, 255, 0.18);
      border: none;
      color: #ffffff;
      width: 28px;
      height: 28px;
      border-radius: 6px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 15px;
      line-height: 1;
      transition: background 0.15s ease;
    }

    .rag-icon-btn:hover {
      background: rgba(255, 255, 255, 0.3);
    }

    .rag-messages {
      flex: 1;
      overflow-y: auto;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      background: var(--rag-surface);
    }

    .rag-msg {
      display: flex;
      flex-direction: column;
      max-width: 85%;
    }

    .rag-msg.user {
      align-self: flex-end;
      align-items: flex-end;
    }

    .rag-msg.bot {
      align-self: flex-start;
      align-items: flex-start;
    }

    .rag-bubble-msg {
      padding: 10px 14px;
      border-radius: 14px;
      font-size: 14px;
      line-height: 1.5;
      word-break: break-word;
    }

    .rag-msg.user .rag-bubble-msg {
      background: var(--rag-primary);
      color: #ffffff;
      border-bottom-right-radius: 4px;
    }

    .rag-msg.bot .rag-bubble-msg {
      background: #ffffff;
      color: var(--rag-text);
      border: 1px solid var(--rag-border);
      border-bottom-left-radius: 4px;
    }

    .rag-msg.error .rag-bubble-msg {
      border-color: #fecaca;
      background: #fef2f2;
      color: #991b1b;
    }

    .rag-p {
      margin: 0 0 6px 0;
    }

    .rag-p:last-child {
      margin-bottom: 0;
    }

    .rag-p--spacer {
      height: 6px;
    }

    .rag-bullets {
      margin: 6px 0;
      padding-left: 18px;
    }

    .rag-bullets li {
      margin: 3px 0;
    }

    .rag-bubble-msg a {
      color: var(--rag-primary);
      text-decoration: underline;
    }

    .rag-msg.user .rag-bubble-msg a {
      color: #ffffff;
    }

    .rag-products {
      margin-top: 8px;
      padding-top: 8px;
      border-top: 1px solid var(--rag-border);
    }

    .rag-products-label {
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--rag-muted);
      margin-bottom: 6px;
    }

    .rag-products-list {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }

    .rag-product-card {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 7px 10px;
      border: 1px solid var(--rag-border);
      border-radius: 8px;
      background: var(--rag-surface);
      text-decoration: none !important;
      color: var(--rag-text) !important;
      font-size: 12px;
      transition: border-color 0.15s ease;
    }

    .rag-product-card:hover {
      border-color: var(--rag-primary);
    }

    .rag-product-title {
      font-weight: 600;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .rag-product-host {
      color: var(--rag-primary);
      font-size: 11px;
      flex-shrink: 0;
    }

    .rag-retry-btn {
      margin-top: 8px;
      padding: 5px 10px;
      font-size: 12px;
      font-weight: 600;
      border-radius: 6px;
      border: 1px solid #fca5a5;
      background: #ffffff;
      color: #b91c1c;
      cursor: pointer;
    }

    .rag-retry-btn:hover {
      background: #fee2e2;
    }

    .rag-citations {
      margin-top: 8px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
    }

    .rag-citations-label {
      font-size: 11px;
      font-weight: 600;
      color: var(--rag-muted);
    }

    .rag-citation-chip {
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 9999px;
      background: var(--rag-surface);
      border: 1px solid var(--rag-border);
      color: var(--rag-primary) !important;
      text-decoration: none !important;
      max-width: 180px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .rag-citation-chip:hover {
      border-color: var(--rag-primary);
    }

    .rag-feedback-row {
      margin-top: 6px;
      display: flex;
      align-items: center;
      gap: 6px;
    }

    .rag-feedback-btn {
      border: 1px solid var(--rag-border);
      background: #ffffff;
      border-radius: 6px;
      padding: 2px 7px;
      font-size: 12px;
      cursor: pointer;
      color: var(--rag-muted);
      transition: all 0.15s ease;
    }

    .rag-feedback-btn:hover {
      border-color: var(--rag-primary);
      color: var(--rag-text);
    }

    .rag-feedback-btn.active {
      border-color: var(--rag-primary);
      background: var(--rag-surface);
      color: var(--rag-primary);
    }

    .rag-typing {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 4px 2px;
    }

    .rag-typing span {
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--rag-muted);
      animation: ragBounce 1.2s infinite ease-in-out;
    }

    .rag-typing span:nth-child(2) {
      animation-delay: 0.15s;
    }

    .rag-typing span:nth-child(3) {
      animation-delay: 0.3s;
    }

    .rag-input-area {
      padding: 12px;
      border-top: 1px solid var(--rag-border);
      background: #ffffff;
      display: flex;
      gap: 8px;
      align-items: center;
    }

    .rag-input {
      flex: 1;
      border: 1px solid var(--rag-border);
      border-radius: 9999px;
      padding: 9px 14px;
      font-size: 14px;
      font-family: inherit;
      outline: none;
      color: var(--rag-text);
      background: #ffffff;
    }

    .rag-input:focus {
      border-color: var(--rag-primary);
    }

    .rag-send {
      background: var(--rag-primary);
      border: none;
      color: #ffffff;
      width: 38px;
      height: 38px;
      border-radius: 9999px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 15px;
      flex-shrink: 0;
      transition: opacity 0.15s ease;
    }

    .rag-send:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }

    @keyframes ragSlideUp {
      from { opacity: 0; transform: translateY(14px); }
      to { opacity: 1; transform: translateY(0); }
    }

    @keyframes ragBounce {
      0%, 80%, 100% { transform: translateY(0); opacity: 0.45; }
      40% { transform: translateY(-4px); opacity: 1; }
    }

    @media (max-width: 480px) {
      .rag-window {
        position: fixed;
        inset: 0;
        width: 100vw;
        height: 100dvh;
        max-height: 100vh;
        border-radius: 0;
        bottom: 0;
        left: 0;
        right: 0;
      }
    }
  `;
}
