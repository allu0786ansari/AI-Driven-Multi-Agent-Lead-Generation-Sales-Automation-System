"""Your profile, your data, deleting an account; the business's data as a ZIP (Week 14).

- Profile (D-076): name, phone, job title and theme, changed by the person; audited.
- Your data (D-077): everything held about you as one JSON file (DPDP right of access).
- Deleting an account (D-077): by the person (password + typing DELETE) or by an admin.
  The row stays, anonymised, so the leads, credits and audit entries it is part of still add
  up: name "Deleted user", the email replaced, phone, job title, password, sessions, alert
  settings, phones for notifications and pending codes removed; open leads go back to the
  queue; the old address is told. The audit log's earlier entries are a record and are not
  rewritten (they are hash-chained, D-054).
- Business export (D-077): every table that holds the business's data, as CSV files in a
  ZIP, for moving to another system or keeping a copy. Secrets (password hashes, codes,
  push keys) are never included.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import __version__
from app.agents.capture import normalize_phone
from app.auth.security import verify_password
from app.db.base import Base, utcnow
from app.db.enums import Role
from app.db.models import (
    AlertPreference,
    AuditEvent,
    CreditEntry,
    Lead,
    Message,
    PushSubscription,
    SignInAttempt,
    User,
    UserSession,
    UserToken,
)
from app.domain.audit import AuditAction, describe
from app.domain.errors import RuleViolation
from app.domain.principal import Principal
from app.repositories.users import UserRepository
from app.services import sessions as sessions_mod
from app.services.audit import AuditService

THEMES = ("system", "light", "dark")
DELETED_NAME = "Deleted user"
CONFIRM_WORD = "DELETE"
_JOB_TITLE = re.compile(r"^[\w .,&'()/+-]{1,80}$")


def _iso(v: datetime | None) -> str | None:
    return v.astimezone(UTC).isoformat() if v else None


# ------------------------------------------------------------------ profile


class ProfileService:
    def __init__(self, session: Session, ip: str | None = None) -> None:
        self._s = session
        self._ip = ip

    def _user(self, me: Principal) -> User:
        return UserRepository(self._s, me.business_id).get_or_raise(me.user_id)

    def update(
        self,
        me: Principal,
        *,
        name: str | None = None,
        phone: str | None = None,
        job_title: str | None = None,
        theme: str | None = None,
    ) -> User:
        """Change your own details. `""` clears phone or job title; None leaves a field as it is."""
        user = self._user(me)
        changes: dict[str, dict[str, Any]] = {}

        if name is not None:
            new = " ".join(name.split())[:255]
            if not new:
                raise RuleViolation("Enter your name")
            if new != user.name:
                changes["name"] = {"old": user.name, "new": new}
                user.name = new
        if phone is not None:
            new_phone = None
            if phone.strip():
                new_phone = normalize_phone(phone)
                if new_phone is None:
                    raise RuleViolation("Enter a phone number like +91 98765 43210")
            if new_phone != user.phone:
                changes["phone"] = {"old": user.phone, "new": new_phone}
                user.phone = new_phone
        if job_title is not None:
            title = " ".join(job_title.split()) or None
            if title is not None and not _JOB_TITLE.match(title):
                raise RuleViolation("A job title can have letters, digits, spaces and . , & ' ( ) / + -")
            if title != user.job_title:
                changes["job_title"] = {"old": user.job_title, "new": title}
                user.job_title = title
        if theme is not None:
            if theme not in THEMES:
                raise RuleViolation("Theme is system, light or dark")
            if theme != user.theme:
                changes["theme"] = {"old": user.theme, "new": theme}
                user.theme = theme
        if changes:
            AuditService(self._s, me, self._ip).record(
                AuditAction.PROFILE_CHANGED, target_type="user", target_id=user.user_id, changes=changes
            )
        self._s.flush()
        return user

    # -------------------------------------------------------------- your data

    def my_data(self, me: Principal) -> dict[str, Any]:
        """Everything held about you (not the customers' data: that belongs to the business)."""
        user = self._user(me)
        s = self._s
        prefs = s.get(AlertPreference, user.user_id)
        audit = s.scalars(
            select(AuditEvent)
            .where(AuditEvent.business_id == user.business_id, AuditEvent.actor_user_id == user.user_id)
            .order_by(AuditEvent.created_at)
            .limit(20_000)
        ).all()
        about_you = s.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.business_id == user.business_id,
                AuditEvent.target_type == "user",
                AuditEvent.target_id == user.user_id,
                AuditEvent.actor_user_id != user.user_id,
            )
            .order_by(AuditEvent.created_at)
            .limit(5_000)
        ).all()
        sent = s.scalars(
            select(Message)
            .where(Message.business_id == user.business_id, Message.sent_by_user_id == user.user_id)
            .order_by(Message.timestamp)
            .limit(50_000)
        ).all()
        owned = s.scalars(
            select(Lead).where(Lead.business_id == user.business_id, Lead.assigned_user_id == user.user_id)
        ).all()
        credits = s.scalars(
            select(CreditEntry)
            .where(CreditEntry.business_id == user.business_id, CreditEntry.user_id == user.user_id)
            .order_by(CreditEntry.created_at)
        ).all()
        sign_ins = s.scalars(
            select(SignInAttempt).where(SignInAttempt.email == user.email).order_by(SignInAttempt.created_at)
        ).all()
        devices = s.scalars(select(PushSubscription).where(PushSubscription.user_id == user.user_id)).all()
        sess = s.scalars(
            select(UserSession).where(UserSession.user_id == user.user_id).order_by(UserSession.created_at)
        ).all()

        def entry(e: AuditEvent) -> dict[str, Any]:
            return {
                "at": _iso(e.created_at),
                "action": e.action,
                "description": describe(e.action, e.actor, e.detail or {}, None),
                "ip": e.ip,
            }

        data = {
            "about": "Everything Lead desk holds about you, at the moment of download. "
            "Customers' details are the business's records and are not included.",
            "exported_at": _iso(utcnow()),
            "version": __version__,
            "account": {
                "user_id": user.user_id,
                "business": user.business.business_name,
                "email": user.email,
                "email_confirmed_at": _iso(user.email_verified_at),
                "name": user.name,
                "phone": user.phone,
                "job_title": user.job_title,
                "theme": user.theme,
                "role": user.role,
                "created_at": _iso(user.created_at),
                "last_sign_in_at": _iso(user.last_login_at),
                "password_changed_at": _iso(user.password_changed_at),
                "referral_code": user.referral_code,
                "max_open_leads": user.max_open_leads,
            },
            "alert_settings": {
                "email_on": prefs.email_on if prefs else True,
                "telegram_chat_id": prefs.telegram_chat_id if prefs else None,
                "push_on": prefs.push_on if prefs else True,
                "kinds": prefs.kinds if prefs else None,
            },
            "phones_for_notifications": [
                {"label": d.label, "added_at": _iso(d.created_at), "last_ok_at": _iso(d.last_ok_at)}
                for d in devices
            ],
            "sessions": [
                {
                    "device": sessions_mod.device_label(r.user_agent),
                    "ip": r.ip,
                    "signed_in_at": _iso(r.created_at),
                    "last_active_at": _iso(r.last_seen_at),
                    "ended_at": _iso(r.ended_at),
                    "ended_because": r.ended_reason,
                }
                for r in sess
            ],
            "sign_in_attempts": [
                {"at": _iso(a.created_at), "ip": a.ip, "outcome": a.outcome} for a in sign_ins
            ],
            "what_you_did": [entry(e) for e in audit],
            "what_admins_did_to_your_account": [{**entry(e), "by": e.actor} for e in about_you],
            "messages_you_sent": [
                {"at": _iso(m.timestamp), "lead_id": m.lead_id, "channel": m.channel, "text": m.text}
                for m in sent
            ],
            "leads_you_own": [
                {"lead_id": lead.lead_id, "status": lead.status, "since": _iso(lead.assigned_at)}
                for lead in owned
            ],
            "credits": [
                {
                    "at": _iso(c.created_at),
                    "rule": c.rule,
                    "points": c.points,
                    "lead_id": c.lead_id,
                    "reason": c.reason,
                }
                for c in credits
            ],
        }
        AuditService(self._s, me, self._ip).record(
            AuditAction.MY_DATA_EXPORTED, target_type="user", target_id=user.user_id
        )
        return data

    # -------------------------------------------------------- delete account

    def delete_own(self, me: Principal, password: str, confirm: str) -> None:
        user = self._user(me)
        if confirm.strip() != CONFIRM_WORD:
            raise RuleViolation(f"Type {CONFIRM_WORD} to confirm")
        if not verify_password(password, user.password_hash):
            self._s.commit()  # keep the rate-limit count of wrong tries
            raise RuleViolation("Your password is not correct")
        erase_account(self._s, user, me, by_admin=False, ip=self._ip)


def erase_account(session: Session, user: User, actor: Principal, *, by_admin: bool, ip: str | None) -> None:
    """Delete `user`'s account: anonymise the row, end everything tied to it (D-077)."""
    from app.domain.assignment import AssignReason
    from app.mail import outbox, templates
    from app.services.accounts import AccountService
    from app.services.assignment import release_open_leads

    if user.deleted_at is not None:
        raise RuleViolation("That account was already deleted")
    if user.role == Role.ADMIN and user.is_active:
        admins = UserRepository(session, user.business_id).active_admin_count()
        if admins <= 1:
            raise RuleViolation(
                "This is the only admin. Make someone else an admin first, so the business keeps one."
            )
    old_name, old_email = user.name, user.email
    returned = release_open_leads(session, user, actor, AssignReason.OWNER_DELETED) if user.is_active else 0
    if old_email and "@" in old_email:
        outbox.queue(
            session,
            templates.account_deleted(
                business=user.business.business_name,
                name=old_name,
                by_admin=by_admin,
                when=AccountService._when(utcnow()),
            ),
            to=old_email,
            business_id=user.business_id,
        )
    sessions_mod.SessionService(session).end_all(user, sessions_mod.ACCOUNT_DELETED)
    session.execute(delete(AlertPreference).where(AlertPreference.user_id == user.user_id))
    session.execute(delete(PushSubscription).where(PushSubscription.user_id == user.user_id))
    session.execute(delete(UserToken).where(UserToken.user_id == user.user_id))
    session.execute(delete(SignInAttempt).where(SignInAttempt.email == old_email))
    user.name = DELETED_NAME
    user.email = f"deleted-{user.user_id}@deleted.invalid"
    user.password_hash = ""
    user.must_change_password = False
    user.is_active = False
    user.phone = None
    user.job_title = None
    user.referral_code = None
    user.max_open_leads = None
    user.email_verified_at = None
    user.token_version += 1
    user.deleted_at = utcnow()
    AuditService(session, actor, ip).record(
        AuditAction.USER_DELETED if by_admin else AuditAction.ACCOUNT_DELETED,
        target_type="user",
        target_id=user.user_id,
        name=old_name,
        leads_returned_to_queue=returned or None,
    )
    session.flush()


# ------------------------------------------------------------ business export

# Tables in the business export, and columns never written (secrets, internals).
EXPORT_TABLES: dict[str, set[str]] = {
    "leads": set(),
    "messages": {"payload", "idempotency_key"},
    "consent_events": set(),
    "lead_activity": set(),
    "lead_assignments": set(),
    "credit_entries": {"idempotency_key"},
    "products": set(),
    "users": {"password_hash", "token_version"},
    "business_settings": set(),
    "audit_log": set(),
    "notifications": {"idempotency_key"},
    "meta_events": {"payload", "idempotency_key"},
}

README = """Lead desk - all data of {business}
Exported {at} (version {version}).

One CSV file per table, UTF-8 (opens in Excel). Times are UTC (ISO 8601).

  leads.csv              customers and their status, consent and owner
  messages.csv           every message, both ways, on every channel
  consent_events.csv     opt-ins and opt-outs, with the wording shown
  lead_activity.csv      status changes, takeovers, notes on each lead
  lead_assignments.csv   who owned each lead, when
  credit_entries.csv     the credits ledger (docs/credit_policy.md)
  products.csv           the catalog
  users.csv              the team (no passwords)
  business_settings.csv  the settings, as JSON
  audit_log.csv          who changed what; entry_hash links each entry to the one before
  notifications.csv      alerts sent to the team
  meta_events.csv        lead stages reported to Meta

This file contains customers' personal data. Keep it safe and delete it when done.
"""


def _cell(v: Any) -> str:  # noqa: ANN401
    if v is None:
        return ""
    if isinstance(v, datetime):
        return _iso(v) or ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, default=str)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Decimal):
        return str(v)
    return str(v)


def business_export(session: Session, me: Principal, ip: str | None = None) -> tuple[str, bytes]:
    """(file name, ZIP bytes) with every table of `me`'s business. Audited."""
    tables = {t.name: t for t in Base.metadata.sorted_tables}
    buf = io.BytesIO()
    counts: dict[str, int] = {}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, skip in EXPORT_TABLES.items():
            table = tables[name]
            cols = [c for c in table.columns if c.name not in skip]
            rows = session.execute(select(*cols).where(table.c.business_id == me.business_id)).all()
            out = io.StringIO()
            out.write("﻿")
            w = csv.writer(out)
            w.writerow([c.name for c in cols])
            for row in rows:
                w.writerow([_cell(v) for v in row])
            z.writestr(f"{name}.csv", out.getvalue())
            counts[name] = len(rows)
        business = session.scalar(select(User).where(User.user_id == me.user_id)).business.business_name  # type: ignore[union-attr]
        z.writestr(
            "README.txt",
            README.format(business=business, at=_iso(utcnow()), version=__version__),
        )
    AuditService(session, me, ip).record(
        AuditAction.BUSINESS_EXPORTED, target_type="business", target_id=me.business_id,
        rows=sum(counts.values()),
    )  # fmt: skip
    stamp = utcnow().strftime("%Y-%m-%d")
    return f"lead-desk-export-{stamp}.zip", buf.getvalue()
