"""Password hashing (bcrypt) and JWT creation/validation."""

from __future__ import annotations

import base64
import hashlib
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import bcrypt
import jwt

from app.config import get_settings
from app.db.base import utcnow

# Password rules (Week 13, D-071; NIST SP 800-63B-4, 2025): with no second factor a new password
# needs at least 15 characters; long passphrases are welcome. Each Unicode character counts as
# one (after NFC normalization). No rules about digits or symbols, no forced changes.
MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128
# Passwords set before Week 13 were hashed with plain bcrypt, which only reads 72 bytes.
MAX_LEGACY_PASSWORD_BYTES = 72
_V2 = "v2:"  # bcrypt over the SHA-256 of the password: any length, nothing truncated


class PasswordPolicyError(ValueError):
    pass


@lru_cache(maxsize=1)
def _common_passwords() -> frozenset[str]:
    path = Path(__file__).with_name("common_passwords.txt")
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def normalize_password(password: str) -> str:
    """NFC, so "é" typed two ways is one password. Nothing is trimmed or changed otherwise."""
    return unicodedata.normalize("NFC", password)


def _squash(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _is_run(text: str) -> bool:
    """One character repeated, or a straight run like 123456... or abcdef... (either way)."""
    t = _squash(text)
    if len(t) < 2:
        return True
    if len(set(t)) == 1:
        return True
    steps = {ord(b) - ord(a) for a, b in zip(t, t[1:], strict=False)}
    return steps <= {1, -9} or steps <= {-1, 9}  # digits wrap: ...7890123...


def password_problems(
    password: str, *, email: str | None = None, name: str | None = None, business: str | None = None
) -> list[str]:
    """Every reason this password can't be used, in plain words (empty: it can).

    The person's own email, name and business name count as "expected" passwords (NIST asks
    for context-specific words in the blocklist), with or without spaces and punctuation.
    """
    pw = normalize_password(password)
    problems: list[str] = []
    if len(pw) < MIN_PASSWORD_LENGTH:
        problems.append(
            f"Use at least {MIN_PASSWORD_LENGTH} characters. A few unrelated words are easy to remember, "
            'like "mango lassi on sunday".'
        )
    if len(pw) > MAX_PASSWORD_LENGTH:
        problems.append(f"Use at most {MAX_PASSWORD_LENGTH} characters.")
    lowered = pw.strip().lower()
    squashed = _squash(pw)
    if lowered in _common_passwords() or squashed in _common_passwords():
        problems.append("That is one of the most common passwords and easy to guess. Choose another.")
    elif _is_run(pw):
        problems.append("A repeated character or a run like 123456 or abcdef is easy to guess.")
    context = []
    if email:
        context += [email, email.split("@")[0]]
    if name:
        context.append(name)
    if business:
        context.append(business)
    for word in context:
        w = _squash(word)
        # Mostly that word ("meenasharma2026!"): what is left after removing it is too short.
        if len(w) >= 4 and w in squashed and len(squashed.replace(w, "")) < 5:
            problems.append("Choose a password that is not your email, your name or the business name.")
            break
    return problems


def validate_password(
    password: str, email: str | None = None, *, name: str | None = None, business: str | None = None
) -> None:
    """Raise PasswordPolicyError with the first problem (see `password_problems`)."""
    problems = password_problems(password, email=email, name=name, business=business)
    if problems:
        raise PasswordPolicyError(problems[0])


def _prehash(password: str) -> bytes:
    digest = hashlib.sha256(normalize_password(password).encode("utf-8")).digest()
    return base64.b64encode(digest)  # 44 ASCII bytes, no NUL: safe for bcrypt


def hash_password(password: str) -> str:
    """bcrypt (cost 12) over SHA-256, so the whole password counts whatever its length."""
    validate_password(password)
    return _V2 + bcrypt.hashpw(_prehash(password), bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Checks new ("v2:") and pre-Week 13 (plain bcrypt) hashes. An empty hash never matches."""
    if not password_hash:
        return False
    try:
        if password_hash.startswith(_V2):
            return bcrypt.checkpw(_prehash(password), password_hash[len(_V2) :].encode("ascii"))
        raw = password.encode("utf-8")
        if len(raw) > MAX_LEGACY_PASSWORD_BYTES:
            return False
        return bcrypt.checkpw(raw, password_hash.encode("ascii"))
    except ValueError:
        return False


def needs_rehash(password_hash: str) -> bool:
    """True for a pre-Week 13 hash: upgraded the next time its owner signs in."""
    return bool(password_hash) and not password_hash.startswith(_V2)


def rehash(password: str) -> str:
    """The v2 hash of a password already accepted at sign-in (no policy check: it is theirs)."""
    return _V2 + bcrypt.hashpw(_prehash(password), bcrypt.gensalt(rounds=12)).decode("ascii")


@dataclass(frozen=True)
class TokenClaims:
    subject: str  # user_id
    version: int  # must equal users.token_version, or the token has been revoked
    token_id: str | None = None  # "jti": signing out revokes this one token (Week 11)
    expires_at: datetime | None = None


def create_access_token(
    user_id: str, version: int = 0, expires_minutes: int | None = None, token_id: str | None = None
) -> str:
    settings = get_settings()
    now = utcnow()
    minutes = expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes
    claims = {
        "sub": user_id,
        "ver": version,
        "jti": token_id or uuid.uuid4().hex,  # Week 14: the session ID (user_sessions)
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> TokenClaims:
    """Raises jwt.PyJWTError if the token is invalid or expired."""
    settings = get_settings()
    claims = jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "exp"]},
    )
    version = claims.get("ver", 0)  # tokens from before Week 7 have no version: treated as 0
    if not isinstance(version, int):
        raise jwt.InvalidTokenError("bad token version")
    expires = datetime.fromtimestamp(claims["exp"], tz=utcnow().tzinfo)
    jti = claims.get("jti")
    return TokenClaims(str(claims["sub"]), version, str(jti) if jti else None, expires)
