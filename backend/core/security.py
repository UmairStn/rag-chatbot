"""API key hashing/generation and tenant allowed-domain origin validation."""

from __future__ import annotations

import hashlib
import secrets
from urllib.parse import urlparse


def hash_api_key(raw_key: str) -> str:
    """Compute SHA-256 hex digest of a raw API key for storage and lookup."""
    return hashlib.sha256((raw_key or "").encode("utf-8")).hexdigest()


def generate_tenant_api_key() -> tuple[str, str, str]:
    """Generate a new tenant API key returning (raw_key, key_prefix, key_hash)."""
    raw_key = f"sk_live_{secrets.token_urlsafe(32)}"
    return raw_key, raw_key[:12], hash_api_key(raw_key)


def extract_request_origin(
    origin_header: str | None,
    referer_header: str | None = None,
) -> str | None:
    """Extract normalized 'scheme://host[:port]' from Origin or Referer headers."""
    for candidate in (origin_header, referer_header):
        if not candidate:
            continue
        cleaned = candidate.strip()
        if not cleaned or cleaned.lower() == "null":
            continue
        parsed = urlparse(cleaned)
        scheme = (parsed.scheme or "").lower()
        hostname = (parsed.hostname or "").lower()
        if scheme not in ("http", "https") or not hostname:
            continue
        netloc = hostname
        if parsed.port is not None:
            netloc = f"{hostname}:{parsed.port}"
        return f"{scheme}://{netloc}"
    return None


def _effective_port(scheme: str, port: int | None) -> int:
    if port is not None:
        return port
    return 443 if scheme == "https" else 80


def _parse_allowed_pattern(pattern: str) -> tuple[str | None, str, str | None] | None:
    """Parse an allowed domain rule into (scheme, host_pattern, port_spec)."""
    raw = (pattern or "").strip().lower().rstrip("/")
    if not raw:
        return None

    has_scheme = "://" in raw
    to_parse = raw if has_scheme else f"http://{raw}"
    parsed = urlparse(to_parse)
    host = (parsed.hostname or "").lower()
    if not host:
        return None

    scheme = parsed.scheme.lower() if has_scheme else None
    netloc = parsed.netloc
    port_spec: str | None = None
    if ":" in netloc.rsplit("]", 1)[-1]:
        port_part = netloc.rsplit(":", 1)[-1]
        if port_part == "*":
            port_spec = "*"
        elif port_part.isdigit():
            port_spec = port_part
    elif has_scheme:
        port_spec = str(443 if scheme == "https" else 80)

    return scheme, host, port_spec


def is_origin_allowed(origin: str | None, allowed_domains: list[str]) -> bool:
    """Verify whether a normalized request Origin matches any tenant allowed_domains entry."""
    if not origin or not allowed_domains:
        return False

    parsed_origin = urlparse(origin)
    orig_scheme = (parsed_origin.scheme or "").lower()
    orig_host = (parsed_origin.hostname or "").lower()
    if orig_scheme not in ("http", "https") or not orig_host:
        return False
    orig_port = _effective_port(orig_scheme, parsed_origin.port)

    for entry in allowed_domains:
        parsed_rule = _parse_allowed_pattern(entry)
        if parsed_rule is None:
            continue
        rule_scheme, rule_host, rule_port = parsed_rule

        if rule_scheme is not None and rule_scheme != orig_scheme:
            continue

        if rule_port is not None and rule_port != "*" and int(rule_port) != orig_port:
            continue

        if rule_host.startswith("*."):
            base = rule_host[2:]
            if base and orig_host.endswith(f".{base}"):
                return True
        elif orig_host == rule_host:
            return True

    return False
