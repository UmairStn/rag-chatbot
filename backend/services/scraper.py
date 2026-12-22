"""
Website crawling and structured content extraction.

Extracts:
- Page title & meta description
- JSON-LD structured items (Product, FAQPage, Organization) before boilerplate removal
- Product links with URL normalization
- Clean Markdown preserving headings, lists, tables, and inline links
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import logging
import re
import time
from typing import Any
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup, NavigableString, Tag
import httpx

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; RAGChatbotCrawler/1.0)"
}
NOISE_TAGS = ["script", "style", "nav", "footer", "header", "aside", "noscript", "svg", "iframe", "form"]
PRODUCT_URL_PATTERNS = (
    "/products/",
    "/product/",
    "/item/",
    "/p/",
    "/sku/",
    "/buy/",
)
SKIP_URL_PATTERNS = (
    "mailto:",
    "tel:",
    "#",
    "?sort=",
    "?filter=",
    "&utm_",
    "utm_",
    "logout",
    "cart/delete",
)


@dataclass
class ScrapedPage:
    """Structured extraction result for a single scraped web page."""

    url: str
    title: str
    description: str
    markdown: str
    json_ld_items: list[dict[str, str]] = field(default_factory=list)
    product_links: list[str] = field(default_factory=list)
    content_hash: str = ""

    def __post_init__(self) -> None:
        if not self.content_hash:
            digest_input = "\n".join(
                [
                    self.title,
                    self.description,
                    self.markdown,
                    json.dumps(self.json_ld_items, sort_keys=True),
                ]
            )
            self.content_hash = hashlib.sha256(digest_input.encode("utf-8")).hexdigest()


def _clean_text(text: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", text or "").strip()


def _normalize_url(base_url: str, href: str) -> str | None:
    if not href:
        return None
    href = href.strip()
    if href.startswith(("mailto:", "tel:", "javascript:", "#")):
        return None
    full_url = urljoin(base_url, href)
    parsed = urlparse(full_url)
    if parsed.scheme not in ("http", "https"):
        return None
    # Drop fragment
    return parsed._replace(fragment="").geturl()


def extract_product_urls_from_html(soup: BeautifulSoup, base_url: str) -> list[str]:
    """Extract normalized product page URLs from anchor tags."""
    product_urls: list[str] = []
    seen: set[str] = set()

    for link in soup.find_all("a", href=True):
        full_url = _normalize_url(base_url, str(link.get("href", "")))
        if not full_url:
            continue
        url_lower = full_url.lower()
        if "utm_" in url_lower:
            continue
        if any(pattern in url_lower for pattern in PRODUCT_URL_PATTERNS):
            if full_url not in seen:
                seen.add(full_url)
                product_urls.append(full_url)

    return product_urls


def _iter_json_ld_objects(data: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if isinstance(data, list):
        for elem in data:
            items.extend(_iter_json_ld_objects(elem))
    elif isinstance(data, dict):
        if "@graph" in data and isinstance(data["@graph"], list):
            items.extend(_iter_json_ld_objects(data["@graph"]))
        else:
            items.append(data)
    return items


def _extract_json_ld_items(soup: BeautifulSoup, base_url: str) -> list[dict[str, str]]:
    """Extract structured Product / FAQPage / Organization metadata from JSON-LD scripts."""
    extracted: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str, str]] = set()

    for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue

        for obj in _iter_json_ld_objects(parsed):
            raw_type = obj.get("@type", "")
            types = raw_type if isinstance(raw_type, list) else [raw_type]
            type_set = {str(t).lower() for t in types if t}

            if "product" in type_set:
                name = _clean_text(str(obj.get("name", "")))
                desc = _clean_text(str(obj.get("description", "")))
                raw_url = str(obj.get("url", "")).strip()
                item_url = _normalize_url(base_url, raw_url) or base_url

                offers = obj.get("offers", {})
                if isinstance(offers, list) and offers:
                    offers = offers[0] if isinstance(offers[0], dict) else {}
                price = ""
                currency = ""
                availability = ""
                if isinstance(offers, dict):
                    price = _clean_text(str(offers.get("price", "") or offers.get("lowPrice", "")))
                    currency = _clean_text(str(offers.get("priceCurrency", "")))
                    avail = str(offers.get("availability", ""))
                    if avail:
                        availability = avail.rsplit("/", 1)[-1]
                    if not raw_url and offers.get("url"):
                        item_url = _normalize_url(base_url, str(offers["url"])) or item_url

                if name:
                    key = ("Product", name, item_url)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        extracted.append(
                            {
                                "type": "Product",
                                "name": name,
                                "description": desc,
                                "price": price,
                                "currency": currency,
                                "availability": availability,
                                "url": item_url,
                            }
                        )

            elif "faqpage" in type_set:
                main_entity = obj.get("mainEntity", [])
                if not isinstance(main_entity, list):
                    main_entity = [main_entity]
                for q_obj in main_entity:
                    if not isinstance(q_obj, dict):
                        continue
                    question = _clean_text(str(q_obj.get("name", "")))
                    accepted = q_obj.get("acceptedAnswer", {})
                    answer = ""
                    if isinstance(accepted, dict):
                        answer = _clean_text(
                            BeautifulSoup(str(accepted.get("text", "")), "html.parser").get_text(" ")
                        )
                    if question and answer:
                        key = ("FAQ", question, base_url)
                        if key not in seen_keys:
                            seen_keys.add(key)
                            extracted.append(
                                {
                                    "type": "FAQ",
                                    "question": question,
                                    "answer": answer,
                                    "url": base_url,
                                }
                            )

    return extracted


def _render_inline(node: Tag | NavigableString, base_url: str) -> str:
    if isinstance(node, NavigableString):
        return re.sub(r"\s+", " ", str(node))

    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()
    if name == "br":
        return "\n"

    inner = "".join(_render_inline(child, base_url) for child in node.children).strip()
    if not inner and name != "img":
        return ""

    if name == "a":
        href = _normalize_url(base_url, str(node.get("href", "")))
        if href:
            return f"[{inner}]({href})"
        return inner
    if name in ("strong", "b"):
        return f"**{inner}**"
    if name in ("em", "i"):
        return f"*{inner}*"
    if name == "code":
        return f"`{inner}`"
    return inner


def _render_block(node: Tag | NavigableString, base_url: str) -> str:
    if isinstance(node, NavigableString):
        text = _clean_text(str(node))
        return text

    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()

    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        level = min(int(name[1]), 4)
        text = _clean_text("".join(_render_inline(c, base_url) for c in node.children))
        return f"\n\n{'#' * level} {text}\n\n" if text else ""

    if name in ("p", "blockquote"):
        text = _clean_text("".join(_render_inline(c, base_url) for c in node.children))
        if not text:
            return ""
        if name == "blockquote":
            return f"\n\n> {text}\n\n"
        return f"\n\n{text}\n\n"

    if name in ("ul", "ol"):
        lines: list[str] = []
        for idx, li in enumerate(node.find_all("li", recursive=False), 1):
            prefix = f"{idx}." if name == "ol" else "-"
            item_text = _clean_text("".join(_render_inline(c, base_url) for c in li.children))
            if item_text:
                lines.append(f"{prefix} {item_text}")
        return ("\n\n" + "\n".join(lines) + "\n\n") if lines else ""

    if name == "table":
        rows: list[list[str]] = []
        for tr in node.find_all("tr"):
            cells = [
                _clean_text("".join(_render_inline(c, base_url) for c in cell.children))
                for cell in tr.find_all(["th", "td"], recursive=False)
            ]
            if any(cells):
                rows.append(cells)
        if not rows:
            return ""
        width = max(len(r) for r in rows)
        padded = [r + [""] * (width - len(r)) for r in rows]
        lines = [
            "| " + " | ".join(padded[0]) + " |",
            "| " + " | ".join(["---"] * width) + " |",
        ]
        for row in padded[1:]:
            lines.append("| " + " | ".join(row) + " |")
        return "\n\n" + "\n".join(lines) + "\n\n"

    if name == "pre":
        code_text = node.get_text("\n", strip=True)
        return f"\n\n```\n{code_text}\n```\n\n" if code_text else ""

    # Generic container (div, section, article, span, etc.)
    parts = [_render_block(child, base_url) for child in node.children]
    joined = "".join(
        part if (part.startswith("\n") or part.endswith("\n")) else f" {part} "
        for part in parts
        if part
    )
    return joined


def html_to_markdown(soup: BeautifulSoup, base_url: str) -> str:
    """Convert cleaned HTML into structured Markdown preserving headings, lists, tables, and links."""
    main_node = None
    for tag_name in ("main", "article"):
        candidate = soup.find(tag_name)
        if candidate and len(candidate.get_text(" ", strip=True)) >= 100:
            main_node = candidate
            break

    root = main_node or soup.body or soup
    raw_md = _render_block(root, base_url)
    # Normalize whitespace and collapse 3+ newlines
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw_md.splitlines()]
    collapsed = "\n".join(lines)
    collapsed = re.sub(r"\n{3,}", "\n\n", collapsed)
    return collapsed.strip()


def parse_html_to_page(html: str, url: str) -> ScrapedPage:
    """Parse raw HTML into a ScrapedPage without performing network I/O."""
    soup = BeautifulSoup(html or "", "html.parser")

    title = ""
    if soup.title and soup.title.string:
        title = _clean_text(soup.title.string)

    description = ""
    meta_desc = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if meta_desc and meta_desc.get("content"):
        description = _clean_text(str(meta_desc["content"]))

    # Extract JSON-LD & product links BEFORE removing boilerplate/script tags
    json_ld_items = _extract_json_ld_items(soup, url)
    product_links = extract_product_urls_from_html(soup, url)
    for item in json_ld_items:
        item_url = item.get("url")
        if item.get("type") == "Product" and item_url and item_url not in product_links:
            product_links.append(item_url)

    for element in soup(NOISE_TAGS):
        element.decompose()

    markdown = html_to_markdown(soup, url)
    if description and description.lower() not in markdown.lower():
        markdown = f"{description}\n\n{markdown}".strip() if markdown else description

    return ScrapedPage(
        url=url,
        title=title or urlparse(url).netloc,
        description=description,
        markdown=markdown,
        json_ld_items=json_ld_items,
        product_links=product_links,
    )


def scrape_website(website_url: str, client: httpx.Client | None = None) -> ScrapedPage:
    """Scrape a single website URL and return a structured ScrapedPage."""
    owns_client = client is None
    http = client or httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True)
    try:
        response = http.get(website_url)
        response.raise_for_status()
        return parse_html_to_page(response.text, str(response.url))
    finally:
        if owns_client:
            http.close()


def fetch_sitemap_urls(base_url: str, client: httpx.Client | None = None) -> list[str]:
    """Fetch and parse sitemap.xml (including sitemapindex) to extract page URLs."""
    owns_client = client is None
    http = client or httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True)
    try:
        parsed_url = urlparse(base_url)
        sitemap_url = f"{parsed_url.scheme}://{parsed_url.netloc}/sitemap.xml"
        logger.info("Fetching sitemap from: %s", sitemap_url)

        response = http.get(sitemap_url)
        response.raise_for_status()

        root = ET.fromstring(response.content)
        namespaces = {"ns": "http://www.sitemaps.org/schemas/sitemap/0.9"}

        sitemap_links = root.findall(".//ns:sitemap/ns:loc", namespaces) or root.findall(".//sitemap/loc")
        if sitemap_links:
            all_urls: list[str] = []
            for elem in sitemap_links:
                child_url = (elem.text or "").strip()
                if not child_url:
                    continue
                try:
                    child_resp = http.get(child_url)
                    child_resp.raise_for_status()
                    child_root = ET.fromstring(child_resp.content)
                    locs = child_root.findall(".//ns:url/ns:loc", namespaces) or child_root.findall(".//url/loc")
                    all_urls.extend((loc.text or "").strip() for loc in locs if loc.text)
                except (httpx.HTTPError, ET.ParseError) as exc:
                    logger.warning("Failed child sitemap %s: %s", child_url, exc)
            return all_urls

        locs = root.findall(".//ns:url/ns:loc", namespaces) or root.findall(".//url/loc")
        return [(loc.text or "").strip() for loc in locs if loc.text]
    except (httpx.HTTPError, ET.ParseError) as exc:
        logger.warning("Could not fetch/parse sitemap for %s: %s", base_url, exc)
        return []
    finally:
        if owns_client:
            http.close()


def filter_product_pages(urls: list[str]) -> list[str]:
    """Filter out invalid, tracking, or duplicate-prone URLs."""
    filtered: list[str] = []
    seen: set[str] = set()
    for url in urls:
        url_lower = url.lower()
        if any(pattern in url_lower for pattern in SKIP_URL_PATTERNS):
            continue
        if url not in seen:
            seen.add(url)
            filtered.append(url)
    return filtered


def scrape_multiple_urls(
    urls: list[str],
    rate_limit_delay: float = 0.5,
    max_urls: int = 50,
    client: httpx.Client | None = None,
) -> dict[str, ScrapedPage]:
    """Scrape multiple URLs safely, skipping failed or empty pages."""
    if len(urls) > max_urls:
        logger.warning("URL count %d exceeds max_urls=%d; truncating.", len(urls), max_urls)
        urls = urls[:max_urls]

    owns_client = client is None
    http = client or httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True)
    pages: dict[str, ScrapedPage] = {}

    try:
        for idx, url in enumerate(urls, 1):
            try:
                page = scrape_website(url, client=http)
                if page.markdown or page.json_ld_items:
                    pages[page.url] = page
                else:
                    logger.warning("Skipping empty page %s", url)
            except httpx.HTTPError as exc:
                logger.warning("Failed to scrape %s: %s", url, exc)
            except Exception as exc:
                logger.warning("Unexpected error scraping %s: %s", url, exc)

            if idx < len(urls) and rate_limit_delay > 0:
                time.sleep(rate_limit_delay)
    finally:
        if owns_client:
            http.close()

    return pages


def scrape_website_sitemap(
    base_url: str,
    rate_limit_delay: float = 0.5,
    max_urls: int = 50,
    client: httpx.Client | None = None,
) -> dict[str, ScrapedPage]:
    """Scrape a website using sitemap.xml, falling back to single-URL scrape if absent."""
    urls = fetch_sitemap_urls(base_url, client=client)
    if not urls:
        logger.info("No sitemap URLs found for %s; falling back to single page.", base_url)
        page = scrape_website(base_url, client=client)
        return {page.url: page} if (page.markdown or page.json_ld_items) else {}

    filtered = filter_product_pages(urls)
    if not filtered:
        return {}
    return scrape_multiple_urls(
        filtered,
        rate_limit_delay=rate_limit_delay,
        max_urls=max_urls,
        client=client,
    )
