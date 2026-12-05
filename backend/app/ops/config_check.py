"""Is this configuration safe to run in production? (Week 11, D-058)

`findings(settings)` lists problems in plain words:
  - "error": refuse to start when APP_ENV=production (scripts/bootstrap.py), because
    running would be unsafe (anyone could sign in, forge Meta webhooks ...) or a
    configured feature cannot work (an off-site backup without a key);
  - "warning": safe, but not ready for real customers (shown on the System page
    and logged at start-up).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.config import Settings
from app.ops import offsite

WEAK = {"", "change-me-in-env", "changeme", "secret", "password"}


@dataclass(frozen=True)
class Finding:
    level: Literal["error", "warning"]
    key: str
    text: str


def findings(s: Settings) -> list[Finding]:
    out: list[Finding] = []

    def error(key: str, text: str) -> None:
        out.append(Finding("error", key, text))

    def warning(key: str, text: str) -> None:
        out.append(Finding("warning", key, text))

    # ---- would be unsafe
    if s.jwt_secret in WEAK or len(s.jwt_secret) < 32:
        error(
            "JWT_SECRET",
            "JWT_SECRET is missing, the default or shorter than 32 characters: anyone could sign in. "
            'Make one with: python -c "import secrets; print(secrets.token_urlsafe(48))"',
        )
    if not s.meta_verify_signatures:
        error(
            "META_VERIFY_SIGNATURES",
            "META_VERIFY_SIGNATURES is false: anyone could send fake customer messages.",
        )
    if s.meta_api_mode == "live":
        if s.meta_app_secret in WEAK:
            error("META_APP_SECRET", "META_API_MODE=live needs the Meta app secret (META_APP_SECRET).")
        if s.meta_verify_token in WEAK or len(s.meta_verify_token) < 16:
            error(
                "META_VERIFY_TOKEN",
                "META_VERIFY_TOKEN is the default or shorter than 16 characters; choose a long random value "
                "and enter the same one in the Meta app's webhook settings.",
            )
    for text in offsite.problems(s):
        error("OFFSITE_BACKUP", text)
    # Week 13: account emails
    from app.domain.email import EmailProblem, validate_email
    from app.mail import outbox

    if s.smtp_host and not outbox.sender_address(s):
        error("EMAIL_FROM", "SMTP_HOST is set but there is no sender address: set EMAIL_FROM.")
    sender = outbox.sender_address(s)
    if sender:
        from email.utils import parseaddr

        try:
            validate_email(parseaddr(sender)[1])
        except EmailProblem as exc:
            error("EMAIL_FROM", f"EMAIL_FROM is not a valid address ({exc}).")
    # Week 14 (D-082): staging holds a copy of real data (anonymised) and must never message anyone.
    if s.app_env == "staging" and s.meta_api_mode == "live":
        error(
            "META_API_MODE",
            "APP_ENV=staging must run with META_API_MODE=fake: a staging copy never sends real messages.",
        )
    if s.app_env == "staging" and s.offsite_backup and s.offsite_backup != "off":
        warning(
            "OFFSITE_BACKUP",
            "Staging copies its backups off the machine too; use a different place from production's.",
        )
    if s.test_mailbox and s.app_env == "production":
        error(
            "TEST_MAILBOX",
            "TEST_MAILBOX=true shows sign-in codes to anyone who opens /mailbox; never in production.",
        )

    # ---- not ready for real customers
    if s.meta_api_mode == "fake":
        warning(
            "META_API_MODE",
            "Test mode: nothing is sent to WhatsApp, Instagram or Messenger (META_API_MODE=fake).",
        )
    elif not s.whatsapp_access_token or not s.whatsapp_phone_number_id:
        warning(
            "WHATSAPP_ACCESS_TOKEN",
            "WhatsApp is not connected (WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID).",
        )
    if s.llm_provider == "fake":
        warning(
            "LLM_PROVIDER", "Test model: replies are built from the product list only (LLM_PROVIDER=fake)."
        )
    if not s.dashboard_url.startswith("https://"):
        warning(
            "DASHBOARD_URL",
            "DASHBOARD_URL is not an https:// address; links in alerts will not work from phones "
            "outside the shop.",
        )
    if s.offsite_backup == "off":
        warning(
            "OFFSITE_BACKUP",
            "Backups stay on this machine only (OFFSITE_BACKUP=off). A dead disk loses everything.",
        )
    if s.backup_keep <= 0:
        warning("BACKUP_KEEP", "Daily backups are switched off (BACKUP_KEEP=0).")
    if s.alerts_mode == "log":
        warning(
            "ALERTS_MODE",
            "Alerts are only written to the log (ALERTS_MODE=log): nobody is emailed or messaged.",
        )
    if not outbox.email_live(s):
        warning(
            "SMTP_HOST",
            'Account emails are not sent (no SMTP_HOST): invitations and "forgot password" codes can\'t '
            "reach people. Add people with a temporary password until it is set up.",
        )
    if not s.healthcheck_ping_url:
        warning(
            "HEALTHCHECK_PING_URL",
            "No uptime monitor (HEALTHCHECK_PING_URL): nobody is told if the server stops.",
        )
    if s.jwt_expire_minutes > 24 * 60:
        warning("JWT_EXPIRE_MINUTES", "Sign-ins last more than a day (JWT_EXPIRE_MINUTES).")
    if s.docs_enabled and s.app_env == "production":
        warning("API_DOCS", "The interactive API docs are on (/docs); switch them off unless you need them.")
    return out


def errors(s: Settings) -> list[Finding]:
    return [f for f in findings(s) if f.level == "error"]
