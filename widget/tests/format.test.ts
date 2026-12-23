import { describe, expect, it } from "vitest";
import {
  escapeHtml,
  extractProductTitle,
  formatMessageHtml,
  isSafeHttpUrl,
  renderProductCardsHtml,
} from "../src/format";

describe("widget formatting & XSS safety", () => {
  it("escapes HTML and blocks unsafe URL schemes", () => {
    const xss = `<script>alert(1)</script> [click](javascript:alert(2))`;
    const rendered = formatMessageHtml(xss);
    expect(rendered).not.toContain("<script>");
    expect(rendered).toContain("&lt;script&gt;");
    expect(rendered).not.toContain("javascript:");
    expect(isSafeHttpUrl("https://shop.example.com/item")).toBe(true);
    expect(isSafeHttpUrl("javascript:alert(1)")).toBe(false);
    expect(escapeHtml(`"a"&'b'`)).toBe("&quot;a&quot;&amp;&#39;b&#39;");
  });

  it("formats markdown lists, bold text, and links", () => {
    const md = "**Features:**\n- Fast charging\n- 24-month warranty\n\n1. Check https://shop.example.com/p/1";
    const html = formatMessageHtml(md);
    expect(html).toContain("<strong>Features:</strong>");
    expect(html).toContain('<ul class="rag-bullets"><li>Fast charging</li><li>24-month warranty</li></ul>');
    expect(html).toContain('href="https://shop.example.com/p/1"');
  });

  it("extracts readable product titles and renders clickable product cards", () => {
    expect(extractProductTitle("https://shop.example.com/products/bolt-sku-900")).toBe("Bolt Sku 900");
    expect(extractProductTitle("https://shop.example.com/item/wireless-mouse")).toBe("Wireless Mouse");

    const cards = renderProductCardsHtml([
      "https://shop.example.com/products/bolt-sku-900",
      "javascript:alert(1)",
    ]);
    expect(cards).toContain("Bolt Sku 900");
    expect(cards).toContain("shop.example.com");
    expect(cards).not.toContain("javascript:");
  });
});
