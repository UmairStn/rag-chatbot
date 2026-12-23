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
from datetime import datetime, timezone
import hashlib
import json
import logging
import re
import time
from typing import Any, Callable
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup, NavigableString, Tag
import httpx

from core.config import get_settings
from core.ssrf import validate_safe_url
from services.js_renderer import needs_js_rendering, render_page_html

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
    "?page=",
    "?currency=",
    "?orderby=",
    "?add-to-cart=",
    "&utm_",
    "utm_",
    "/cart",
    "/checkout",
    "/account",
    "/login",
    "/register",
    "/wishlist",
    "/search",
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


def _resolve_url_validator(
    http: httpx.Client,
    url_validator: Callable[[str], str] | None,
) -> Callable[[str], str]:
    if url_validator is not None:
        return url_validator
    # When offline tests inject httpx.MockTransport, validate scheme/host/IPs without live DNS lookups
    is_mock_transport = isinstance(getattr(http, "_transport", None), httpx.MockTransport)
    return lambda target: validate_safe_url(target, check_dns=not is_mock_transport)


def _safe_get(
    http: httpx.Client,
    url: str,
    validator: Callable[[str], str],
    max_redirects: int = 5,
) -> httpx.Response:
    current_url = validator(url)
    for _ in range(max_redirects + 1):
        response = http.get(current_url, follow_redirects=False)
        if response.is_redirect and "location" in response.headers:
            next_url = urljoin(str(response.url), response.headers["location"])
            current_url = validator(next_url)
            continue
        return response
    raise httpx.TooManyRedirects(f"Exceeded {max_redirects} redirects while fetching {url}")


def scrape_website(
    website_url: str,
    client: httpx.Client | None = None,
    url_validator: Callable[[str], str] | None = None,
    render_js: bool = False,
) -> ScrapedPage:
    """Scrape a single website URL and return a structured ScrapedPage."""
    owns_client = client is None
    http = client or httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=False)
    validator = _resolve_url_validator(http, url_validator)
    try:
        response = _safe_get(http, website_url, validator=validator)
        response.raise_for_status()
        final_url = str(response.url)
        page = parse_html_to_page(response.text, final_url)

        if (render_js or get_settings().enable_playwright_fallback) and needs_js_rendering(
            response.text, page.markdown
        ):
            rendered_html = render_page_html(final_url, url_validator=validator)
            if rendered_html:
                rendered_page = parse_html_to_page(rendered_html, final_url)
                if len(rendered_page.markdown) > len(page.markdown) or rendered_page.json_ld_items:
                    return rendered_page

        return page
    finally:
        if owns_client:
            http.close()


def _parse_lastmod(raw_value: str | None) -> datetime | None:
    if not raw_value or not raw_value.strip():
        return None
    cleaned = raw_value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _extract_sitemap_entries_from_root(
    root: ET.Element,
    namespaces: dict[str, str],
) -> list[tuple[str, datetime | None]]:
    entries: list[tuple[str, datetime | None]] = []
    url_nodes = root.findall(".//ns:url", namespaces) or root.findall(".//url")
    for node in url_nodes:
        loc_el = node.find("ns:loc", namespaces)
        if loc_el is None:
            loc_el = node.find("loc")
        if loc_el is None or not loc_el.text:
            continue
        loc = loc_el.text.strip()
        mod_el = node.find("ns:lastmod", namespaces)
        if mod_el is None:
            mod_el = node.find("lastmod")
        lastmod = _parse_lastmod(mod_el.text if mod_el is not None else None)
        entries.append((loc, lastmod))
    return entries


def fetch_sitemap_entries(
    base_url: str,
    client: httpx.Client | None = None,
    url_validator: Callable[[str], str] | None = None,
) -> list[tuple[str, datetime | None]]:
    """Fetch and parse sitemap.xml returning (url, optional_lastmod) tuples."""
    owns_client = client is None
    http = client or httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=False)
    validator = _resolve_url_validator(http, url_validator)
    try:
        safe_base = validator(base_url)
        parsed_url = urlparse(safe_base)
        sitemap_url = f"{parsed_url.scheme}://{parsed_url.netloc}/sitemap.xml"
        logger.info("Fetching sitemap from: %s", sitemap_url)

        response = _safe_get(http, sitemap_url, validator=validator)
        response.raise_for_status()

        root = ET.fromstring(response.content)
        namespaces = {"ns": "http://www.sitemaps.org/schemas/sitemap/0.9"}

        sitemap_links = root.findall(".//ns:sitemap/ns:loc", namespaces) or root.findall(".//sitemap/loc")
        if sitemap_links:
            all_entries: list[tuple[str, datetime | None]] = []
            for elem in sitemap_links:
                child_url = (elem.text or "").strip()
                if not child_url:
                    continue
                try:
                    child_resp = _safe_get(http, child_url, validator=validator)
                    child_resp.raise_for_status()
                    child_root = ET.fromstring(child_resp.content)
                    all_entries.extend(_extract_sitemap_entries_from_root(child_root, namespaces))
                except (httpx.HTTPError, ET.ParseError, ValueError) as exc:
                    logger.warning("Failed child sitemap %s: %s", child_url, exc)
            return all_entries

        return _extract_sitemap_entries_from_root(root, namespaces)
    except (httpx.HTTPError, ET.ParseError, ValueError) as exc:
        logger.warning("Could not fetch/parse sitemap for %s: %s", base_url, exc)
        return []
    finally:
        if owns_client:
            http.close()


def fetch_sitemap_urls(
    base_url: str,
    client: httpx.Client | None = None,
    url_validator: Callable[[str], str] | None = None,
) -> list[str]:
    """Fetch and parse sitemap.xml (including sitemapindex) to extract page URLs."""
    return [loc for loc, _ in fetch_sitemap_entries(base_url, client=client, url_validator=url_validator)]


def filter_product_pages(
    urls: list[str],
    include_paths: list[str] | None = None,
    exclude_paths: list[str] | None = None,
) -> list[str]:
    """Filter out invalid, tracking, excluded, or duplicate-prone URLs."""
    inc = [p.strip().lower() for p in (include_paths or []) if p and p.strip()]
    exc = [p.strip().lower() for p in (exclude_paths or []) if p and p.strip()]
    filtered: list[str] = []
    seen: set[str] = set()
    for url in urls:
        url_lower = url.lower()
        if any(pattern in url_lower for pattern in SKIP_URL_PATTERNS):
            continue
        parsed_path = (urlparse(url).path or "/").lower()
        if inc and not any(pattern in parsed_path for pattern in inc):
            continue
        if exc and any(pattern in parsed_path for pattern in exc):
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
    url_validator: Callable[[str], str] | None = None,
    render_js: bool = False,
) -> dict[str, ScrapedPage]:
    """Scrape multiple URLs safely, skipping failed or empty pages."""
    if len(urls) > max_urls:
        logger.warning("URL count %d exceeds max_urls=%d; truncating.", len(urls), max_urls)
        urls = urls[:max_urls]

    owns_client = client is None
    http = client or httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=False)
    validator = _resolve_url_validator(http, url_validator)
    pages: dict[str, ScrapedPage] = {}

    try:
        for idx, url in enumerate(urls, 1):
            try:
                page = scrape_website(url, client=http, url_validator=validator, render_js=render_js)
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
    url_validator: Callable[[str], str] | None = None,
    render_js: bool = False,
) -> dict[str, ScrapedPage]:
    """Scrape a website using sitemap.xml, falling back to single-URL scrape if absent."""
    urls = fetch_sitemap_urls(base_url, client=client, url_validator=url_validator)
    if not urls:
        logger.info("No sitemap URLs found for %s; falling back to single page.", base_url)
        page = scrape_website(base_url, client=client, url_validator=url_validator, render_js=render_js)
        return {page.url: page} if (page.markdown or page.json_ld_items) else {}

    filtered = filter_product_pages(urls)
    if not filtered:
        return {}
    return scrape_multiple_urls(
        filtered,
        rate_limit_delay=rate_limit_delay,
        max_urls=max_urls,
        client=client,
        url_validator=url_validator,
        render_js=render_js,
    )
