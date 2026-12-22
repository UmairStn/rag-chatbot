"""
Authentication middleware for API key validation.
"""

import hmac
from fastapi import HTTPException, status
from fastapi.security import APIKeyHeader

from core.config import get_settings

API_KEY_HEADER = APIKeyHeader(name="X-API-Key")


class APIKeyValidator:
    """Validates API keys for protecting endpoints."""

    @staticmethod
    def get_valid_api_key() -> str:
        """Get the valid API key from settings."""
        api_key = get_settings().api_key
        if not api_key:
            raise ValueError("API_KEY not set in environment variables")
        return api_key

    @staticmethod
    async def verify_api_key(api_key: str) -> str:
        """Verify the provided API key matches the configured key using constant-time comparison."""
        try:
            valid_key = APIKeyValidator.get_valid_api_key()
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="API configuration error",
            )

        if not hmac.compare_digest(api_key or "", valid_key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API key",
            )

        return api_key
