"""Hashing of passwords and random tokens.

Two different hashes, on purpose. People choose guessable passwords, so those get Argon2id,
which is deliberately slow. API keys and session tokens are 256 random bits, which cannot be
guessed at any speed, so a single SHA-256 is safe and lets us look them up by index.
"""

import hashlib
import secrets

from anyio import to_thread
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

API_KEY_PREFIX = "mcps_"
SESSION_TOKEN_PREFIX = "mcpsess_"  # noqa: S105  # a label, not a secret
DISPLAY_PREFIX_LENGTH = len(API_KEY_PREFIX) + 6

_hasher = PasswordHasher()
# Verified when the account does not exist, so response time does not reveal which emails do.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(32))


async def hash_password(password: str) -> str:
    # Argon2 takes tens of milliseconds of CPU; a thread keeps the event loop free.
    return await to_thread.run_sync(_hasher.hash, password)


async def verify_password(password_hash: str | None, password: str) -> bool:
    """Check a password. Pass None for an unknown account to take the same time and fail."""
    return await to_thread.run_sync(_verify, password_hash, password)


def _verify(password_hash: str | None, password: str) -> bool:
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


def generate_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
