"""API key generation, parsing and hashing.

Keys are high-entropy random tokens, so a plain SHA-256 digest is sufficient
for storage (there is no low-entropy password to brute force). Only the hash
and a short public prefix are persisted; the plaintext is returned once.

Format: ``aig_live_<public_prefix>_<secret>``
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass

KEY_PREFIX = "aig_live"
PUBLIC_PREFIX_LENGTH = 12  # 12 hex characters
SECRET_BYTES = 32


@dataclass(frozen=True)
class GeneratedApiKey:
    """Result of generating a key. ``plaintext`` must never be persisted."""

    plaintext: str
    prefix: str
    key_hash: str


def hash_api_key(api_key: str) -> str:
    """Return the hex SHA-256 digest of a full API key."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def generate_api_key() -> GeneratedApiKey:
    """Generate a new API key with a public prefix and storage hash."""
    public_prefix = secrets.token_hex(PUBLIC_PREFIX_LENGTH // 2)
    secret = secrets.token_urlsafe(SECRET_BYTES)
    plaintext = f"{KEY_PREFIX}_{public_prefix}_{secret}"
    return GeneratedApiKey(
        plaintext=plaintext,
        prefix=public_prefix,
        key_hash=hash_api_key(plaintext),
    )


def parse_api_key(raw_key: str) -> tuple[str, str] | None:
    """Split a key into ``(public_prefix, secret)``.

    Returns None for malformed keys. The public prefix has a fixed length and
    the secret may itself contain ``_``, so parsing is length-based rather
    than delimiter-based.
    """
    marker = f"{KEY_PREFIX}_"
    if not raw_key.startswith(marker):
        return None

    remainder = raw_key[len(marker) :]
    if (
        len(remainder) <= PUBLIC_PREFIX_LENGTH
        or remainder[PUBLIC_PREFIX_LENGTH] != "_"
    ):
        return None

    public_prefix = remainder[:PUBLIC_PREFIX_LENGTH]
    secret = remainder[PUBLIC_PREFIX_LENGTH + 1 :]
    if not public_prefix or not secret:
        return None

    return public_prefix, secret


def verify_api_key(api_key: str, key_hash: str) -> bool:
    """Constant-time comparison of a presented key against a stored hash."""
    return hmac.compare_digest(hash_api_key(api_key), key_hash)
