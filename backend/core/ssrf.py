"""SSRF URL, DNS/IP, and redirect validation helpers for website scraping."""

from __future__ import annotations

import ipaddress
import socket
from typing import Callable
from urllib.parse import urlparse

from core.config import get_settings

BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "instance-data",
    }
)
BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost", ".arpa")


class SSRFValidationError(ValueError):
    """Raised when a target URL violates SSRF safety rules."""


IpResolver = Callable[[str, int], list[str]]


def _default_ip_resolver(hostname: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            ips.append(str(sockaddr[0]))
    return ips


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        if _is_disallowed_ip(ip_obj.ipv4_mapped):
            return True
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_safe_url(
    url: str,
    *,
    allow_private: bool | None = None,
    check_dns: bool = True,
    resolver: IpResolver | None = None,
) -> str:
    """
    Validate that a URL is a safe public HTTP(S) target before fetching.

    Blocks non-HTTP(S) schemes, embedded credentials, internal hostnames,
    and private/loopback/link-local/reserved IP ranges (including DNS resolution).
    """
    if not isinstance(url, str) or not url.strip():
        raise SSRFValidationError("URL cannot be empty.")

    cleaned = url.strip()
    parsed = urlparse(cleaned)

    if parsed.scheme.lower() not in ("http", "https"):
        raise SSRFValidationError(
            f"Unsupported URL scheme '{parsed.scheme}'. Only http and https are allowed."
        )

    if parsed.username or parsed.password:
        raise SSRFValidationError("URLs containing embedded credentials are not allowed.")

    hostname = (parsed.hostname or "").strip().rstrip(".").lower()
    if not hostname:
        raise SSRFValidationError("URL must include a valid hostname.")

    allow_priv = (
        get_settings().allow_private_ingest_urls if allow_private is None else allow_private
    )
    if allow_priv:
        return cleaned

    if hostname in BLOCKED_HOSTNAMES or any(
        hostname.endswith(suffix) for suffix in BLOCKED_HOST_SUFFIXES
    ):
        raise SSRFValidationError(f"Blocked internal or local hostname: '{hostname}'.")

    # Check literal IPv4 / IPv6 hostnames directly
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_disallowed_ip(literal_ip):
            raise SSRFValidationError(
                f"Blocked private or non-routable IP address: '{hostname}'."
            )
        return cleaned

    if not check_dns:
        return cleaned

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    resolve_fn = resolver or _default_ip_resolver
    try:
        resolved_ips = resolve_fn(hostname, port)
    except OSError as exc:
        raise SSRFValidationError(f"Could not resolve hostname '{hostname}'.") from exc

    if not resolved_ips:
        raise SSRFValidationError(f"Hostname '{hostname}' did not resolve to any IP address.")

    for raw_ip in resolved_ips:
        # Strip IPv6 zone index if present (e.g. fe80::1%eth0)
        ip_str = raw_ip.split("%", 1)[0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise SSRFValidationError(
                f"Invalid resolved IP '{raw_ip}' for '{hostname}'."
            ) from exc
        if _is_disallowed_ip(ip_obj):
            raise SSRFValidationError(
                f"Hostname '{hostname}' resolves to blocked non-public IP '{ip_str}'."
            )

    return cleaned


def validate_safe_urls(
    urls: str | list[str],
    *,
    allow_private: bool | None = None,
    check_dns: bool = True,
    resolver: IpResolver | None = None,
) -> list[str]:
    """Validate a single URL or list of URLs against SSRF rules."""
    url_list = [urls] if isinstance(urls, str) else list(urls)
    if not url_list:
        raise SSRFValidationError("At least one URL is required.")
    return [
        validate_safe_url(
            item,
            allow_private=allow_private,
            check_dns=check_dns,
            resolver=resolver,
        )
        for item in url_list
    ]
