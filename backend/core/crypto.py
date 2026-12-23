"""Application-layer Fernet encryption for persisted chat messages."""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

ENC_PREFIX = "fernet:v1:"


class MessageCryptoError(ValueError):
    """Raised when encrypted chat history cannot be decrypted with the configured key."""


def _build_fernet(key: str) -> Fernet:
    cleaned = (key or "").strip()
    if not cleaned:
        raise MessageCryptoError("CHAT_ENCRYPTION_KEY is empty.")
    try:
        return Fernet(cleaned.encode("utf-8"))
    except Exception as exc:
        raise MessageCryptoError("Invalid CHAT_ENCRYPTION_KEY; must be a 32-byte urlsafe base64 Fernet key.") from exc


def encrypt_message_content(plaintext: str, key: str) -> str:
    """Encrypt message content with Fernet when key is configured; otherwise return plaintext."""
    if not (key or "").strip():
        return plaintext
    token = _build_fernet(key).encrypt((plaintext or "").encode("utf-8")).decode("utf-8")
    return f"{ENC_PREFIX}{token}"


def decrypt_message_content(stored: str, key: str) -> str:
    """Decrypt 'fernet:v1:' message payloads; pass through legacy unprefixed plaintext."""
    if not stored or not stored.startswith(ENC_PREFIX):
        return stored
    if not (key or "").strip():
        raise MessageCryptoError(
            "Encrypted chat message encountered but CHAT_ENCRYPTION_KEY is not configured."
        )
    raw_token = stored[len(ENC_PREFIX) :]
    try:
        return _build_fernet(key).decrypt(raw_token.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise MessageCryptoError("Failed to decrypt chat message with configured CHAT_ENCRYPTION_KEY.") from exc
