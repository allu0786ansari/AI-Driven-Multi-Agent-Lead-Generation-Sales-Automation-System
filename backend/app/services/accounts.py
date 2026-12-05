"""Accounts by email (Week 13, D-072): invitations, "forgot password" codes, admin reset codes,
change of email and name, and the security notices that go with them.

Rules (OWASP Forgot Password and Authentication cheat sheets, NIST SP 800-63B-4):

- Secrets are random (`secrets`), single-use, short-lived, tied to one person and one purpose,
  and stored only as an HMAC (a stolen database doesn't give working codes). A new one of the
  same purpose ends the older ones.
- Invitation links: 256-bit token in the URL fragment (`/invite#...`), so it is never sent to
  the server with the page or leaked in a Referer header; valid INVITE_VALID_HOURS (72).
- Reset codes: 6 digits, valid RESET_CODE_MINUTES (15), at most 5 wrong tries, typed together
  with the email on the reset page.
- "Forgot password" answers the same whatever the email, sends in the background (same
  timing), is limited per address and per email, and never locks the account.
- After a reset: every session ends, any sign-in lockout is cleared, the person is told by
  email, and they sign in normally (no automatic sign-in).
- Changing your email needs your current password and a code from both the old and the new
  address (no second factor yet); the old address is told afterwards.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.security import hash_password, validate_password, verify_password
from app.config import get_settings
from app.db.base import utcnow
from app.db.models import RateLimitHit, User, UserToken
from app.domain.audit import AuditAction
from app.domain.email import EmailProblem, validate_email
from app.domain.errors import Conflict, DomainError, RuleViolation, TooManyAttempts
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.mail import outbox, templates
from app.repositories.users import UserRepository
from app.services.audit import AuditService
from app.services.sign_in_guard import SignInGuard

INVITE = "invite"
RESET = "reset"
EMAIL_NEW = "email_new"  # code sent to the address being added
EMAIL_OLD = "email_old"  # code sent to the address in use now
VERIFY = "verify"  # proves an address that was never confirmed (accounts made before Week 13)
MAX_CODE_TRIES = 5

# (limit, window) per key kind
LIMITS = {
    "forgot:ip": (10, timedelta(hours=1)),
    "forgot:email": (5, timedelta(hours=1)),  # over it: same answer, no email
    "code:ip": (20, timedelta(minutes=15)),
    "invite:ip": (30, timedelta(minutes=15)),
    "send:user": (10, timedelta(hours=1)),  # invitations / reset codes an admin sends one person
    "email_change:user": (5, timedelta(hours=1)),
    "check:ip": (300, timedelta(minutes=15)),  # the live password check while typing
    "export:user": (5, timedelta(hours=1)),  # Week 14: your data / the business's data
    "delete:user": (5, timedelta(hours=1)),  # Week 14: wrong passwords when deleting your account
    "client:ip": (120, timedelta(minutes=1)),  # Week 14: browser error and speed reports
}

GENERIC_FORGOT = (
    "If an account uses that email, we've sent it a 6-digit code. It works for {minutes} minutes. "
    "Check your spam folder if it doesn't arrive."
)
BAD_CODE = "That code is wrong or has expired. Check the email, or ask for a new code."
DEAD_LINK = "This invitation link has expired or was already used. Ask your admin to send a new one."


class LinkGone(DomainError):
    """An invitation link that no longer works (410)."""

    status_code = 410


# ------------------------------------------------------------------ secrets and limits


def _hmac_key() -> bytes:
    return hashlib.sha256(b"lead-desk user tokens|" + get_settings().jwt_secret.encode()).digest()


def secret_hash(secret: str) -> str:
    return hmac.new(_hmac_key(), secret.encode(), hashlib.sha256).hexdigest()


def new_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


def new_link_secret() -> str:
    return secrets.token_urlsafe(32)


def clean_code(code: str) -> str:
    """Accepts "482 913", "482-913" and pasted spaces."""
    return "".join(ch for ch in code if ch.isdigit())


class RateLimiter:
    """Counts requests per key in a sliding window (rows in rate_limit_hits)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def hit(self, kind: str, who: str, now: datetime | None = None) -> int:
        """Count one request; return 0 if allowed, else the seconds until it would be."""
        limit, window = LIMITS[kind]
        now = now or utcnow()
        key = f"{kind}:{who}"[:320]
        times = self._session.scalars(
            select(RateLimitHit.at).where(RateLimitHit.key == key, RateLimitHit.at > now - window)
        ).all()
        if len(times) >= limit:
            return max(1, int((min(times) + window - now).total_seconds()))
        self._session.add(RateLimitHit(key=key, at=now))
        return 0

    def check(self, kind: str, who: str, message: str) -> None:
        wait = self.hit(kind, who)
        if wait:
            self._session.commit()
            raise TooManyAttempts(message, wait)


# ------------------------------------------------------------------ the service


@dataclass(frozen=True)
class Invitation:
    user: User
    expires_at: datetime


class AccountService:
    def __init__(self, session: Session, ip: str | None = None) -> None:
        self._session = session
        self._ip = ip or ""
        self._limits = RateLimiter(session)

    # ----------------------------------------------------------- helpers

    def _audit(self, actor: Principal, action: AuditAction, user: User, **detail: object) -> None:
        AuditService(self._session, actor, self._ip).record(
            action, target_type="user", target_id=user.user_id, **detail
        )

    @staticmethod
    def _self(user: User) -> Principal:
        from app.services.auth import principal_of

        return principal_of(user)

    def _issue(
        self,
        user: User,
        purpose: str,
        secret: str,
        ttl: timedelta,
        *,
        by: str | None = None,
        new_email: str = "",
    ) -> UserToken:
        now = utcnow()
        self._session.execute(
            update(UserToken)
            .where(
                UserToken.user_id == user.user_id,
                UserToken.purpose == purpose,
                UserToken.used_at.is_(None),
                UserToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        token = UserToken(
            business_id=user.business_id,
            user_id=user.user_id,
            purpose=purpose,
            secret_hash=secret_hash(secret),
            new_email=new_email or None,
            created_at=now,
            expires_at=now + ttl,
            created_by_user_id=by,
        )
        self._session.add(token)
        self._session.flush()
        return token

    def _live(self, user: User, purpose: str, now: datetime) -> UserToken | None:
        return self._session.scalars(
            select(UserToken)
            .where(
                UserToken.user_id == user.user_id,
                UserToken.purpose == purpose,
                UserToken.used_at.is_(None),
                UserToken.revoked_at.is_(None),
                UserToken.expires_at > now,
            )
            .order_by(UserToken.created_at.desc())
        ).first()

    def _check_code(self, token: UserToken | None, code: str, user: User | None) -> bool:
        """Compare in constant time; count wrong tries and end the code after MAX_CODE_TRIES."""
        if token is None:
            secret_hash(clean_code(code))  # same work either way
            return False
        if hmac.compare_digest(token.secret_hash, secret_hash(clean_code(code))):
            return True
        token.attempts += 1
        if token.attempts >= MAX_CODE_TRIES:
            token.revoked_at = utcnow()
            if user is not None:
                self._audit(
                    self._self(user),
                    AuditAction.RESET_CODE_BLOCKED,
                    user,
                    email=user.email,
                    attempts=token.attempts,
                )
        return False

    @staticmethod
    def _when(now: datetime) -> str:
        from zoneinfo import ZoneInfo

        local = now.astimezone(ZoneInfo(get_settings().business_timezone))
        return local.strftime("%d %b %Y, %H:%M ") + (local.tzname() or "")

    @staticmethod
    def _link(path: str) -> str:
        return get_settings().dashboard_url.rstrip("/") + path

    @staticmethod
    def can_email() -> bool:
        """An email will reach the person: sent by SMTP, or shown in the test mailbox."""
        return outbox.email_live() or outbox.mailbox_enabled()

    def _set_password(self, user: User, password: str) -> None:
        validate_password(
            password,
            user.email,
            name=user.name,
            business=user.business.business_name if user.business else None,
        )
        now = utcnow()
        user.password_hash = hash_password(password)
        user.password_changed_at = now
        user.must_change_password = False
        user.token_version += 1  # every session ends
        SignInGuard(self._session).unlock(user.email)

    def notify_password_changed(self, user: User, how: str) -> None:
        email = templates.password_changed(
            business=user.business.business_name,
            name=user.name,
            how=how,
            when=self._when(utcnow()),
            link=self._link(f"/forgot-password?email={quote(user.email)}"),
        )
        outbox.queue(self._session, email, to=user.email, business_id=user.business_id)

    # ----------------------------------------------------------- invitations (admins)

    def send_invitation(self, admin: Principal, user: User, *, resend: bool = False) -> UserToken:
        admin.require(Permission.TEAM_MANAGE)
        if user.password_hash:
            raise Conflict(f"{user.email} has already chosen a password")
        if not user.is_active:
            raise RuleViolation("Reactivate this person before inviting them")
        self._limits.check("send:user", user.user_id, "Too many emails to this person. Try again later.")
        secret = new_link_secret()
        hours = get_settings().invite_valid_hours
        token = self._issue(user, INVITE, secret, timedelta(hours=hours), by=admin.user_id)
        email = templates.invite(
            business=user.business.business_name,
            inviter=admin.name or admin.email,
            name=user.name,
            link=self._link(f"/invite#{secret}"),
            hours=hours,
        )
        outbox.queue(self._session, email, to=user.email, business_id=user.business_id)
        self._audit(admin, AuditAction.INVITE_SENT, user, email=user.email, resend=resend)
        return token

    def cancel_invitation(self, admin: Principal, user: User) -> None:
        admin.require(Permission.TEAM_MANAGE)
        token = self._live(user, INVITE, utcnow())
        if token is None:
            raise RuleViolation(f"{user.email} has no open invitation")
        token.revoked_at = utcnow()
        self._audit(admin, AuditAction.INVITE_CANCELLED, user, email=user.email)

    def pending_invitation(self, user: User) -> UserToken | None:
        return None if user.password_hash else self._live(user, INVITE, utcnow())

    # ----------------------------------------------------------- invitations (the invited person)

    def _invite_token(self, secret: str) -> UserToken:
        self._limits.check("invite:ip", self._ip, "Too many tries. Wait a few minutes.")
        token = self._session.scalars(
            select(UserToken).where(
                UserToken.secret_hash == secret_hash(secret.strip()), UserToken.purpose == INVITE
            )
        ).first()
        now = utcnow()
        if token is None or token.used_at or token.revoked_at or token.expires_at <= now:
            self._session.commit()
            raise LinkGone(DEAD_LINK)
        return token

    def invitation(self, secret: str) -> Invitation:
        token = self._invite_token(secret)
        user = self._session.get(User, token.user_id)
        if user is None or not user.is_active or user.password_hash:
            self._session.commit()
            raise LinkGone(DEAD_LINK)
        return Invitation(user, token.expires_at)

    def accept_invitation(self, secret: str, password: str) -> User:
        token = self._invite_token(secret)
        user = self._session.get(User, token.user_id)
        if user is None or not user.is_active or user.password_hash:
            self._session.commit()
            raise LinkGone(DEAD_LINK)
        self._set_password(user, password)
        now = utcnow()
        token.used_at = now
        user.email_verified_at = now
        self._audit(self._self(user), AuditAction.INVITE_ACCEPTED, user, email=user.email)
        return user

    # ----------------------------------------------------------- forgot password (signed out)

    def request_reset(self, raw_email: str) -> str:
        """Always the same answer. Sends a code only to an active account under the limits."""
        minutes = get_settings().reset_code_minutes
        answer = GENERIC_FORGOT.format(minutes=minutes)
        try:
            email = validate_email(raw_email)
        except EmailProblem as exc:
            raise RuleViolation(str(exc)) from exc
        self._limits.check("forgot:ip", self._ip, "Too many requests from here. Try again in a while.")
        over = self._limits.hit("forgot:email", email)
        user = UserRepository.find_for_login(self._session, email)
        code = new_code()
        secret_hash(code)  # the same work whether or not the account exists
        if over or user is None or not user.is_active or not user.business.is_active:
            return answer
        self._issue(user, RESET, code, timedelta(minutes=minutes))
        mail = templates.reset_code(
            business=user.business.business_name,
            name=user.name,
            code=code,
            minutes=minutes,
            link=self._link(f"/reset-password?email={quote(email)}"),
        )
        outbox.queue(self._session, mail, to=user.email, business_id=user.business_id)
        self._audit(self._self(user), AuditAction.RESET_REQUESTED, user, email=user.email)
        return answer

    def reset_with_code(self, raw_email: str, code: str, password: str) -> User:
        self._limits.check("code:ip", self._ip, "Too many tries from here. Wait a few minutes.")
        try:
            email = validate_email(raw_email)
        except EmailProblem:
            email = ""
        user = UserRepository.find_for_login(self._session, email) if email else None
        usable = user is not None and user.is_active and user.business.is_active
        token = self._live(user, RESET, utcnow()) if usable and user is not None else None
        if not self._check_code(token, code, user if usable else None):
            self._session.commit()  # keep the wrong try counted
            raise RuleViolation(BAD_CODE)
        if user is None or token is None:  # unreachable: _check_code was False for these
            raise RuleViolation(BAD_CODE)
        self._set_password(user, password)  # PasswordPolicyError if the new one isn't allowed
        now = utcnow()
        token.used_at = now
        user.email_verified_at = now  # the code proved the address
        self._audit(self._self(user), AuditAction.PASSWORD_RESET_BY_CODE, user, email=user.email)
        self.notify_password_changed(user, "It was reset with a code sent to this address")
        return user

    # ----------------------------------------------------------- admin sends a reset code

    def send_reset_code(self, admin: Principal, user: User) -> None:
        admin.require(Permission.TEAM_MANAGE)
        if not user.is_active:
            raise RuleViolation("Reactivate this person first")
        self._limits.check("send:user", user.user_id, "Too many emails to this person. Try again later.")
        minutes = get_settings().reset_code_minutes
        code = new_code()
        self._issue(user, RESET, code, timedelta(minutes=minutes), by=admin.user_id)
        mail = templates.reset_code(
            business=user.business.business_name,
            name=user.name,
            code=code,
            minutes=minutes,
            link=self._link(f"/reset-password?email={quote(user.email)}"),
        )
        outbox.queue(self._session, mail, to=user.email, business_id=user.business_id)
        self._audit(admin, AuditAction.RESET_EMAIL_SENT, user, email=user.email)

    # ----------------------------------------------------------- your own name and email

    def change_name(self, me: Principal, name: str) -> User:
        user = UserRepository(self._session, me.business_id).get_or_raise(me.user_id)
        new = " ".join(name.split())[:255]
        if not new:
            raise RuleViolation("Enter your name")
        if new != user.name:
            self._audit(me, AuditAction.PROFILE_CHANGED, user, old=user.name, new=new)
            user.name = new
        return user

    def request_email_change(self, me: Principal, new_email: str, current_password: str) -> str:
        """Codes go to the new and the current address; both are needed (no second factor yet)."""
        user = UserRepository(self._session, me.business_id).get_or_raise(me.user_id)
        self._limits.check("email_change:user", user.user_id, "Too many requests. Try again later.")
        if not verify_password(current_password, user.password_hash):
            self._session.commit()
            raise RuleViolation("Your current password is not correct")
        try:
            new = validate_email(new_email)
        except EmailProblem as exc:
            raise RuleViolation(str(exc)) from exc
        if new == user.email:
            raise RuleViolation("That is already your email")
        if UserRepository.email_taken(self._session, new):
            raise Conflict(f"{new} already has an account")
        minutes = get_settings().reset_code_minutes
        ttl = timedelta(minutes=minutes)
        code_new, code_old = new_code(), new_code()
        self._issue(user, EMAIL_NEW, code_new, ttl, new_email=new)
        self._issue(user, EMAIL_OLD, code_old, ttl, new_email=new)
        business = user.business.business_name
        outbox.queue(
            self._session,
            templates.email_change_code(business=business, name=user.name, code=code_new, minutes=minutes),
            to=new,
            business_id=user.business_id,
        )
        outbox.queue(
            self._session,
            templates.email_change_code(business=business, name=user.name, code=code_old, minutes=minutes),
            to=user.email,
            business_id=user.business_id,
        )
        self._audit(me, AuditAction.EMAIL_CHANGE_REQUESTED, user, new_email=new)
        return new

    def confirm_email_change(self, me: Principal, code_new: str, code_old: str) -> User:
        user = UserRepository(self._session, me.business_id).get_or_raise(me.user_id)
        self._limits.check("code:ip", self._ip, "Too many tries. Wait a few minutes.")
        now = utcnow()
        t_new, t_old = self._live(user, EMAIL_NEW, now), self._live(user, EMAIL_OLD, now)
        ok_new = self._check_code(t_new, code_new, None)
        ok_old = self._check_code(t_old, code_old, None)
        if not (ok_new and ok_old) or t_new is None or t_old is None or t_new.new_email != t_old.new_email:
            self._session.commit()
            raise RuleViolation(
                "A code is wrong or has expired. Check both emails, or start again."
                if (t_new and t_old)
                else "There is no email change waiting, or its codes expired. Start again."
            )
        new = t_new.new_email or ""
        if UserRepository.email_taken(self._session, new):
            raise Conflict(f"{new} already has an account")
        old = user.email
        t_new.used_at = t_old.used_at = now
        user.email = new
        user.email_verified_at = now
        user.token_version += 1  # other sessions end; this one gets a new token
        self._audit(me, AuditAction.EMAIL_CHANGED, user, old=old, new=new)
        outbox.queue(
            self._session,
            templates.email_changed(
                business=user.business.business_name, name=user.name, old=old, new=new, when=self._when(now)
            ),
            to=old,
            business_id=user.business_id,
        )
        return user

    def send_verification(self, me: Principal) -> None:
        """A code to the address in use, for accounts that never proved it."""
        user = UserRepository(self._session, me.business_id).get_or_raise(me.user_id)
        if user.email_verified_at is not None:
            raise RuleViolation("Your email is already confirmed")
        self._limits.check("email_change:user", user.user_id, "Too many requests. Try again later.")
        minutes = get_settings().reset_code_minutes
        code = new_code()
        self._issue(user, VERIFY, code, timedelta(minutes=minutes))
        outbox.queue(
            self._session,
            templates.verify_code(
                business=user.business.business_name, name=user.name, code=code, minutes=minutes
            ),
            to=user.email,
            business_id=user.business_id,
        )

    def confirm_verification(self, me: Principal, code: str) -> User:
        user = UserRepository(self._session, me.business_id).get_or_raise(me.user_id)
        self._limits.check("code:ip", self._ip, "Too many tries. Wait a few minutes.")
        token = self._live(user, VERIFY, utcnow())
        if not self._check_code(token, code, None) or token is None:
            self._session.commit()
            raise RuleViolation(BAD_CODE)
        token.used_at = user.email_verified_at = utcnow()
        self._audit(me, AuditAction.EMAIL_VERIFIED, user, email=user.email)
        return user

    def pending_email_change(self, user: User) -> str | None:
        token = self._live(user, EMAIL_NEW, utcnow())
        return token.new_email if token else None


def prune(session: Session) -> int:
    """Rate-limit rows older than a day, and tokens finished more than 30 days ago."""
    now = utcnow()
    gone = session.query(RateLimitHit).filter(RateLimitHit.at < now - timedelta(days=1)).delete()
    old = now - timedelta(days=30)
    gone += session.query(UserToken).filter(UserToken.expires_at < old).delete(synchronize_session=False)
    return gone


def counts(session: Session) -> dict[str, int]:
    """For tests and the System page: open invitations and reset codes."""
    now = utcnow()
    rows = session.execute(
        select(UserToken.purpose, func.count())
        .where(UserToken.used_at.is_(None), UserToken.revoked_at.is_(None), UserToken.expires_at > now)
        .group_by(UserToken.purpose)
    ).all()
    return {p: n for p, n in rows}
