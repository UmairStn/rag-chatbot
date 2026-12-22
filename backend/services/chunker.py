"""
Structure-aware Markdown chunker with Parent-Child sections and contextual headers.

Zero LLM calls: runs locally in Python to preserve free-tier API quota.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from services.scraper import ScrapedPage

try:
    import tiktoken

    _ENCODING = tiktoken.get_encoding("cl100k_base")
except Exception:  # pragma: no cover - optional runtime dependency fallback
    _ENCODING = None

HEADING_PATTERN = re.compile(r"^(#{1,4})\s+(.+)$")
URL_IN_TEXT_PATTERN = re.compile(r"https?://[^\s\)\]>\"']+")


@dataclass
class DocumentChunk:
    """A retrievable child chunk linked to its broader parent section and source metadata."""

    chunk_text: str
    enriched_text: str
    parent_text: str
    source_url: str
    page_title: str
    section_title: str
    chunk_index: int
    content_hash: str
    product_links: list[str] = field(default_factory=list)


def count_tokens(text: str) -> int:
    """Count tokens using tiktoken when available, falling back to a 4-chars/token estimate."""
    if not text:
        return 0
    if _ENCODING is not None:
        return len(_ENCODING.encode(text))
    return max(1, (len(text) + 3) // 4)


def _split_paragraphs_into_windows(
    text: str,
    max_tokens: int,
    overlap_tokens: int = 0,
) -> list[str]:
    """Split text along paragraph/sentence/word boundaries under max_tokens."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if count_tokens(cleaned) <= max_tokens:
        return [cleaned]

    # Break into atomic units (paragraphs first, then sentences/words for oversized paragraphs)
    units: list[str] = []
    for para in re.split(r"\n\s*\n", cleaned):
        para = para.strip()
        if not para:
            continue
        if count_tokens(para) <= max_tokens:
            units.append(para)
        else:
            sentences = re.split(r"(?<=[.!?])\s+", para)
            for sent in sentences:
                sent = sent.strip()
                if not sent:
                    continue
                if count_tokens(sent) <= max_tokens:
                    units.append(sent)
                else:
                    words = sent.split()
                    buf: list[str] = []
                    for word in words:
                        candidate = " ".join(buf + [word])
                        if buf and count_tokens(candidate) > max_tokens:
                            units.append(" ".join(buf))
                            buf = [word]
                        else:
                            buf.append(word)
                    if buf:
                        units.append(" ".join(buf))

    windows: list[str] = []
    current: list[str] = []

    for unit in units:
        candidate = "\n\n".join(current + [unit]) if current else unit
        if current and count_tokens(candidate) > max_tokens:
            windows.append("\n\n".join(current))
            if overlap_tokens > 0:
                overlap_buf: list[str] = []
                for prev_unit in reversed(current):
                    test_overlap = "\n\n".join([prev_unit] + overlap_buf)
                    if count_tokens(test_overlap) <= overlap_tokens:
                        overlap_buf.insert(0, prev_unit)
                    else:
                        break
                current = overlap_buf + [unit]
                # Ensure current itself doesn't exceed max_tokens after adding unit
                while len(current) > 1 and count_tokens("\n\n".join(current)) > max_tokens:
                    current.pop(0)
            else:
                current = [unit]
        else:
            current.append(unit)

    if current:
        windows.append("\n\n".join(current))

    return windows


def _split_markdown_by_headings(markdown: str, default_title: str) -> list[tuple[str, str]]:
    """Split Markdown into (section_title, section_body) tuples along ATX headings."""
    if not markdown or not markdown.strip():
        return []

    sections: list[tuple[str, str]] = []
    current_title = default_title or "Overview"
    current_lines: list[str] = []

    for line in markdown.splitlines():
        match = HEADING_PATTERN.match(line.strip())
        if match:
            body = "\n".join(current_lines).strip()
            if body:
                sections.append((current_title, body))
            current_title = match.group(2).strip()
            current_lines = [line.strip()]
        else:
            current_lines.append(line)

    trailing_body = "\n".join(current_lines).strip()
    if trailing_body:
        sections.append((current_title, trailing_body))

    return sections


def _extract_section_product_links(
    parent_text: str,
    page_product_links: list[str],
) -> list[str]:
    """Select product links most relevant to a section without flooding unrelated chunks."""
    inline_urls = URL_IN_TEXT_PATTERN.findall(parent_text)
    page_link_set = set(page_product_links)

    matched = []
    seen: set[str] = set()
    for url in inline_urls:
        clean_url = url.rstrip(".,;:")
        if clean_url in page_link_set and clean_url not in seen:
            seen.add(clean_url)
            matched.append(clean_url)

    if matched:
        return matched[:5]

    # Only attach page-level product links if the page is focused (<= 5 product links)
    if len(page_product_links) <= 5:
        return list(page_product_links)

    return []


def _format_contextual_header(page_title: str, section_title: str, source_url: str) -> str:
    return f"[Page: {page_title} | Section: {section_title} | URL: {source_url}]"


def _format_json_ld_chunk(
    item: dict[str, str],
    page: ScrapedPage,
    chunk_index: int,
) -> DocumentChunk | None:
    item_type = item.get("type", "")
    if item_type == "Product":
        lines = [f"Product: {item.get('name', '')}"]
        if item.get("description"):
            lines.append(f"Description: {item['description']}")
        if item.get("price"):
            currency = item.get("currency", "").strip()
            price_str = f"{currency} {item['price']}".strip() if currency else item["price"]
            lines.append(f"Price: {price_str}")
        if item.get("availability"):
            lines.append(f"Availability: {item['availability']}")
        if item.get("url"):
            lines.append(f"URL: {item['url']}")
        body = "\n".join(lines)
        section_title = item.get("name", "Product")
        links = [item["url"]] if item.get("url") else []
    elif item_type == "FAQ":
        body = f"Question: {item.get('question', '')}\nAnswer: {item.get('answer', '')}"
        section_title = "FAQ"
        links = []
    else:
        return None

    header = _format_contextual_header(page.title, section_title, page.url)
    return DocumentChunk(
        chunk_text=body,
        enriched_text=f"{header}\n\n{body}",
        parent_text=body,
        source_url=page.url,
        page_title=page.title,
        section_title=section_title,
        chunk_index=chunk_index,
        content_hash=page.content_hash,
        product_links=links,
    )


def chunk_scraped_page(
    page: ScrapedPage,
    parent_max_tokens: int = 900,
    child_max_tokens: int = 300,
    child_overlap_tokens: int = 45,
) -> list[DocumentChunk]:
    """Build contextual parent-child chunks and structured JSON-LD chunks from a ScrapedPage."""
    chunks: list[DocumentChunk] = []
    idx = 0

    for item in page.json_ld_items:
        structured_chunk = _format_json_ld_chunk(item, page, idx)
        if structured_chunk is not None:
            chunks.append(structured_chunk)
            idx += 1

    sections = _split_markdown_by_headings(page.markdown, default_title=page.title)
    for section_title, section_body in sections:
        parent_blocks = _split_paragraphs_into_windows(
            section_body, max_tokens=parent_max_tokens, overlap_tokens=0
        )
        for parent_block in parent_blocks:
            section_links = _extract_section_product_links(parent_block, page.product_links)
            child_blocks = _split_paragraphs_into_windows(
                parent_block,
                max_tokens=child_max_tokens,
                overlap_tokens=child_overlap_tokens,
            )
            header = _format_contextual_header(page.title, section_title, page.url)
            for child in child_blocks:
                chunks.append(
                    DocumentChunk(
                        chunk_text=child,
                        enriched_text=f"{header}\n\n{child}",
                        parent_text=parent_block,
                        source_url=page.url,
                        page_title=page.title,
                        section_title=section_title,
                        chunk_index=idx,
                        content_hash=page.content_hash,
                        product_links=section_links,
                    )
                )
                idx += 1

    return chunks


def chunk_scraped_pages(
    pages: dict[str, ScrapedPage],
    parent_max_tokens: int = 900,
    child_max_tokens: int = 300,
    child_overlap_tokens: int = 45,
) -> list[DocumentChunk]:
    """Chunk a collection of scraped pages."""
    all_chunks: list[DocumentChunk] = []
    for page in pages.values():
        all_chunks.extend(
            chunk_scraped_page(
                page,
                parent_max_tokens=parent_max_tokens,
                child_max_tokens=child_max_tokens,
                child_overlap_tokens=child_overlap_tokens,
            )
        )
    return all_chunks
