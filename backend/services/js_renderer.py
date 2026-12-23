"""Optional Playwright headless browser fallback for JS-rendered SPA websites."""

from __future__ import annotations

import logging
from typing import Callable

from core.config import get_settings
from core.ssrf import validate_safe_url

logger = logging.getLogger(__name__)

SPA_MARKERS = (
    'id="__next"',
    'id="root"',
    'id="app"',
    "enable javascript",
    "you need to enable javascript",
)


def needs_js_rendering(raw_html: str, extracted_markdown: str) -> bool:
    """Return True when static HTML looks like an empty SPA shell."""
    if len((extracted_markdown or "").strip()) >= 200:
        return False
    low = (raw_html or "").lower()
    return any(marker in low for marker in SPA_MARKERS) or len((extracted_markdown or "").strip()) < 60


def render_page_html(
    url: str,
    url_validator: Callable[[str], str] | None = None,
    timeout_ms: int = 20000,
) -> str | None:
    """Render a URL using headless Chromium when Playwright is installed and enabled."""
    if not get_settings().enable_playwright_fallback:
        return None

    validator = url_validator or validate_safe_url
    safe_url = validator(url)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        logger.warning(
            "ENABLE_PLAYWRIGHT_FALLBACK=True but playwright is not installed; skipping JS render for %s",
            safe_url,
        )
        return None

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context()
            page = context.new_page()

            def handle_route(route) -> None:
                req_url = route.request.url
                if req_url.startswith(("data:", "blob:")):
                    route.continue_()
                    return
                try:
                    validator(req_url)
                except Exception:
                    route.abort()
                    return
                route.continue_()

            page.route("**/*", handle_route)
            page.goto(safe_url, wait_until="networkidle", timeout=timeout_ms)
            return page.content()
        finally:
            browser.close()
