"""Device tokens: generated here, stored only as hashes."""

from __future__ import annotations

import hashlib
import hmac
import secrets


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    # Tokens are long random strings, so a plain SHA-256 is enough: there is
    # nothing to brute-force. What matters is that a copy of the database
    # does not contain usable tokens.
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def tokens_match(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), str(stored_hash))
