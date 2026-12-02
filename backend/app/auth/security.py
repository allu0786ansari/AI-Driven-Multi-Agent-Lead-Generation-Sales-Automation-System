"""Password hashing (bcrypt) and JWT creation/validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import bcrypt
import jwt

from app.config import get_settings
from app.db.base import utcnow

# bcrypt only uses the first 72 bytes; reject longer passwords instead of truncating silently.
MAX_PASSWORD_BYTES = 72
MIN_PASSWORD_LENGTH = 8


class PasswordPolicyError(ValueError):
    pass


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise PasswordPolicyError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")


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


def create_access_token(user_id: str, version: int = 0, expires_minutes: int | None = None) -> str:
    settings = get_settings()
    now = utcnow()
    minutes = expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes
    claims = {"sub": user_id, "ver": version, "iat": now, "exp": now + timedelta(minutes=minutes)}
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
    return TokenClaims(str(claims["sub"]), version)
