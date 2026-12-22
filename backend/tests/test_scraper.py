"""Offline unit tests for HTML-to-Markdown and JSON-LD scraper."""

import httpx
import pytest

from services.scraper import parse_html_to_page, scrape_website


SAMPLE_HTML = """
<!DOCTYPE html>
<html>
<head>
  <title>Acme Audio Store</title>
  <meta name="description" content="Wireless audio and charging gear." />
  <script type="application/ld+json">
  {
    "@context": "https://schema.org",
    "@type": "Product",
    "name": "Acme Pro 20000mAh Charger",
    "description": "Fast USB-C PD portable charger.",
    "url": "/products/acme-pro-20000",
    "offers": {
      "@type": "Offer",
      "price": "49.99",
      "priceCurrency": "USD",
      "availability": "https://schema.org/InStock"
    }
  }
  </script>
</head>
<body>
  <nav><a href="/cart">Cart Noise</a></nav>
  <main>
    <h1>Power Solutions</h1>
    <p>Explore our <a href="/products/acme-pro-20000">Acme Pro 20000mAh Charger</a> with 2-year warranty.</p>
    <h2>Warranty Policy</h2>
    <ul>
      <li>24-month replacement guarantee</li>
      <li>30-day returns</li>
    </ul>
  </main>
  <footer>Copyright 2026</footer>
</body>
</html>
"""


def test_parse_html_preserves_markdown_and_json_ld():
    page = parse_html_to_page(SAMPLE_HTML, "https://acme.example.com/catalog")

    assert page.title == "Acme Audio Store"
    assert "# Power Solutions" in page.markdown
    assert "## Warranty Policy" in page.markdown
    assert "- 24-month replacement guarantee" in page.markdown
    assert "[Acme Pro 20000mAh Charger](https://acme.example.com/products/acme-pro-20000)" in page.markdown
    assert "Cart Noise" not in page.markdown
    assert "Copyright 2026" not in page.markdown

    assert len(page.json_ld_items) == 1
    product = page.json_ld_items[0]
    assert product["type"] == "Product"
    assert product["name"] == "Acme Pro 20000mAh Charger"
    assert product["price"] == "49.99"
    assert product["currency"] == "USD"
    assert product["availability"] == "InStock"
    assert product["url"] == "https://acme.example.com/products/acme-pro-20000"
    assert "https://acme.example.com/products/acme-pro-20000" in page.product_links
    assert len(page.content_hash) == 64


def test_scrape_website_raises_on_http_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="Not found")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.HTTPStatusError):
        scrape_website("https://acme.example.com/missing", client=client)
