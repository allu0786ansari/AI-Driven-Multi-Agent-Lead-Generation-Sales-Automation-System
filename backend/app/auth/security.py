"""Password hashing (bcrypt) and JWT creation/validation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import bcrypt
import jwt

from app.config import get_settings
from app.db.base import utcnow

# bcrypt only uses the first 72 bytes; reject longer passwords instead of truncating silently.
MAX_PASSWORD_BYTES = 72
MIN_PASSWORD_LENGTH = 8


class PasswordPolicyError(ValueError):
    pass


@lru_cache(maxsize=1)
def _common_passwords() -> frozenset[str]:
    path = Path(__file__).with_name("common_passwords.txt")
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def validate_password(password: str, email: str | None = None) -> None:
    """Length, and not one of ~47,000 common or breached passwords or the person's own email (Week 11)."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise PasswordPolicyError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")
    lowered = password.strip().lower()
    if lowered in _common_passwords():
        raise PasswordPolicyError(
            "That password is one of the most common ones and easy to guess. "
            "Choose another: a few unrelated words work well."
        )
    if email and lowered in (email.lower(), email.lower().split("@")[0]):
        raise PasswordPolicyError("Choose a password that is not your email address")


def hash_password(password: str) -> str:
    validate_password(password)
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False


@dataclass(frozen=True)
class TokenClaims:
    subject: str  # user_id
    version: int  # must equal users.token_version, or the token has been revoked
    token_id: str | None = None  # "jti": signing out revokes this one token (Week 11)
    expires_at: datetime | None = None


def create_access_token(user_id: str, version: int = 0, expires_minutes: int | None = None) -> str:
    settings = get_settings()
    now = utcnow()
    minutes = expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes
    claims = {
        "sub": user_id,
        "ver": version,
        "jti": uuid.uuid4().hex,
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
