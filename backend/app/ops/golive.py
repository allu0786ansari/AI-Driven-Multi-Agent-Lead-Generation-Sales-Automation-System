"""Go-live checklist (Week 12, D-067): is this installation ready for real customers?

Each check looks at the real thing, not just the settings:
  - Server: the public https:// address answers from outside with THIS server, Meta's
    webhook handshake works through it, the certificate is not about to expire, and no
    unsafe setting is left (app/ops/config_check.py).
  - Meta (live mode): the WhatsApp number (verified name, quality), the app's
    subscription to the WhatsApp account and to the Facebook Page (leadgen, feed,
    messages), the Instagram account, and every template the system sends is approved
    with the right number of values.
  - AI model: reachable, and how long it takes to answer - with what that means when
    several customers write at once.
  - Alerts: live; the SMTP server accepts the login; the Telegram bot token works; every
    salesperson has at least one way to be told about a hot lead.
  - Backups and monitoring: an off-site copy and the uptime monitor have worked recently;
    the customer-data period has been decided.
  - The business: products, name, salespeople, a second admin, own-link number, baseline.

Status per item: ok | warn | bad | skip. Ready = no "bad". Each item says how to fix it
and where the guide is (docs/go_live.md).
"""

from __future__ import annotations

import math
import secrets
import smtplib
import socket
import ssl
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import __version__
from app.config import Settings, get_settings
from app.db.base import utcnow
from app.db.enums import Role
from app.db.models import Business, Product, PushSubscription, User
from app.integrations.errors import ExternalAPIError
from app.integrations.graph_http import request as graph_request
from app.llm.base import ChatMessage
from app.ops import config_check, offsite, status
from app.services.alert_routing import preferences_of

Status = Literal["ok", "warn", "bad", "skip"]


@dataclass
class Item:
    area: str
    key: str
    label: str
    status: Status
    detail: str
    fix: str = ""


def _certificate_days(host: str, port: int = 443) -> float:
    ctx = ssl.create_default_context()
    with (
        socket.create_connection((host, port), timeout=10) as raw,
        ctx.wrap_socket(raw, server_hostname=host) as tls,
    ):
        not_after = tls.getpeercert()["notAfter"]
    expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), UTC)
    return (expires - datetime.now(UTC)).total_seconds() / 86400


def _smtp_login(s: Settings) -> None:
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
        if s.smtp_starttls:
            smtp.starttls()
        if s.smtp_username:
            smtp.login(s.smtp_username, s.smtp_password)


class GoLiveCheck:
    def __init__(
        self,
        session: Session,
        business_id: str,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
        certificate_days: Callable[[str], float] = _certificate_days,
        smtp_login: Callable[[Settings], None] = _smtp_login,
        llm: Any = None,
    ) -> None:
        self._s = session
        self._bid = business_id
        self._cfg = settings or get_settings()
        self._transport = transport
        self._cert_days = certificate_days
        self._smtp_login = smtp_login
        self._llm = llm
        self.items: list[Item] = []

    # ------------------------------------------------------------------ helpers

    def _add(self, area: str, key: str, label: str, st: Status, detail: str, fix: str = "") -> None:
        self.items.append(Item(area, key, label, st, detail, fix))

    def _http(self, **kw: Any) -> httpx.Client:
        return httpx.Client(timeout=15, transport=self._transport, follow_redirects=False, **kw)

    def _graph(self, path: str, token: str, what: str, **params: Any) -> dict[str, Any]:
        base = f"{self._cfg.meta_graph_base_url.rstrip('/')}/{self._cfg.meta_graph_version}"
        with self._http(headers={"Authorization": f"Bearer {token}"}) as http:
            return graph_request(http, "GET", f"{base}/{path}", what, params=params)

    # ------------------------------------------------------------------ server

    def server(self) -> None:
        area, c = "Server", self._cfg
        for f in config_check.errors(c):
            self._add(
                area, f"setting:{f.key}", f.key, "bad", f.text, "Change it in backend/.env and restart."
            )
        url = c.dashboard_url.rstrip("/")
        if not url.startswith("https://"):
            self._add(
                area,
                "https",
                "Public https address",
                "bad",
                f"DASHBOARD_URL is {url}. Meta sends webhooks only to https:// addresses.",
                "Set DASHBOARD_URL to your https address (docs/deployment.md).",
            )
            return
        try:
            with self._http() as http:
                health = http.get(f"{url}/api/health")
            version = health.json().get("version") if health.status_code in (200, 503) else None
        except (httpx.HTTPError, ValueError) as exc:
            self._add(
                area,
                "reachable",
                "Reachable from the internet",
                "bad",
                f"{url} did not answer: {exc}"[:240],
                "Check DNS, the firewall (ports 80 and 443) and that Caddy or ngrok is running.",
            )
            return
        if version != __version__:
            self._add(
                area,
                "reachable",
                "Reachable from the internet",
                "bad",
                f"{url} answered, but not as this server (version {version!r}, this is {__version__}).",
                "DASHBOARD_URL must point at this installation.",
            )
        else:
            self._add(area, "reachable", "Reachable from the internet", "ok", f"{url} answers as this server")
        challenge = secrets.token_hex(8)
        try:
            with self._http() as http:
                resp = http.get(
                    f"{url}/webhooks/whatsapp",
                    params={
                        "hub.mode": "subscribe",
                        "hub.verify_token": c.meta_verify_token,
                        "hub.challenge": challenge,
                    },
                )
            ok = resp.status_code == 200 and resp.text.strip() == challenge
        except httpx.HTTPError:
            ok = False
        self._add(
            area,
            "webhook",
            "Meta's webhook check",
            "ok" if ok else "bad",
            "Answers Meta's verification request correctly"
            if ok
            else "The verification request did not come back",
            ""
            if ok
            else "Use the same META_VERIFY_TOKEN in the Meta app's webhook settings (docs/meta_setup.md).",
        )
        host = urlsplit(url).hostname or ""
        try:
            days = self._cert_days(host)
        except (OSError, ssl.SSLError, ValueError) as exc:
            self._add(area, "certificate", "HTTPS certificate", "bad", f"Could not check it: {exc}"[:200])
            return
        st: Status = "ok" if days >= 14 else "warn" if days >= 3 else "bad"
        self._add(
            area,
            "certificate",
            "HTTPS certificate",
            st,
            f"Valid for {int(days)} more days",
            "" if st == "ok" else "Caddy renews automatically; check its log if this keeps dropping.",
        )

    # ------------------------------------------------------------------ meta

    def meta(self) -> None:
        area, c = "Meta", self._cfg
        if c.meta_api_mode != "live":
            self._add(
                area,
                "mode",
                "Connected to Meta",
                "bad",
                "Test mode (META_API_MODE=fake): nothing reaches customers.",
                "Finish docs/meta_setup.md, then set META_API_MODE=live.",
            )
            return
        self._whatsapp(area)
        self._templates(area)
        self._page(area)
        if c.instagram_account_id:
            token = c.instagram_access_token or c.meta_page_access_token
            try:
                ig = self._graph(c.instagram_account_id, token, "Instagram account", fields="username")
                self._add(area, "instagram", "Instagram account", "ok", f"@{ig.get('username', '?')}")
            except ExternalAPIError as exc:
                self._add(
                    area,
                    "instagram",
                    "Instagram account",
                    "bad",
                    str(exc)[:240],
                    "Check INSTAGRAM_ACCOUNT_ID and the token.",
                )
        else:
            self._add(
                area,
                "instagram",
                "Instagram account",
                "skip",
                "INSTAGRAM_ACCOUNT_ID is not set (comments and DMs from Instagram are off)",
            )
        if c.meta_feedback_enabled and not c.meta_dataset_id:
            self._add(
                area,
                "feedback",
                "Feedback to Meta",
                "bad",
                "On, but META_DATASET_ID is missing.",
                "docs/meta_setup.md section 10.",
            )

    def _whatsapp(self, area: str) -> None:
        c = self._cfg
        if not (c.whatsapp_access_token and c.whatsapp_phone_number_id):
            self._add(
                area,
                "whatsapp",
                "WhatsApp number",
                "bad",
                "WHATSAPP_ACCESS_TOKEN or WHATSAPP_PHONE_NUMBER_ID is missing.",
            )
            return
        try:
            num = self._graph(
                c.whatsapp_phone_number_id,
                c.whatsapp_access_token,
                "WhatsApp number",
                fields="display_phone_number,verified_name,quality_rating,code_verification_status,name_status",
            )
        except ExternalAPIError as exc:
            self._add(
                area,
                "whatsapp",
                "WhatsApp number",
                "bad",
                str(exc)[:240],
                "Check the token (a permanent system-user token) and the number ID.",
            )
            return
        quality = str(num.get("quality_rating", "UNKNOWN")).upper()
        name_ok = str(num.get("name_status", "APPROVED")).upper() in ("APPROVED", "AVAILABLE_WITHOUT_REVIEW")
        st: Status = "bad" if quality == "RED" else "warn" if quality == "YELLOW" or not name_ok else "ok"
        self._add(
            area,
            "whatsapp",
            "WhatsApp number",
            st,
            f"{num.get('display_phone_number')} ({num.get('verified_name')}): quality {quality.lower()}, "
            f"display name {str(num.get('name_status', '?')).lower()}",
            "" if st == "ok" else "WhatsApp Manager -> Phone numbers shows why.",
        )
        shown = "".join(ch for ch in str(num.get("display_phone_number", "")) if ch.isdigit())
        if c.whatsapp_display_number and shown and c.whatsapp_display_number != shown:
            self._add(
                area,
                "display_number",
                "Number in own links",
                "bad",
                f"WHATSAPP_DISPLAY_NUMBER is {c.whatsapp_display_number}, the number is {shown}.",
                "Salespeople's links would open the wrong chat. Fix WHATSAPP_DISPLAY_NUMBER.",
            )
        if c.whatsapp_business_account_id:
            try:
                subs = self._graph(
                    f"{c.whatsapp_business_account_id}/subscribed_apps",
                    c.whatsapp_access_token,
                    "WABA subscription",
                )
                ok = bool(subs.get("data"))
                self._add(
                    area,
                    "waba_webhooks",
                    "WhatsApp webhooks",
                    "ok" if ok else "bad",
                    "The app receives this WhatsApp account's messages"
                    if ok
                    else "The app is not subscribed to the WhatsApp account",
                    "" if ok else "POST /<WABA ID>/subscribed_apps once (docs/meta_setup.md section 3).",
                )
            except ExternalAPIError as exc:
                self._add(area, "waba_webhooks", "WhatsApp webhooks", "bad", str(exc)[:240])

    def _templates(self, area: str) -> None:
        from app.api.templates import TemplateOut, _annotate, _count_params, _uses

        if not self._cfg.whatsapp_business_account_id:
            self._add(
                area,
                "templates",
                "WhatsApp templates",
                "bad",
                "WHATSAPP_BUSINESS_ACCOUNT_ID is missing, so templates can't be checked.",
            )
            return
        try:
            data = self._graph(
                f"{self._cfg.whatsapp_business_account_id}/message_templates",
                self._cfg.whatsapp_access_token,
                "List templates",
                fields="name,status,category,language,components",
                limit=200,
            )
            templates = []
            for t in data.get("data", []):
                body = next((x.get("text") for x in t.get("components", []) if x.get("type") == "BODY"), None)
                templates.append(
                    TemplateOut(
                        name=t["name"],
                        language=t.get("language", ""),
                        category=str(t.get("category", "")).lower(),
                        status=t.get("status", ""),
                        body=body,
                        param_count=_count_params(body),
                    )
                )
        except ExternalAPIError as exc:
            self._add(area, "templates", "WhatsApp templates", "bad", str(exc)[:240])
            return
        uses = _uses(self._s, self._bid)
        problems = _annotate(templates, uses, checked=True)
        if problems:
            self._add(
                area,
                "templates",
                "WhatsApp templates",
                "bad",
                " ".join(problems)[:600],
                "Settings -> WhatsApp templates.",
            )
        else:
            self._add(
                area,
                "templates",
                "WhatsApp templates",
                "ok",
                f"All {len(uses)} used templates are approved and match",
            )

    def _page(self, area: str) -> None:
        c = self._cfg
        if not (c.meta_page_id and c.meta_page_access_token):
            self._add(
                area,
                "page",
                "Facebook Page",
                "skip",
                "META_PAGE_ID / META_PAGE_ACCESS_TOKEN not set (lead forms, comments and Messenger are off)",
            )
            return
        try:
            page = self._graph(c.meta_page_id, c.meta_page_access_token, "Facebook Page", fields="name")
            subs = self._graph(
                f"{c.meta_page_id}/subscribed_apps", c.meta_page_access_token, "Page subscription"
            )
        except ExternalAPIError as exc:
            self._add(area, "page", "Facebook Page", "bad", str(exc)[:240], "Check the Page access token.")
            return
        fields = {f for app in subs.get("data", []) for f in app.get("subscribed_fields", [])}
        missing = sorted({"leadgen", "feed", "messages"} - fields)
        self._add(
            area,
            "page",
            "Facebook Page",
            "warn" if missing else "ok",
            f"{page.get('name')}"
            + (
                f": not subscribed to {', '.join(missing)}"
                if missing
                else ": lead forms, comments and messages subscribed"
            ),
            "Subscribe the Page to these fields (docs/meta_setup.md section 3)." if missing else "",
        )

    # ------------------------------------------------------------------ model

    def model(self) -> None:
        area, c = "AI model", self._cfg
        if c.llm_provider == "fake":
            self._add(
                area,
                "model",
                "AI model",
                "bad",
                "Test model: replies are built from the product list only.",
                "Install Ollama, choose the model with python -m scripts.evaluate, set LLM_PROVIDER=ollama.",
            )
            return
        from app.llm.factory import get_llm_client

        llm = self._llm or get_llm_client()
        started = time.monotonic()
        try:
            llm.chat(
                [
                    ChatMessage("system", "Answer in one short sentence."),
                    ChatMessage("user", "Do you deliver to Pune?"),
                ]
            )
        except Exception as exc:  # noqa: BLE001 - any failure means not ready
            self._add(
                area,
                "model",
                "AI model",
                "bad",
                f"{c.ollama_model} did not answer: {exc}"[:240],
                f"Is Ollama running at {c.ollama_base_url}, with {c.ollama_model} pulled?",
            )
            return
        seconds = time.monotonic() - started
        burst = 10
        wait = math.ceil(burst / max(1, c.worker_concurrency)) * seconds
        st: Status = "ok" if wait <= 60 else "warn" if seconds <= 30 else "bad"
        self._add(
            area,
            "model",
            "AI model",
            st,
            f"{c.ollama_model} answered in {seconds:.1f} s. If {burst} customers write at once, "
            f"the last waits about {wait:.0f} s (WORKER_CONCURRENCY={c.worker_concurrency}).",
            ""
            if st == "ok"
            else "A faster model or GPU, or a higher WORKER_CONCURRENCY with OLLAMA_NUM_PARALLEL.",
        )
        if c.embedding_provider == "hashing":
            self._add(
                area,
                "search",
                "Product search",
                "warn",
                "Built-in search: Hindi and Tamil script questions are handed to a person.",
                "EMBEDDING_PROVIDER=ollama with bge-m3 (scripts/eval_retrieval.py).",
            )
        else:
            self._add(area, "search", "Product search", "ok", f"{c.embedding_model}")

    # ------------------------------------------------------------------ alerts

    def alerts(self) -> None:
        area, c = "Alerts", self._cfg
        if c.alerts_mode != "live":
            self._add(
                area,
                "mode",
                "Alerts are sent",
                "bad",
                "ALERTS_MODE=log: email and Telegram alerts are only written to the log.",
                "Set ALERTS_MODE=live with SMTP and/or Telegram (Week 3 RUNLOG).",
            )
        email_ok = False
        if c.smtp_host and "email" in c.alert_channels:
            try:
                self._smtp_login(c)
                email_ok = True
                self._add(area, "smtp", "Email server", "ok", f"{c.smtp_host} accepted the sign-in")
            except (OSError, smtplib.SMTPException) as exc:
                self._add(
                    area,
                    "smtp",
                    "Email server",
                    "bad",
                    f"{c.smtp_host}: {exc}"[:240],
                    "Check SMTP_* in backend/.env.",
                )
        else:
            self._add(area, "smtp", "Email server", "skip", "No SMTP_HOST: no email alerts")
        # Week 13: invitations, "forgot password" codes and security notices
        from app.mail import outbox

        if not outbox.email_live(c):
            self._add(
                area,
                "account_emails",
                "Account emails",
                "bad",
                'No SMTP_HOST: invitations and "forgot password" codes can\'t reach people',
                "Set SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD and EMAIL_FROM in backend/.env.",
            )
        else:
            account_ok = email_ok
            if not email_ok and "email" not in c.alert_channels:
                try:
                    self._smtp_login(c)
                    account_ok = True
                except (OSError, smtplib.SMTPException):
                    account_ok = False
            self._add(
                area,
                "account_emails",
                "Account emails",
                "ok" if account_ok else "bad",
                f"Invitations and reset codes go by email from {outbox.sender_address(c)}"
                if account_ok
                else "The email server refused the sign-in: invitations and reset codes can't be sent",
                "" if account_ok else "Check SMTP_* and EMAIL_FROM in backend/.env.",
            )
        if c.telegram_bot_token and "telegram" in c.alert_channels:
            try:
                with self._http() as http:
                    me = http.get(
                        f"{c.telegram_api_base_url.rstrip('/')}/bot{c.telegram_bot_token}/getMe"
                    ).json()
                ok = bool(me.get("ok"))
                self._add(
                    area,
                    "telegram",
                    "Telegram bot",
                    "ok" if ok else "bad",
                    f"@{me.get('result', {}).get('username')}" if ok else "The bot token was refused",
                    "" if ok else "Check TELEGRAM_BOT_TOKEN.",
                )
            except (httpx.HTTPError, ValueError) as exc:
                self._add(area, "telegram", "Telegram bot", "bad", str(exc)[:240])
        people = self._s.scalars(
            select(User).where(
                User.business_id == self._bid, User.is_active.is_(True), User.role == Role.SALESPERSON
            )
        ).all()
        unreachable = []
        for person in people:
            prefs = preferences_of(self._s, person.user_id)
            devices = self._s.scalar(
                select(func.count())
                .select_from(PushSubscription)
                .where(PushSubscription.user_id == person.user_id)
            )
            live = c.alerts_mode == "live"
            if not (
                (prefs.push_on and devices)
                or (live and ((prefs.email_on and email_ok) or prefs.telegram_chat_id))
            ):
                unreachable.append(person.name or person.email)
        if not people:
            self._add(area, "people", "Everyone can be reached", "skip", "No salespeople yet")
        elif unreachable:
            self._add(
                area,
                "people",
                "Everyone can be reached",
                "warn",
                f"No alert would reach: {', '.join(unreachable)} (only the dashboard)",
                "Each turns on notifications on their phone (You page), or email/Telegram.",
            )
        else:
            self._add(
                area,
                "people",
                "Everyone can be reached",
                "ok",
                f"All {len(people)} salespeople get alerts outside the dashboard",
            )

    # ------------------------------------------------------------------ backups and monitoring

    def operations(self) -> None:
        from app.ops.retention import SECTION as RETENTION

        area, c, now = "Backups and monitoring", self._cfg, utcnow()
        if offsite.configured(c):
            last = status.read(self._s, offsite.STATUS_KEY)
            when = status.when(last)
            ok = bool(last.get("ok")) and when is not None and now - when < timedelta(hours=50)
            self._add(
                area,
                "offsite",
                "Off-site backup",
                "ok" if ok else "bad",
                f"Last copy to {last.get('target', '?')} at {when:%d %b %H:%M} UTC"
                if ok
                else last.get("error", "No copy yet"),
                "" if ok else "Run python -m scripts.backup offsite and read the error.",
            )
        else:
            self._add(
                area,
                "offsite",
                "Off-site backup",
                "bad",
                "Backups stay on this machine.",
                "docs/deployment.md, Off-site backups.",
            )
        if c.healthcheck_ping_url:
            last = status.read(self._s, "uptime_ping")
            ok = bool(last.get("ok"))
            self._add(
                area,
                "uptime",
                "Uptime monitor",
                "ok" if ok else "warn",
                "The monitor heard from us"
                if ok
                else last.get("error", "Not called yet (every few minutes)"),
            )
        else:
            self._add(
                area,
                "uptime",
                "Uptime monitor",
                "warn",
                "Nobody is told when the server stops.",
                "docs/deployment.md, Knowing when it stops.",
            )
        decided = RETENTION.is_saved(self._s, self._bid)
        self._add(
            area,
            "retention",
            "How long customer data is kept",
            "ok" if decided else "warn",
            "Decided (Settings -> Customer data)" if decided else "Not decided yet",
            "" if decided else "Settings -> Customer data.",
        )

    # ------------------------------------------------------------------ the business

    def business(self) -> None:
        from app.analytics.baseline import SECTION as BASELINE

        area, c = "Your business", self._cfg
        products = self._s.scalar(
            select(func.count()).select_from(Product).where(Product.business_id == self._bid)
        )
        self._add(
            area,
            "products",
            "Products",
            "ok" if products else "bad",
            f"{products} in the catalog",
            "" if products else "Products -> Import, or python -m scripts.load_catalog.",
        )
        business = self._s.get(Business, self._bid)
        named = bool(business and business.business_name.strip() and business.business_name != "our store")
        self._add(
            area,
            "name",
            "Business name",
            "ok" if named else "warn",
            business.business_name if named and business else 'The assistant calls the shop "our store"',
            "" if named else "Settings -> Business.",
        )
        active = (
            select(func.count())
            .select_from(User)
            .where(User.business_id == self._bid, User.is_active.is_(True))
        )
        admins = self._s.scalar(active.where(User.role == Role.ADMIN)) or 0
        sales = self._s.scalar(active.where(User.role == Role.SALESPERSON)) or 0
        self._add(
            area,
            "team",
            "Team",
            "ok" if sales else "warn",
            f"{sales} salespeople, {admins} admin{'' if admins == 1 else 's'}",
            "" if sales else "Team -> Add person.",
        )
        self._add(
            area,
            "admins",
            "A second admin",
            "ok" if admins >= 2 else "warn",
            "Yes" if admins >= 2 else "Only one admin: a lost password locks everyone out of the settings",
            "" if admins >= 2 else "Team -> Add person -> Admin.",
        )
        self._add(
            area,
            "own_links",
            "Salespeople's own links",
            "ok" if c.whatsapp_display_number else "warn",
            c.whatsapp_display_number
            or "WHATSAPP_DISPLAY_NUMBER is not set: own links and QR codes don't work",
            "" if c.whatsapp_display_number else "Set WHATSAPP_DISPLAY_NUMBER (e.g. 919876543210).",
        )
        from app.privacy import SECTION as PRIVACY  # Week 13

        privacy = PRIVACY.load(self._s, self._bid)
        reachable = bool(privacy.contact_email or privacy.contact_phone)
        self._add(
            area,
            "privacy",
            "Privacy notice",
            "ok" if reachable else "warn",
            f"Contact: {privacy.contact_email or privacy.contact_phone}"
            if reachable
            else "No contact for privacy questions on the notice customers see (/privacy)",
            "" if reachable else "Settings -> Privacy notice.",
        )
        baseline = BASELINE.is_saved(self._s, self._bid)
        self._add(
            area,
            "baseline",
            "Figures from before",
            "ok" if baseline else "warn",
            "Saved: Analytics compares with them"
            if baseline
            else "Not entered: nothing to compare the results with",
            "" if baseline else "Settings -> Before automation.",
        )

    # ------------------------------------------------------------------ all

    def run(self) -> dict[str, Any]:
        for step in (self.server, self.meta, self.model, self.alerts, self.operations, self.business):
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - one area failing must not hide the others
                self._add(
                    step.__name__.title(),
                    "error",
                    "Check failed",
                    "bad",
                    f"{type(exc).__name__}: {exc}"[:240],
                )
        return {
            "ready": not any(i.status == "bad" for i in self.items),
            "checked_at": utcnow().isoformat(),
            "counts": {s: sum(1 for i in self.items if i.status == s) for s in ("ok", "warn", "bad", "skip")},
            "items": [asdict(i) for i in self.items],
        }
