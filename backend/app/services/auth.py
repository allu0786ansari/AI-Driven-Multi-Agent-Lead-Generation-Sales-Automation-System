"""Signing in, tokens and changing your own password."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import jwt
from sqlalchemy.orm import Session

from app.auth.security import create_access_token, decode_access_token, hash_password, verify_password
from app.config import get_settings
from app.db.base import utcnow
from app.db.models import User
from app.domain.audit import AuditAction
from app.domain.errors import AuthenticationFailed, RuleViolation
from app.domain.principal import Principal
from app.repositories.users import UserRepository
from app.services.audit import AuditService

_BAD_LOGIN = "Incorrect email or password"
_BAD_TOKEN = "Invalid or expired token"


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return hash_password("timing-equalizer-not-a-real-password")


@dataclass(frozen=True)
class SignedIn:
    user: User
    access_token: str
    expires_in: int  # seconds


def principal_of(user: User) -> Principal:
    return Principal.for_user(
        user_id=user.user_id, business_id=user.business_id, email=user.email, role=user.role, name=user.name
    )


class AuthService:
    def __init__(self, session: Session, ip: str | None = None) -> None:
        self._session = session
        self._ip = ip

    # ------------------------------------------------------------------ tokens

    def issue_token(self, user: User) -> SignedIn:
        minutes = get_settings().jwt_expire_minutes
        token = create_access_token(user.user_id, version=user.token_version, expires_minutes=minutes)
        return SignedIn(user, token, minutes * 60)

    def user_from_token(self, token: str) -> User:
        """The signed-in person, or AuthenticationFailed.

        A token stops working when the person is deactivated, their business is
        switched off, or their token_version has moved on (password changed or
        reset, deactivated and reactivated).
        """
        try:
            claims = decode_access_token(token)
        except jwt.PyJWTError:
            raise AuthenticationFailed(_BAD_TOKEN) from None
        user = self._session.get(User, claims.subject)
        if (
            user is None
            or not user.is_active
            or not user.business.is_active
            or claims.version != user.token_version
        ):
            raise AuthenticationFailed(_BAD_TOKEN)
        return user

    def principal_from_token(self, token: str) -> Principal:
        return principal_of(self.user_from_token(token))

    # ----------------------------------------------------------------- sign in

    def sign_in(self, email: str, password: str) -> SignedIn:
        user = UserRepository.find_for_login(self._session, email)
        if user is None or not user.is_active or not user.business.is_active:
            # Still run a hash check so the response time does not reveal whether the email exists.
            verify_password(password, _dummy_hash())
            if user is not None:
                self._audit(user, AuditAction.LOGIN_FAILED, reason="deactivated")
            return self._fail()
        if not verify_password(password, user.password_hash):
            self._audit(user, AuditAction.LOGIN_FAILED, reason="wrong password")
            return self._fail()
        user.last_login_at = utcnow()
        self._audit(user, AuditAction.LOGIN)
        return self.issue_token(user)

    def _fail(self) -> SignedIn:
        self._session.commit()  # keep the failed-login record even though the request fails
        raise AuthenticationFailed(_BAD_LOGIN)

    def _audit(self, user: User, action: AuditAction, **detail: str) -> None:
        AuditService(self._session, principal_of(user), self._ip).record(
            action, target_type="user", target_id=user.user_id, **detail
        )

    # --------------------------------------------------------- own password

    def change_password(self, principal: Principal, current: str, new: str) -> SignedIn:
        """Change your own password. Signs you out everywhere else; returns a fresh token for here."""
        user = UserRepository(self._session, principal.business_id).get_or_raise(principal.user_id)
        if not verify_password(current, user.password_hash):
            raise RuleViolation("Your current password is not correct")
        if current == new:
            raise RuleViolation("Choose a password different from the current one")
        user.password_hash = hash_password(new)  # raises PasswordPolicyError if too short/long
        user.must_change_password = False
        user.token_version += 1
        AuditService(self._session, principal, self._ip).record(
            AuditAction.PASSWORD_CHANGED, target_type="user", target_id=user.user_id
        )
        return self.issue_token(user)
