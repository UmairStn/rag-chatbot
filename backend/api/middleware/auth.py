"""
Authentication & origin validation middleware for Admin (Key/JWT), Tenant, and Public Widget routes.
"""

from __future__ import annotations

import hmac
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from core.config import get_settings
from core.jwt_auth import AdminJWTError, decode_admin_access_token
from core.security import extract_request_origin, hash_api_key, is_origin_allowed
from core.validation import validate_client_id
from repositories.rag_repository import (
    AuthenticatedTenant,
    RAGRepository,
    TenantDetail,
    get_rag_repository,
)

API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
BEARER_AUTH = HTTPBearer(auto_error=False)


class APIKeyValidator:
    """Validates master admin API key and tenant-scoped API keys."""

    @staticmethod
    def get_valid_api_key() -> str:
        """Get the configured master admin API key from settings."""
        api_key = get_settings().api_key
        if not api_key:
            raise ValueError("API_KEY not set in environment variables")
        return api_key

    @staticmethod
    async def verify_api_key(api_key: str | None) -> str:
        """Verify the provided API key matches the configured master key."""
        try:
            valid_key = APIKeyValidator.get_valid_api_key()
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="API configuration error",
            )

        if not api_key or not hmac.compare_digest(api_key, valid_key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API key",
            )

        return api_key


async def require_admin_key(
    api_key: str | None = Depends(API_KEY_HEADER),
    bearer: HTTPAuthorizationCredentials | None = Depends(BEARER_AUTH),
) -> str:
    """
    FastAPI dependency protecting /api/v1/admin/* endpoints.

    Accepts either:
    - X-API-Key matching Settings.api_key
    - Authorization: Bearer <ADMIN_JWT> issued by POST /api/v1/auth/login
    """
    settings = get_settings()
    if api_key:
        await APIKeyValidator.verify_api_key(api_key)
        return settings.admin_username

    if bearer and bearer.scheme.lower() == "bearer" and bearer.credentials:
        try:
            payload = decode_admin_access_token(bearer.credentials, settings)
            return str(payload["sub"])
        except AdminJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing admin credentials (X-API-Key or Bearer token).",
    )


async def require_tenant_key(
    api_key: str | None = Depends(API_KEY_HEADER),
    repo: RAGRepository = Depends(get_rag_repository),
) -> AuthenticatedTenant:
    """FastAPI dependency authenticating a per-tenant hashed API key (sk_live_...)."""
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header",
        )

    auth_tenant = await repo.authenticate_api_key(hash_api_key(api_key))
    if auth_tenant is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked API key",
        )
    return auth_tenant


def enforce_tenant_ownership(
    auth_tenant: AuthenticatedTenant,
    requested_client_id: str,
) -> str:
    """Ensure the authenticated tenant key matches the requested client_id."""
    try:
        validated = validate_client_id(requested_client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if auth_tenant.tenant_slug != validated:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key is not authorized for the requested client_id.",
        )
    return validated


async def verify_widget_origin(
    request: Request,
    client_id: str,
    repo: RAGRepository,
) -> tuple[TenantDetail, str]:
    """Validate that a public widget request originates from an allowed tenant domain."""
    try:
        validated = validate_client_id(client_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    tenant = await repo.get_tenant_detail(validated)
    if tenant is None or not tenant.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Widget tenant '{validated}' was not found.",
        )

    origin = extract_request_origin(
        request.headers.get("origin"),
        request.headers.get("referer"),
    )
    if not is_origin_allowed(origin, tenant.allowed_domains):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not in this tenant's allowed_domains.",
        )

    assert origin is not None
    request.state.verified_widget_origin = origin
    request.state.tenant_slug = tenant.slug
    return tenant, origin
