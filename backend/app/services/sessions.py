"""Signed-in devices: list them, sign one out, sign out the others (Week 14, D-078).

Every sign-in token carries a session ID ("jti"); a `user_sessions` row records where it
was issued (address, browser) and when it was last used. A token works only while its
session is live:

- not ended (signed out here, from another device, or by an admin);
- not expired (JWT_EXPIRE_MINUTES, 12 hours by default);
- issued under the person's current token_version (a password change, reset, change of
  email, deactivation or "sign out everywhere" ends every session at once).

Tokens issued before Week 14 have no row; the first time one is used, a row is made for
it ("Unknown device"), so it can be listed and ended like the others.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.models import User, UserSession
from app.domain.audit import AuditAction
from app.domain.errors import NotFound
from app.domain.principal import Principal

TOUCH_EVERY = timedelta(seconds=60)  # how often last_seen_at is written
KEEP_ENDED = timedelta(days=30)  # ended or expired rows are pruned after this

# Reasons stored in ended_reason (shown to admins on the Team page).
SIGNED_OUT = "signed_out"
ENDED_BY_YOU = "ended_by_you"
ENDED_BY_ADMIN = "ended_by_admin"
EVERYWHERE = "signed_out_everywhere"
ACCOUNT_DELETED = "account_deleted"


# ------------------------------------------------------------------ devices

_BROWSERS = (  # order matters: Edge and Opera say "Chrome" too, Chrome says "Safari"
    ("Edg/", "Edge"),
    ("EdgA/", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser/", "Samsung Internet"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)
_SYSTEMS = (
    (re.compile(r"Android"), "Android"),
    (re.compile(r"iPhone|iPod"), "iPhone"),
    (re.compile(r"iPad"), "iPad"),
    (re.compile(r"CrOS"), "ChromeOS"),
    (re.compile(r"Windows"), "Windows"),
    (re.compile(r"Mac OS X|Macintosh"), "Mac"),
    (re.compile(r"Linux"), "Linux"),
)


_SCRIPTS = ("python-", "python/", "curl/", "httpx", "okhttp", "wget/", "lead-desk-smoke")


def device_label(user_agent: str | None) -> str:
    """'Chrome on Windows', 'Safari on iPhone'; 'Unknown device' when there is nothing to go by."""
    ua = user_agent or ""
    browser = next((name for marker, name in _BROWSERS if marker in ua), "")
    system = next((name for pattern, name in _SYSTEMS if pattern.search(ua)), "")
    if not browser and not system:
        if ua.lower().startswith(_SCRIPTS):
            return "A script or app"
        return "Unknown device"
    if browser and system:
        return f"{browser} on {system}"
    return browser or f"A browser on {system}"


@dataclass(frozen=True)
class SessionView:
    session_id: str
    device: str
    ip: str | None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool


def _live(user: User, now: datetime):  # noqa: ANN202 - a SQLAlchemy condition
    return (
        (UserSession.user_id == user.user_id)
        & UserSession.ended_at.is_(None)
        & (UserSession.expires_at > now)
        & (UserSession.token_version == user.token_version)
    )


class SessionService:
    def __init__(self, session: Session, ip: str | None = None, user_agent: str | None = None) -> None:
        self._s = session
        self._ip = ip
        self._ua = (user_agent or "")[:300] or None

    # ------------------------------------------------------------ the token's side

    def start(self, user: User, session_id: str, expires_at: datetime) -> UserSession:
        now = utcnow()
        row = UserSession(
            session_id=session_id,
            user_id=user.user_id,
            business_id=user.business_id,
            token_version=user.token_version,
            created_at=now,
            last_seen_at=now,
            expires_at=expires_at,
            ip=self._ip,
            user_agent=self._ua,
        )
        self._s.add(row)
        self._s.flush()
        return row

    def check(self, user: User, session_id: str, version: int, expires_at: datetime | None) -> bool:
        """True when this session may be used; records that it was (at most once a minute)."""
        now = utcnow()
        row = self._s.get(UserSession, session_id)
        if row is None:  # a token from before Week 14: adopt it
            row = UserSession(
                session_id=session_id,
                user_id=user.user_id,
                business_id=user.business_id,
                token_version=version,
                created_at=now,
                last_seen_at=now,
                expires_at=expires_at or now + timedelta(hours=12),
                ip=self._ip,
                user_agent=self._ua,
            )
            self._s.add(row)
            self._s.commit()
            return True
        if row.user_id != user.user_id or row.ended_at is not None or row.expires_at <= now:
            return False
        if row.token_version != user.token_version:
            return False
        if now - row.last_seen_at >= TOUCH_EVERY:
            row.last_seen_at = now
            if self._ip:
                row.ip = self._ip
            self._s.commit()
        return True

    # ------------------------------------------------------------ the person's side

    def live(self, user: User, current: str | None = None) -> list[SessionView]:
        rows = self._s.scalars(
            select(UserSession).where(_live(user, utcnow())).order_by(UserSession.last_seen_at.desc())
        ).all()
        views = [
            SessionView(
                r.session_id,
                device_label(r.user_agent),
                r.ip,
                r.created_at,
                r.last_seen_at,
                r.expires_at,
                r.session_id == current,
            )
            for r in rows
        ]
        return sorted(views, key=lambda v: not v.current)  # this device first

    def end(self, user: User, session_id: str, reason: str) -> UserSession:
        row = self._s.get(UserSession, session_id)
        if row is None or row.user_id != user.user_id or row.ended_at is not None:
            raise NotFound("That device is not signed in")
        row.ended_at = utcnow()
        row.ended_reason = reason
        self._s.flush()
        return row

    def end_all(self, user: User, reason: str, *, keep: str | None = None) -> int:
        """End every live session of this person (except `keep`). Returns how many."""
        condition = _live(user, utcnow())
        if keep:
            condition = condition & (UserSession.session_id != keep)
        result = self._s.execute(
            update(UserSession).where(condition).values(ended_at=utcnow(), ended_reason=reason)
        )
        self._s.flush()
        return result.rowcount or 0

    # ------------------------------------------------------------ audited actions

    def end_own(self, me: Principal, user: User, session_id: str, current: str | None) -> bool:
        """Sign out one of your devices. True if it was this one."""
        row = self.end(user, session_id, SIGNED_OUT if session_id == current else ENDED_BY_YOU)
        self._audit(me, AuditAction.SESSION_ENDED, user, device=device_label(row.user_agent))
        return session_id == current

    def end_others(self, me: Principal, user: User, current: str | None) -> int:
        n = self.end_all(user, ENDED_BY_YOU, keep=current)
        self._audit(me, AuditAction.OTHER_SESSIONS_ENDED, user, count=str(n))
        return n

    def end_by_admin(self, admin: Principal, user: User, session_id: str) -> None:
        row = self.end(user, session_id, ENDED_BY_ADMIN)
        self._audit(admin, AuditAction.SESSION_ENDED_BY_ADMIN, user, device=device_label(row.user_agent))

    def end_all_by_admin(self, admin: Principal, user: User) -> int:
        n = self.end_all(user, ENDED_BY_ADMIN)
        user.token_version += 1  # also any token not seen since Week 14
        self._audit(admin, AuditAction.SESSIONS_ENDED_BY_ADMIN, user, count=str(n))
        return n

    def _audit(self, me: Principal, action: AuditAction, user: User, **detail: str) -> None:
        from app.services.audit import AuditService

        AuditService(self._s, me, self._ip).record(
            action, target_type="user", target_id=user.user_id, email=user.email, **detail
        )


def prune(session: Session, now: datetime | None = None) -> int:
    """Forget sessions that ended or expired more than 30 days ago."""
    from sqlalchemy import delete, or_

    cutoff = (now or utcnow()) - KEEP_ENDED
    result = session.execute(
        delete(UserSession).where(or_(UserSession.expires_at < cutoff, UserSession.ended_at < cutoff))
    )
    return result.rowcount or 0
