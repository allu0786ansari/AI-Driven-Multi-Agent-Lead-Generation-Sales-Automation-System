"""Application settings, loaded from environment variables and backend/.env."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Tests (APP_ENV=test) ignore backend/.env so a developer's local values cannot leak in.
        env_file=None if os.getenv("APP_ENV") == "test" else BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # General
    # Week 14 (D-082): "staging" is a production-like copy for trying changes before they reach
    # the team: same safety checks, a "Staging" banner, hidden from search engines, test mode only.
    app_env: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = True

    # Database (SQLite for the prototype, Postgres later - only this URL changes)
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'app.db').as_posix()}"

    # Auth
    jwt_secret: str = "change-me-in-env"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 12

    # Meta (webhooks). The app secret signs every webhook body (X-Hub-Signature-256).
    meta_app_secret: str = "change-me-in-env"
    meta_verify_token: str = "change-me-in-env"
    # Set false only for local experiments; never in production.
    meta_verify_signatures: bool = True

    # Background worker that processes stored webhook events
    worker_enabled: bool = True
    worker_poll_seconds: float = 2.0
    worker_max_attempts: int = 5
    worker_backoff_base_seconds: float = 5.0
    # Week 11: customers answered at the same time (each customer's own messages stay in order).
    # Set it to how many requests the model server runs at once (Ollama: OLLAMA_NUM_PARALLEL).
    worker_concurrency: int = Field(default=1, ge=1, le=16)

    # LLM
    llm_provider: Literal["ollama", "fake"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    ollama_timeout_seconds: float = 60.0

    # Embeddings for product search (RAG)
    # "hashing" needs no model (works out of the box, weaker on meaning);
    # "ollama" uses a local embedding model, chosen with scripts/eval_retrieval.py
    embedding_provider: Literal["ollama", "hashing"] = "hashing"
    embedding_model: str = "bge-m3"
    rag_top_k: int = 3
    rag_min_score: float = 0.12  # below this a product is not considered relevant

    # Product catalog
    catalog_path: str = str(BACKEND_DIR / "data" / "catalog.sample.json")

    # Business details used in replies
    business_name: str = "our store"
    reply_max_words: int = 90

    # Meta Graph API / WhatsApp Cloud API. "fake" records sends locally instead
    # of calling Meta (sandbox, tests, and before the Meta app is approved).
    meta_api_mode: Literal["live", "fake"] = "fake"
    meta_graph_version: str = "v25.0"
    meta_graph_base_url: str = "https://graph.facebook.com"
    meta_page_access_token: str = ""
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    # The business's WhatsApp number as customers dial it, e.g. 919876543210 (Week 8: salespeople's
    # own wa.me links). Not secret.
    whatsapp_display_number: str = ""
    whatsapp_business_account_id: str = ""  # WABA ID: lets the dashboard list approved templates
    meta_api_timeout_seconds: float = 20.0

    # Lead form (Instant Form) field names - must match the form built in Ads Manager
    leadform_optin_field: str = "whatsapp_opt_in"
    leadform_product_field: str = "product_interest"
    leadform_optin_wording: str = (
        "Yes, the business may contact me on WhatsApp at this number about my enquiry "
        "and related offers. I can reply STOP at any time."
    )
    default_country_code: str = "91"

    # WhatsApp templates (must be approved in WhatsApp Manager before live use)
    template_language: str = "en"
    template_lead_form_welcome: str = "lead_form_welcome"

    # Estimated WhatsApp cost per delivered message, INR (India, Oct 2026).
    # VERIFY against Meta's current rate card before budgeting - see docs/meta_setup.md.
    # Since 1 Oct 2026 free-form (service) replies are billed at the utility rate.
    wa_rate_marketing_inr: float = 0.8631
    wa_rate_utility_inr: float = 0.12
    wa_rate_service_inr: float = 0.12

    # Outbound message delivery
    outbox_max_attempts: int = 3
    outbox_backoff_seconds: float = 10.0

    # ---- Week 3: Instagram / Messenger ----
    meta_page_id: str = ""  # Facebook Page ID (sends for Messenger, and Instagram via Facebook Login)
    instagram_account_id: str = ""  # Instagram professional account ID (to ignore our own comments)
    # Instagram API host: graph.facebook.com (Instagram via Facebook Login, default)
    # or graph.instagram.com (Instagram API with Instagram Login - then INSTAGRAM_ACCESS_TOKEN is used)
    instagram_api_base_url: str = "https://graph.facebook.com"
    instagram_access_token: str = ""  # empty = use META_PAGE_ACCESS_TOKEN
    comment_public_reply: bool = True  # also post a short public reply ("Sent you a message!")
    comment_public_reply_text: str = "Thanks! We've sent you a message 😊"
    comment_hide_spam: bool = True
    private_reply_window_days: int = 7

    # ---- Week 3: alerts to the salesperson ----
    # "log" = write alerts to the log and database only; "live" = really send
    alerts_mode: Literal["log", "live"] = "log"
    alert_channels: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["email", "telegram"])
    dashboard_url: str = "http://127.0.0.1:8000"  # links in alerts point here (/leads/<id>)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    alert_email_from: str = ""
    alert_email_to: str = ""
    # ---- Week 13: account emails (invitations, reset codes, security notices; D-070) ----
    # Sent whenever SMTP_HOST is set, whatever ALERTS_MODE says. From: EMAIL_FROM, else
    # ALERT_EMAIL_FROM, else SMTP_USERNAME. Without SMTP_HOST they are kept for the test mailbox.
    email_from: str = ""
    # The test mailbox (/mailbox) shows emails that were not sent, codes included, to anyone who
    # opens it. Empty: on outside production while email is not set up. Never on with live Meta.
    test_mailbox: bool | None = None
    invite_valid_hours: int = Field(default=72, ge=1, le=24 * 14)
    reset_code_minutes: int = Field(default=15, ge=5, le=60)
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_api_base_url: str = "https://api.telegram.org"
    # Week 12: who push services may contact about our notifications (mailto: or https://).
    # Empty = ALERT_EMAIL_FROM, else DASHBOARD_URL.
    web_push_subject: str = ""

    # ---- Week 4: dashboard ----
    # Built React app (npm run build in /frontend). Served at / when the folder exists.
    frontend_dist: str = str(BACKEND_DIR.parent / "frontend" / "dist")

    # ---- Week 5: follow-ups (nurture) ----
    # Follow-ups are only sent during business hours in this time zone (rules: Settings page).
    business_timezone: str = "Asia/Kolkata"
    nurture_check_minutes: float = 10.0  # how often the worker looks for follow-ups that are due

    # ---- Week 6: lead stages back to Meta (Conversions API) ----
    # Off by default. With META_API_MODE=fake the events are only recorded (status "logged").
    meta_feedback_enabled: bool = False
    meta_dataset_id: str = ""  # Events Manager dataset (pixel) ID that receives the events
    meta_capi_access_token: str = ""  # empty = META_PAGE_ACCESS_TOKEN
    meta_feedback_source_name: str = "Lead desk"  # "lead_event_source" shown to Meta for CRM events

    # ---- Week 6: backups ----
    backup_dir: str = str(BACKEND_DIR / "data" / "backups")  # one SQLite backup a day
    backup_keep: int = 14  # newest backups kept; 0 switches daily backups off

    # ---- Week 3: Google Sheets mirror ----
    # "off", "csv" (writes data/leads_mirror.csv - opens in Excel), or "google"
    sheets_mode: Literal["off", "csv", "google"] = "csv"
    sheets_sync_seconds: float = 60.0
    sheets_csv_path: str = str(BACKEND_DIR / "data" / "leads_mirror.csv")
    google_service_account_file: str = ""  # JSON key of a service account with access to the sheet
    google_sheet_id: str = ""
    google_sheet_tab: str = "Leads"

    # Tenancy: one business per installation. Leave empty to use the only business
    # in the database. DEFAULT_USER_ID is the Week 1-6 name; the ID is unchanged (D-041).
    default_business_id: str = Field(
        default="", validation_alias=AliasChoices("DEFAULT_BUSINESS_ID", "DEFAULT_USER_ID")
    )

    extra_cors_origins: list[str] = Field(default_factory=list)

    # ---- Week 11: running in production (D-058 - D-061) ----
    # Interactive API docs at /docs. Empty = on, except when APP_ENV=production.
    api_docs: bool | None = None
    max_request_mb: float = 5.0  # larger request bodies are refused (413)
    # Week 13 (D-073): requests per minute per session (or per address signed out) and for
    # webhooks per address; over it: 429. 0 switches a limit off.
    api_rate_limit_per_minute: int = Field(default=600, ge=0)
    webhook_rate_limit_per_minute: int = Field(default=2400, ge=0)
    log_file: str = ""  # also write the log to this file, rotated at 10 MB, 5 kept

    # Encrypted copies of the daily backup somewhere other than this machine
    offsite_backup: Literal["off", "folder", "s3"] = "off"
    offsite_backup_dir: str = ""  # "folder": a USB drive, network share or synced cloud folder
    offsite_backup_keep: int = 30  # newest off-site copies kept
    backup_encryption_key: str = ""  # python -m scripts.backup keygen; keep a copy elsewhere!
    s3_endpoint_url: str = ""  # empty = AWS; else Backblaze B2, Cloudflare R2, Wasabi, MinIO ...
    s3_region: str = "auto"
    s3_bucket: str = ""
    s3_prefix: str = "lead-desk/"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    # Monitoring
    # An uptime service's "heartbeat" URL (healthchecks.io, Uptime Kuma push, Better Stack ...).
    # Called every few minutes while the server and its worker are healthy; when the calls
    # stop, that service alerts you - also when this whole machine is down.
    healthcheck_ping_url: str = ""
    healthcheck_ping_minutes: float = 5.0
    error_alert_threshold: int = 5  # this many errors within 15 minutes alert the admins
    worker_stale_seconds: float = 180.0  # no worker loop for this long = the worker is stuck
    # Week 14 (D-080): performance monitoring. Admins are told when the API's p95 over 10 minutes
    # is above this (with at least PERF_ALERT_MIN_REQUESTS requests), or events wait in the queue
    # longer than QUEUE_ALERT_MINUTES. METRICS_TOKEN switches on /metrics (Prometheus) for an
    # outside monitoring system; empty = /metrics answers 404.
    # Week 14 (D-083): the git commit this image was built from (set by deploy/update.py), so a
    # deployment can check that the right version is running (GET /api/health "commit").
    git_commit: str = ""
    perf_slow_ms: float = 2000.0
    perf_alert_min_requests: int = 30
    queue_alert_minutes: float = 5.0
    metrics_token: str = ""

    # Load tests only: the test model waits this long before answering (scripts/loadtest.py)
    fake_llm_delay_seconds: float = 0.0

    # Relative paths in .env are relative to the backend folder, not to wherever
    # the command was started from.
    @field_validator("database_url")
    @classmethod
    def _absolute_sqlite_path(cls, v: str) -> str:
        prefix = "sqlite:///"
        if v.startswith(prefix):
            path = v[len(prefix) :]
            if path and path != ":memory:" and not Path(path).is_absolute():
                return prefix + (BACKEND_DIR / path).resolve().as_posix()
        return v

    @field_validator(
        "catalog_path",
        "sheets_csv_path",
        "google_service_account_file",
        "frontend_dist",
        "backup_dir",
        "offsite_backup_dir",
        "log_file",
    )
    @classmethod
    def _absolute_file_path(cls, v: str) -> str:
        if not v:
            return v
        return v if Path(v).is_absolute() else str((BACKEND_DIR / v).resolve())

    @field_validator("business_timezone")
    @classmethod
    def _known_timezone(cls, v: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {v!r} (example: Asia/Kolkata)") from exc
        return v

    @field_validator("api_docs", "test_mailbox", mode="before")
    @classmethod
    def _blank_is_default(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v  # "API_DOCS=", "TEST_MAILBOX=" in .env

    @field_validator("alert_channels", mode="before")
    @classmethod
    def _split_channels(cls, v: object) -> object:
        # Allow ALERT_CHANNELS=email,telegram in .env as well as JSON lists.
        if isinstance(v, str):
            text = v.strip()
            if text.startswith("["):
                return json.loads(text)
            return [c.strip() for c in text.split(",") if c.strip()]
        return v

    @property
    def production_like(self) -> bool:
        """Production and staging: real HTTPS addresses, no developer conveniences."""
        return self.app_env in ("production", "staging")

    @property
    def docs_enabled(self) -> bool:
        return self.api_docs if self.api_docs is not None else self.app_env != "production"

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
