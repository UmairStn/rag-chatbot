"""Per-IP and per-tenant rate limiting powered by slowapi + limits."""

from __future__ import annotations

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from limits import parse as parse_limit
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from core.config import get_settings
from core.security import hash_api_key


def get_ip_rate_key(request: Request) -> str:
    """Rate-limit bucket keyed by client IP address."""
    return f"ip:{get_remote_address(request)}"


def get_api_key_or_ip_rate_key(request: Request) -> str:
    """Rate-limit bucket keyed by API key hash when present, else client IP."""
    raw_key = request.headers.get("X-API-Key")
    if raw_key:
        return f"key:{hash_api_key(raw_key)[:16]}"
    return get_ip_rate_key(request)


def _is_rate_limit_disabled() -> bool:
    return not get_settings().rate_limit_enabled


limiter = Limiter(key_func=get_ip_rate_key, enabled=True)


def enforce_tenant_rate_limit(
    tenant_slug: str,
    limit_value: str,
    scope: str = "public_chat",
) -> None:
    """Check and consume one hit from a per-tenant rate limit bucket."""
    if _is_rate_limit_disabled():
        return

    parsed = parse_limit(limit_value)
    bucket_key = f"tenant:{scope}:{tenant_slug}"
    if not limiter.limiter.hit(parsed, bucket_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded ({limit_value}). Please try again shortly.",
            headers={"Retry-After": "60"},
        )


def reset_rate_limiter() -> None:
    """Clear in-memory rate-limit counters (intended for tests)."""
    limiter._storage.reset()


async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Return consistent JSON ErrorResponse when slowapi blocks a request."""
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": "60"},
        content={
            "status": "error",
            "error": "Rate Limit Exceeded",
            "message": f"Too many requests ({exc.detail}). Please try again shortly.",
        },
    )
