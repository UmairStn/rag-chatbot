"""Owner-only HS256 JWT helpers for the Admin Dashboard."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac

import jwt
from jwt import InvalidTokenError

from core.config import Settings


class AdminJWTError(ValueError):
    """Raised when an Admin JWT token is missing, invalid, or expired."""


def resolve_jwt_secret(settings: Settings) -> str:
    """Return configured JWT secret or a deterministic fallback derived from API_KEY."""
    if (settings.jwt_secret_key or "").strip():
        return settings.jwt_secret_key.strip()
    if (settings.api_key or "").strip():
        return hashlib.sha256(f"admin-jwt:{settings.api_key}".encode("utf-8")).hexdigest()
    raise AdminJWTError("JWT_SECRET_KEY or API_KEY must be configured.")


def verify_admin_credentials(username: str, password: str, settings: Settings) -> bool:
    """Verify owner-only dashboard login credentials using constant-time comparisons."""
    expected_user = (settings.admin_username or "admin").strip()
    expected_pass = (settings.admin_password or "").strip() or (settings.api_key or "").strip()
    if not expected_pass:
        return False

    user_ok = hmac.compare_digest((username or "").strip(), expected_user)
    pass_ok = hmac.compare_digest(password or "", expected_pass)
    return user_ok and pass_ok


def create_admin_access_token(username: str, settings: Settings) -> tuple[str, int]:
    """Create a signed HS256 Admin JWT and return (token, expires_in_seconds)."""
    secret = resolve_jwt_secret(settings)
    expires_seconds = int(settings.jwt_expire_minutes) * 60
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "role": "admin",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_seconds)).timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm="HS256")
    return token, expires_seconds


def decode_admin_access_token(token: str, settings: Settings) -> dict:
    """Decode and validate an HS256 Admin JWT."""
    secret = resolve_jwt_secret(settings)
    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except InvalidTokenError as exc:
        raise AdminJWTError("Invalid or expired admin token.") from exc

    if payload.get("role") != "admin" or not payload.get("sub"):
        raise AdminJWTError("Token does not carry admin privileges.")
    return payload
