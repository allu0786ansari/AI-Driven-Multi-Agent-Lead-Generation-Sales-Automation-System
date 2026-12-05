"""Signing in, tokens and changing your own password."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache

import jwt
from sqlalchemy.orm import Session

from app.auth.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    needs_rehash,
    rehash,
    validate_password,
    verify_password,
)
from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import SignInOutcome
from app.db.models import RevokedToken, User, UserSession
from app.domain.audit import AuditAction
from app.domain.errors import AuthenticationFailed, RuleViolation, TooManyAttempts
from app.domain.principal import Principal
from app.domain.sign_in import POLICY, minutes_text
from app.repositories.users import UserRepository
from app.services import sessions
from app.services.audit import AuditService
from app.services.sessions import SessionService
from app.services.sign_in_guard import SignInGuard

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
    def __init__(self, session: Session, ip: str | None = None, user_agent: str | None = None) -> None:
        self._session = session
        self._ip = ip
        self._ua = user_agent

    @property
    def sessions(self) -> SessionService:
        return SessionService(self._session, self._ip, self._ua)

    # ------------------------------------------------------------------ tokens

    def issue_token(self, user: User) -> SignedIn:
        """A new token, and a new session for this device (Week 14, D-078)."""
        minutes = get_settings().jwt_expire_minutes
        session_id = uuid.uuid4().hex
        token = create_access_token(
            user.user_id, version=user.token_version, expires_minutes=minutes, token_id=session_id
        )
        self.sessions.start(user, session_id, utcnow() + timedelta(minutes=minutes))
        return SignedIn(user, token, minutes * 60)

    @staticmethod
    def session_id_of(token: str) -> str | None:
        """The session ID in a token ("jti"), or None if the token can't be read."""
        try:
            return decode_access_token(token).token_id
        except jwt.PyJWTError:
            return None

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
        if claims.token_id and self._session.get(RevokedToken, claims.token_id) is not None:
            raise AuthenticationFailed(_BAD_TOKEN)  # signed out (Week 11)
        user = self._session.get(User, claims.subject)
        if (
            user is None
            or not user.is_active
            or user.deleted_at is not None
            or not user.business.is_active
            or claims.version != user.token_version
        ):
            raise AuthenticationFailed(_BAD_TOKEN)
        if claims.token_id and not self.sessions.check(
            user, claims.token_id, claims.version, claims.expires_at
        ):
            raise AuthenticationFailed(_BAD_TOKEN)  # Week 14: this device was signed out
        return user

    def principal_from_token(self, token: str) -> Principal:
        return principal_of(self.user_from_token(token))

    def sign_out(self, token: str) -> None:
        """This token stops working at once (the others of the same person keep working)."""
        try:
            claims = decode_access_token(token)
        except jwt.PyJWTError:
            return
        if claims.token_id and self._session.get(RevokedToken, claims.token_id) is None:
            expires = claims.expires_at or utcnow()
            self._session.add(RevokedToken(jti=claims.token_id, user_id=claims.subject, expires_at=expires))
            row = self._session.get(UserSession, claims.token_id)
            if row is not None and row.ended_at is None:
                row.ended_at = utcnow()
                row.ended_reason = sessions.SIGNED_OUT
            self._session.flush()

    def sign_out_everywhere(self, user: User) -> None:
        """Every token of this person stops working, on every device (a lost phone)."""
        self.sessions.end_all(user, sessions.EVERYWHERE)
        user.token_version += 1
        AuditService(self._session, principal_of(user), self._ip).record(
            AuditAction.SIGNED_OUT_EVERYWHERE, target_type="user", target_id=user.user_id
        )
        self._session.flush()

    def prune_revoked(self) -> int:
        """Forget signed-out tokens that have expired anyway."""
        from sqlalchemy import delete

        return (
            self._session.execute(delete(RevokedToken).where(RevokedToken.expires_at < utcnow())).rowcount
            or 0
        )

    # ----------------------------------------------------------------- sign in

    def sign_in(self, email: str, password: str) -> SignedIn:
        """Check the password, unless repeated failures locked this email or address (D-052)."""
        guard = SignInGuard(self._session)
        ip = self._ip or ""
        now = utcnow()
        lock = guard.state(email, ip, now)
        if lock.locked_until is not None:
            guard.record(email, ip, SignInOutcome.REFUSED, now)
            self._session.commit()
            wait = minutes_text(lock.locked_until, now)
            raise TooManyAttempts(
                f"Too many failed sign-ins. Try again in {wait}, or ask an admin to unlock your account.",
                int((lock.locked_until - now).total_seconds()),
            )

        user = UserRepository.find_for_login(self._session, email)
        if user is None or not user.is_active or not user.business.is_active:
            # Still run a hash check so the response time does not reveal whether the email exists.
            verify_password(password, _dummy_hash())
            if user is not None:
                self._audit(user, AuditAction.LOGIN_FAILED, reason="deactivated")
            return self._fail(guard, email, ip, user)
        if not verify_password(password, user.password_hash):
            self._audit(user, AuditAction.LOGIN_FAILED, reason="wrong password")
            return self._fail(guard, email, ip, user)
        guard.record(email, ip, SignInOutcome.SUCCESS, now)
        user.last_login_at = now
        if needs_rehash(user.password_hash):  # Week 13: move a pre-v2 hash to the new scheme
            user.password_hash = rehash(password)
        self._audit(user, AuditAction.LOGIN)
        return self.issue_token(user)

    def _fail(self, guard: SignInGuard, email: str, ip: str, user: User | None) -> SignedIn:
        guard.record(email, ip, SignInOutcome.FAILURE)
        after = guard.state(email)
        if user is not None and POLICY.starts_lock(after.failures_in_a_row):
            self._audit(
                user,
                AuditAction.LOGIN_LOCKED,
                failures=str(after.failures_in_a_row),
                until=after.locked_until.isoformat() if after.locked_until else "",
            )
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
        validate_password(new, user.email, name=user.name, business=user.business.business_name)
        user.password_hash = hash_password(new)
        user.must_change_password = False
        user.password_changed_at = utcnow()
        user.token_version += 1
        AuditService(self._session, principal, self._ip).record(
            AuditAction.PASSWORD_CHANGED, target_type="user", target_id=user.user_id
        )
        from app.services.accounts import AccountService  # Week 13: tell them by email

        AccountService(self._session, self._ip).notify_password_changed(user, "You changed it in Lead desk")
        return self.issue_token(user)
