"""Password hashing with Argon2id."""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# PasswordHasher defaults to Argon2id with the argon2-cffi recommended
# parameters (memory-hard, salted per password).
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Return a salted Argon2id hash. The plaintext is never stored."""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Constant-time verification. Returns False for missing/invalid hashes."""
    if not password_hash:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
