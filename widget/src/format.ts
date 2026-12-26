import type { CitationItem } from "./types";

export function escapeHtml(text: string): string {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function isSafeHttpUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export function extractProductTitle(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    const patterns = [
      /\/products\/([^/?#]+)/i,
      /\/product\/([^/?#]+)/i,
      /\/items\/([^/?#]+)/i,
      /\/item\/([^/?#]+)/i,
      /\/p\/([^/?#]+)/i,
      /\/sku\/([^/?#]+)/i,
    ];
    let slug = "";
    for (const pattern of patterns) {
      const match = parsed.pathname.match(pattern);
      if (match && match[1]) {
        slug = decodeURIComponent(match[1]);
        break;
      }
    }
    if (!slug) {
      const segments = parsed.pathname.split("/").filter(Boolean);
      slug = segments.length > 0 ? decodeURIComponent(segments[segments.length - 1]) : "";
    }
    if (slug) {
      return slug
        .replace(/[-_]+/g, " ")
        .trim()
        .split(/\s+/)
        .map((word) => {
          if (/^\d+$/.test(word)) return word;
          return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();
        })
        .join(" ");
    }
    return parsed.hostname || "View Product";
  } catch {
    return "View Product";
  }
}

function linkifyEscaped(escapedText: string): string {
  // Markdown links [label](url): render anchor only for safe http(s) URLs, otherwise plain label
  const withMdLinks = escapedText.replace(
    /\[([^\]]+)\]\(([^)\s<]+)\)/g,
    (_m, label: string, url: string) => {
      if (!isSafeHttpUrl(url)) return label;
      return `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
    }
  );

  return withMdLinks.replace(
    /(^|[\s(>])(https?:\/\/[^\s<)]+)/g,
    (_m, prefix: string, url: string) => {
      if (!isSafeHttpUrl(url)) return `${prefix}${url}`;
      return `${prefix}<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`;
    }
  );
}

function formatInlineEscaped(escapedText: string): string {
  const linked = linkifyEscaped(escapedText);
  return linked.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

export function formatMessageHtml(text: string): string {
  if (!text) return "";
  const normalized = String(text).replace(/\r\n/g, "\n");
  const lines = normalized.split("\n");
  const htmlParts: string[] = [];
  let listBuffer: string[] = [];

  const flushList = () => {
    if (!listBuffer.length) return;
    htmlParts.push(
      `<ul class="rag-bullets">${listBuffer.map((item) => `<li>${item}</li>`).join("")}</ul>`
    );
    listBuffer = [];
  };

  for (const line of lines) {
    const bulletMatch = line.match(/^\s*[\*\-•]\s+(.*)$/);
    if (bulletMatch) {
      listBuffer.push(formatInlineEscaped(escapeHtml(bulletMatch[1])));
      continue;
    }
    flushList();

    const numberedMatch = line.match(/^\s*(\d+)\.\s+(.*)$/);
    if (numberedMatch) {
      htmlParts.push(
        `<div class="rag-p"><strong>${escapeHtml(numberedMatch[1])}.</strong> ${formatInlineEscaped(
          escapeHtml(numberedMatch[2])
        )}</div>`
      );
      continue;
    }

    if (line.trim() === "") {
      htmlParts.push('<div class="rag-p rag-p--spacer"></div>');
    } else {
      htmlParts.push(`<div class="rag-p">${formatInlineEscaped(escapeHtml(line))}</div>`);
    }
  }

  flushList();
  return htmlParts.join("");
}

export function renderProductCardsHtml(links: string[]): string {
  const safeLinks = (links || []).filter((u) => isSafeHttpUrl(u));
  if (safeLinks.length === 0) return "";

  const cards = safeLinks
    .map((url) => {
      const title = escapeHtml(extractProductTitle(url));
      let host = "";
      try {
        host = escapeHtml(new URL(url).hostname);
      } catch {
        host = "";
      }
      const safeHref = escapeHtml(url);
      return `
        <a class="rag-product-card" href="${safeHref}" target="_blank" rel="noopener noreferrer">
          <span class="rag-product-title">${title}</span>
          <span class="rag-product-host">${host} ↗</span>
        </a>
      `;
    })
    .join("");

  return `
    <div class="rag-products">
      <div class="rag-products-label">Recommended Links</div>
      <div class="rag-products-list">${cards}</div>
    </div>
  `;
}

export function renderCitationsHtml(citations: CitationItem[]): string {
  const safeItems = (citations || []).filter((c) => c && isSafeHttpUrl(c.url));
  if (safeItems.length === 0) return "";

  const chips = safeItems
    .map((c) => {
      const label = escapeHtml(c.title || extractProductTitle(c.url));
      const href = escapeHtml(c.url);
      return `<a class="rag-citation-chip" href="${href}" target="_blank" rel="noopener noreferrer">${label}</a>`;
    })
    .join("");

  return `
    <div class="rag-citations">
      <span class="rag-citations-label">Sources:</span>
      ${chips}
    </div>
  `;
}
