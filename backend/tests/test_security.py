"""Offline unit tests for SSRF protection, API key hashing, and Origin domain matching."""

import httpx
import pytest

from core.security import extract_request_origin, generate_tenant_api_key, hash_api_key, is_origin_allowed
from core.ssrf import SSRFValidationError, validate_safe_url
from services.scraper import scrape_website


def _public_resolver(hostname: str, port: int) -> list[str]:
    return ["93.184.216.34"]


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "file:///etc/passwd",
        "ftp://example.com/file",
        "gopher://127.0.0.1:6379/_INFO",
        "https://user:pass@example.com/",
        "http://localhost:8000/admin",
        "http://127.0.0.1:8000",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://internal-service.local/api",
        "http://db.internal:5432",
        "http://10.0.0.5/secret",
        "http://192.168.1.10/router",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
    ],
)
def test_ssrf_blocks_unsafe_schemes_hosts_and_ips(bad_url):
    with pytest.raises(SSRFValidationError):
        validate_safe_url(bad_url, allow_private=False, resolver=_public_resolver)


def test_ssrf_blocks_dns_resolving_to_private_ip():
    def private_dns(hostname: str, port: int) -> list[str]:
        return ["10.20.30.40"]

    with pytest.raises(SSRFValidationError, match="blocked non-public IP"):
        validate_safe_url("https://rebind.attacker.com/", allow_private=False, resolver=private_dns)


def test_ssrf_allows_public_url_and_blocks_unsafe_redirect():
    assert (
        validate_safe_url("https://shop.example.com/products", allow_private=False, resolver=_public_resolver)
        == "https://shop.example.com/products"
    )

    def redirect_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "shop.example.com":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1:8000/secret"})
        return httpx.Response(200, text="should never fetch")

    client = httpx.Client(transport=httpx.MockTransport(redirect_handler))
    with pytest.raises(SSRFValidationError):
        scrape_website(
            "https://shop.example.com/",
            client=client,
            url_validator=lambda u: validate_safe_url(u, allow_private=False, resolver=_public_resolver),
        )


def test_api_key_generation_and_hashing():
    raw_key, prefix, key_hash = generate_tenant_api_key()
    assert raw_key.startswith("sk_live_")
    assert prefix == raw_key[:12]
    assert len(key_hash) == 64
    assert hash_api_key(raw_key) == key_hash


def test_origin_extraction_and_domain_matching():
    assert extract_request_origin("https://Shop.Example.com/path", None) == "https://shop.example.com"
    assert extract_request_origin(None, "https://sub.shop.com:8443/page?a=1") == "https://sub.shop.com:8443"
    assert extract_request_origin("null", None) is None

    allowed = ["https://shop.example.com", "*.trusted.com", "http://localhost:3000"]
    assert is_origin_allowed("https://shop.example.com", allowed) is True
    assert is_origin_allowed("https://app.trusted.com", allowed) is True
    assert is_origin_allowed("http://localhost:3000", allowed) is True

    # Reject scheme mismatch, spoofed suffix, wrong port, or empty allowlist
    assert is_origin_allowed("http://shop.example.com", allowed) is False
    assert is_origin_allowed("https://evil-shop.example.com", allowed) is False
    assert is_origin_allowed("https://eviltrusted.com", allowed) is False
    assert is_origin_allowed("http://localhost:9999", allowed) is False
    assert is_origin_allowed("https://shop.example.com", []) is False
