"""Shared input validation helpers."""

import re

CLIENT_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def validate_client_id(client_id: str) -> str:
    """Validate client_id to prevent path traversal and invalid collection names."""
    if not isinstance(client_id, str) or not CLIENT_ID_PATTERN.match(client_id):
        raise ValueError(
            "Invalid client_id. Use 1-64 characters containing only letters, numbers, '_' or '-'."
        )
    return client_id
