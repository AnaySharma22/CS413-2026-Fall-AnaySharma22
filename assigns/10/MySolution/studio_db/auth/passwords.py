"""Password policy, NFC normalization, and Argon2id hashing."""

from __future__ import annotations

import re
import unicodedata

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from ..config import (
    ARGON2_HASH_LEN,
    ARGON2_MEMORY_COST_KIB,
    ARGON2_PARALLELISM,
    ARGON2_SALT_LEN,
    ARGON2_TIME_COST,
    PASSWORD_BLOCKLIST,
    PASSWORD_MAX,
    PASSWORD_MIN,
)
from ..errors import invalid_request

_hasher = PasswordHasher(
    time_cost=ARGON2_TIME_COST,
    memory_cost=ARGON2_MEMORY_COST_KIB,
    parallelism=ARGON2_PARALLELISM,
    hash_len=ARGON2_HASH_LEN,
    salt_len=ARGON2_SALT_LEN,
    type=__import__("argon2").Type.ID,
)


def normalize_password(password: str) -> str:
    if not isinstance(password, str):
        raise invalid_request("password must be a string")
    return unicodedata.normalize("NFC", password)


def validate_password(password: str) -> str:
    password = normalize_password(password)
    length = len(password)  # Unicode code points
    if length < PASSWORD_MIN:
        raise invalid_request(f"password must be at least {PASSWORD_MIN} characters")
    if length > PASSWORD_MAX:
        raise invalid_request(f"password must be at most {PASSWORD_MAX} characters")
    # Reject control characters other than ordinary space/tab/newline? Brief says
    # printable + Unicode + spaces. Reject C0 controls except space.
    if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in password):
        raise invalid_request("password contains unsupported control characters")
    lowered = password.casefold()
    if lowered in PASSWORD_BLOCKLIST or password in PASSWORD_BLOCKLIST:
        raise invalid_request(
            "password is too common or context-specific; choose a longer unique phrase"
        )
    return password


def hash_password(password: str) -> str:
    return _hasher.hash(validate_password(password))


def verifiable(password) -> bool:
    """True when a sign-in candidate is small enough to hand to Argon2.

    Oversized candidates are rejected before any hashing work so a large body
    cannot be used to burn CPU; the caller still returns the generic failure.
    """
    return isinstance(password, str) and len(normalize_password(password)) <= PASSWORD_MAX


def verify_password(password: str, verifier: str) -> tuple[bool, str | None]:
    """Return (ok, upgraded_verifier_or_None). Fail closed on malformed hashes."""
    try:
        password = normalize_password(password)
        ok = _hasher.verify(verifier, password)
    except (VerifyMismatchError, VerificationError):
        return False, None
    except (InvalidHashError, ValueError, TypeError):
        return False, None
    if not ok:
        return False, None
    upgraded = None
    try:
        if _hasher.check_needs_rehash(verifier):
            upgraded = _hasher.hash(password)
    except Exception:
        upgraded = None
    return True, upgraded


USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$")


def normalize_username(username: str) -> tuple[str, str]:
    """Return (display, normalized). Raises invalid_request on bad shape."""
    if not isinstance(username, str):
        raise invalid_request("username must be a string")
    display = username.strip()
    if not USERNAME_RE.fullmatch(display):
        raise invalid_request(
            "username must be 3–32 ASCII letters, digits, underscores, or hyphens, "
            "starting with a letter or digit"
        )
    return display, display.casefold()
