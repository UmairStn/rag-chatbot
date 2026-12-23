"""Offline tests for Fernet chat message encryption and expiring session TTLs."""

from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet
import pytest

from core.crypto import (
    ENC_PREFIX,
    MessageCryptoError,
    decrypt_message_content,
    encrypt_message_content,
)
from tests.fakes import InMemoryRAGRepository


def test_fernet_encryption_roundtrip_and_errors():
    key = Fernet.generate_key().decode("utf-8")
    wrong_key = Fernet.generate_key().decode("utf-8")

    secret_msg = "My order #4821 has a cracked screen."
    encrypted = encrypt_message_content(secret_msg, key)
    assert encrypted.startswith(ENC_PREFIX)
    assert secret_msg not in encrypted
    assert decrypt_message_content(encrypted, key) == secret_msg

    # Legacy unprefixed plaintext still readable
    assert decrypt_message_content("legacy plaintext", key) == "legacy plaintext"

    with pytest.raises(MessageCryptoError):
        decrypt_message_content(encrypted, wrong_key)
    with pytest.raises(MessageCryptoError):
        decrypt_message_content(encrypted, "")


@pytest.mark.asyncio
async def test_session_ttl_expiration_and_encrypted_storage():
    key = Fernet.generate_key().decode("utf-8")
    repo = InMemoryRAGRepository()
    tenant = await repo.get_or_create_tenant("shop_001")

    sess = await repo.get_or_create_chat_session(tenant.id, "vis_1", ttl_hours=24)
    await repo.append_chat_turn(
        tenant_id=tenant.id,
        session_id=sess.id,
        user_text="Do you sell Bolt SKU-900?",
        assistant_text="Yes, Bolt SKU-900 is $49.99.",
        encryption_key=key,
    )

    # Stored raw values in repository are encrypted ciphertext
    assert len(repo.chat_messages) == 2
    for row in repo.chat_messages:
        assert row["content"].startswith(ENC_PREFIX)
        assert "SKU-900" not in row["content"]

    turns = await repo.get_recent_chat_messages(tenant.id, sess.id, limit=6, encryption_key=key)
    assert len(turns) == 2
    assert turns[0].content == "Do you sell Bolt SKU-900?"
    assert turns[1].content == "Yes, Bolt SKU-900 is $49.99."

    # Force expiration and verify purge removes session + cascaded messages
    repo.chat_sessions[(tenant.id, "vis_1")]["expires_at"] = datetime.now(timezone.utc) - timedelta(minutes=1)
    purged = await repo.purge_expired_sessions()
    assert purged == 1
    assert len(repo.chat_messages) == 0

    # Asking for same external_session_id after expiry starts a clean new session
    new_sess = await repo.get_or_create_chat_session(tenant.id, "vis_1", ttl_hours=24)
    assert new_sess.id != sess.id
