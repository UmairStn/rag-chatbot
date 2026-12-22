"""Offline unit tests for structure-aware parent-child chunker."""

from services.chunker import chunk_scraped_page
from services.scraper import ScrapedPage


def test_chunk_scraped_page_creates_contextual_parent_child_and_json_ld_chunks():
    long_specs = "\n\n".join(
        [f"Specification item {i}: supports 65W USB-C Power Delivery and thermal protection." for i in range(1, 22)]
    )
    markdown = (
        "# Charging Devices\n\n"
        "Check out [MegaCharge 100](/products/megacharge-100) for laptops.\n\n"
        f"{long_specs}\n\n"
        "## Return Policy\n\n"
        "All items include a 30-day no-questions-asked return window."
    )
    page = ScrapedPage(
        url="https://acme.example.com/guide",
        title="Acme Guide",
        description="Guide",
        markdown=markdown,
        json_ld_items=[
            {
                "type": "Product",
                "name": "MegaCharge 100",
                "description": "100W GaN charger",
                "price": "79.00",
                "currency": "USD",
                "availability": "InStock",
                "url": "https://acme.example.com/products/megacharge-100",
            }
        ],
        product_links=["https://acme.example.com/products/megacharge-100"],
    )

    chunks = chunk_scraped_page(page, parent_max_tokens=400, child_max_tokens=100, child_overlap_tokens=20)
    assert len(chunks) >= 3

    # First chunk is structured JSON-LD product
    assert chunks[0].section_title == "MegaCharge 100"
    assert "[Page: Acme Guide | Section: MegaCharge 100 | URL: https://acme.example.com/guide]" in chunks[0].enriched_text
    assert chunks[0].product_links == ["https://acme.example.com/products/megacharge-100"]

    # Markdown chunks retain contextual header and parent section text
    policy_chunks = [c for c in chunks if c.section_title == "Return Policy"]
    assert len(policy_chunks) == 1
    assert "30-day no-questions-asked return window" in policy_chunks[0].parent_text
    assert "[Page: Acme Guide | Section: Return Policy | URL: https://acme.example.com/guide]" in policy_chunks[0].enriched_text


def test_chunk_empty_page_returns_empty_list():
    empty_page = ScrapedPage(
        url="https://acme.example.com/empty",
        title="Empty",
        description="",
        markdown="",
    )
    assert chunk_scraped_page(empty_page) == []
