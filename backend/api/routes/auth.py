"""Owner-only Admin Dashboard authentication endpoints (/api/v1/auth/*)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from api.middleware.auth import require_admin_key
from api.models.schemas import AdminLoginRequest, AdminProfileResponse, AdminTokenResponse
from core.config import get_settings
from core.jwt_auth import AdminJWTError, create_admin_access_token, verify_admin_credentials

router = APIRouter(prefix="/api/v1/auth", tags=["Admin Auth"])


@router.post(
    "/login",
    response_model=AdminTokenResponse,
    summary="Admin dashboard login",
    description="Verify owner credentials from environment settings and issue an HS256 JWT.",
)
async def admin_login(body: AdminLoginRequest):
    settings = get_settings()
    if not verify_admin_credentials(body.username, body.password, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin username or password.",
        )

    try:
        token, expires_in = create_admin_access_token(body.username.strip(), settings)
    except AdminJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return AdminTokenResponse(
        access_token=token,
        token_type="bearer",
        username=body.username.strip(),
        expires_in=expires_in,
    )


@router.get(
    "/me",
    response_model=AdminProfileResponse,
    summary="Get authenticated admin profile",
)
async def admin_me(username: str = Depends(require_admin_key)):
    return AdminProfileResponse(username=username, role="admin")
