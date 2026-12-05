"""Queue account emails and deliver them (Week 13, D-070).

- `queue()` writes the email in the caller's transaction: if the request fails, nothing goes.
- `deliver_queued()` runs in the worker after each round. With SMTP_HOST set it sends; failures
  are retried after 1, 5, 15 and 60 minutes, then marked failed (and show on the System page).
  Without SMTP_HOST the email is marked "logged" and kept for the test mailbox.
- Sensitive emails (links and codes) have their body removed once sent, so the database never
  keeps a working code longer than needed. Logged ones are deleted after a day.
"""

from __future__ import annotations

import logging
import smtplib
from collections.abc import Callable
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formataddr, parseaddr

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.base import utcnow
from app.db.models import OutboundEmail
from app.db.session import session_scope
from app.domain.email import ascii_domain
from app.mail.templates import Email

log = logging.getLogger(__name__)

RETRY_MINUTES = (1, 5, 15, 60)  # then failed
REDACTED = "[Removed after sending: it contained a sign-in link or code.]"
KEEP_LOGGED = timedelta(days=1)
KEEP_SENT = timedelta(days=30)

# Tests replace this to capture what would go over SMTP.
SMTP_FACTORY: Callable[[str, int], smtplib.SMTP] = lambda host, port: smtplib.SMTP(host, port, timeout=20)  # noqa: E731


def sender_address(settings: Settings | None = None) -> str:
    s = settings or get_settings()
    return s.email_from or s.alert_email_from or s.smtp_username


def email_live(settings: Settings | None = None) -> bool:
    """Account emails really go out: SMTP_HOST and a From address are set."""
    s = settings or get_settings()
    return bool(s.smtp_host and sender_address(s))


def mailbox_enabled(settings: Settings | None = None) -> bool:
    """The test mailbox: shown when asked for, or by default outside production without email."""
    s = settings or get_settings()
    if s.meta_api_mode == "live":
        return False  # real customers: never show codes to whoever opens a page
    if s.test_mailbox is not None:
        return s.test_mailbox
    # Week 14: on by default only on a developer's PC; staging must ask for it (TEST_MAILBOX=true)
    return s.app_env in ("development", "test") and not email_live(s)


def queue(session: Session, email: Email, *, to: str, business_id: str | None) -> OutboundEmail:
    row = OutboundEmail(
        business_id=business_id,
        to_address=to,
        purpose=email.purpose,
        subject=email.subject,
        body_text=email.text,
        body_html=email.html,
        sensitive=email.sensitive,
    )
    session.add(row)
    session.flush()
    return row


def _envelope_address(address: str) -> str:
    """name@दुकान.भारत -> name@xn--... : every mail server accepts the ASCII form."""
    local, _, domain = address.rpartition("@")
    return f"{local}@{ascii_domain(domain)}"


def _message(row: OutboundEmail, settings: Settings) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = row.subject
    name, addr = parseaddr(sender_address(settings))
    msg["From"] = formataddr((name or "Lead desk", addr))
    msg["To"] = _envelope_address(row.to_address)
    msg["Auto-Submitted"] = "auto-generated"  # RFC 3834: no auto-replies to this
    msg.set_content(row.body_text)
    if row.body_html:
        msg.add_alternative(row.body_html, subtype="html")
    return msg


def _send(row: OutboundEmail, settings: Settings) -> None:
    with SMTP_FACTORY(settings.smtp_host, settings.smtp_port) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(_message(row, settings))


def deliver_queued(limit: int = 50) -> dict[str, int]:
    """Send (or log) what is due. Returns counts: {"sent": n, "logged": n, "retry": n, "failed": n}."""
    settings = get_settings()
    live = email_live(settings)
    counts: dict[str, int] = {}
    with session_scope() as session:
        now = utcnow()
        due = session.scalars(
            select(OutboundEmail)
            .where(OutboundEmail.status == "queued", OutboundEmail.next_attempt_at <= now)
            .order_by(OutboundEmail.created_at)
            .limit(limit)
        ).all()
        for row in due:
            if not live:
                row.status = "logged"
                row.sent_at = now
                if row.sensitive and not mailbox_enabled(settings):
                    row.body_text, row.body_html = REDACTED, ""  # nobody may read it here
                log.info("email %s to %s not sent (no SMTP_HOST): test mailbox", row.purpose, row.to_address)
                counts["logged"] = counts.get("logged", 0) + 1
                continue
            row.attempts += 1
            try:
                _send(row, settings)
            except (OSError, smtplib.SMTPException, ValueError) as exc:
                row.last_error = f"{type(exc).__name__}: {exc}"[:500]
                if row.attempts > len(RETRY_MINUTES):
                    row.status = "failed"
                    log.error("email %s to %s failed: %s", row.purpose, row.to_address, row.last_error)
                    counts["failed"] = counts.get("failed", 0) + 1
                else:
                    row.next_attempt_at = now + timedelta(minutes=RETRY_MINUTES[row.attempts - 1])
                    log.warning("email %s to %s: will retry: %s", row.purpose, row.to_address, row.last_error)
                    counts["retry"] = counts.get("retry", 0) + 1
                continue
            row.status = "sent"
            row.sent_at = now
            row.last_error = None
            if row.sensitive:
                row.body_text = REDACTED
                row.body_html = ""
            counts["sent"] = counts.get("sent", 0) + 1
    return counts


def prune(session: Session) -> int:
    """Delete logged emails after a day and sent/failed ones after 30 days."""
    now = utcnow()
    gone = session.execute(
        delete(OutboundEmail).where(
            OutboundEmail.status == "logged", OutboundEmail.created_at < now - KEEP_LOGGED
        )
    ).rowcount
    gone += session.execute(
        delete(OutboundEmail).where(
            OutboundEmail.status.in_(("sent", "failed")), OutboundEmail.created_at < now - KEEP_SENT
        )
    ).rowcount
    return gone or 0
