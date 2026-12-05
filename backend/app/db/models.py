"""Database tables - spec Section 4.

Every business table carries `business_id` (the tenant). Before Week 7 the
business and its single login were one `users` row; since Week 7 a business has
a team of users with roles (D-041). The business keeps the old ID.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UTCDateTime, new_id, utcnow
from app.db.enums import DeliveryStatus, EventStatus, LeadStatus, Role, StockStatus


class Business(Base):
    """The shop (tenant). One per installation for now (spec Section 8)."""

    __tablename__ = "businesses"

    business_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_name: Mapped[str] = mapped_column(String(255), default="")
    product_category: Mapped[str] = mapped_column(String(255), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class User(Base):
    """A person who signs in to the dashboard: an admin or a salesperson (Week 7, D-041)."""

    __tablename__ = "users"
    __table_args__ = (Index(None, "business_id", "role"),)

    user_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default=Role.SALESPERSON)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Set when an admin created the account or reset its password: change it at the next sign-in.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    # Part of every token; raising it signs the person out everywhere (deactivate, password change).
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Week 13 (D-072): when this address was proven to reach the person (an invitation
    # accepted, a reset code or a change-of-email code used). None for older accounts.
    email_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Week 13: when the password was last set (invitation, reset, change). An empty
    # password_hash means "invited, no password yet": nothing signs in with it.
    password_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Week 8 (D-045, D-046): the code in this person's WhatsApp link; customers who start a
    # chat through it become their leads. Unique in the installation; rotated by an admin.
    referral_code: Mapped[str | None] = mapped_column(String(16), unique=True)
    # Most open leads an admin may give this person; None = the business default.
    max_open_leads: Mapped[int | None] = mapped_column(Integer)
    # Week 14 (D-076): the person's own profile. Phone and job title are shown to admins on
    # the Team page; theme follows the person to every device (system, light, dark).
    phone: Mapped[str | None] = mapped_column(String(20))
    job_title: Mapped[str | None] = mapped_column(String(80))
    theme: Mapped[str] = mapped_column(String(8), default="system")
    # Week 14 (D-077): set when the account was deleted. Name and email are replaced and the
    # row stays, so the leads, credits and audit entries it is part of still add up.
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    business: Mapped[Business] = relationship(lazy="joined")


class Lead(Base):
    """Spec Section 4.1. Mirrored to Google Sheets from Week 3."""

    __tablename__ = "leads"
    __table_args__ = (
        Index(None, "business_id", "status"),
        Index(None, "business_id", "assigned_user_id", "status"),
        Index(None, "business_id", "contact_phone"),
        Index(None, "business_id", "instagram_scoped_id"),
        Index(None, "business_id", "meta_lead_id"),
        Index(None, "business_id", "nurture_next_at"),
        Index(None, "business_id", "messenger_scoped_id"),
        Index(None, "business_id", "facebook_user_id"),
    )

    lead_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))

    # Identity / contact
    name: Mapped[str | None] = mapped_column(String(255))
    contact_phone: Mapped[str | None] = mapped_column(String(32))  # E.164
    contact_email: Mapped[str | None] = mapped_column(String(255))
    instagram_scoped_id: Mapped[str | None] = mapped_column(String(64))
    messenger_scoped_id: Mapped[str | None] = mapped_column(String(64))
    # Facebook commenter ID (differs from the Messenger PSID; linked via the private reply)
    facebook_user_id: Mapped[str | None] = mapped_column(String(64))
    preferred_channel: Mapped[str | None] = mapped_column(String(16))
    language: Mapped[str | None] = mapped_column(String(16))

    # Source and attribution
    source: Mapped[str | None] = mapped_column(String(32))
    source_detail: Mapped[str | None] = mapped_column(Text)
    meta_lead_id: Mapped[str | None] = mapped_column(String(64))
    ad_id: Mapped[str | None] = mapped_column(String(64))
    campaign_id: Mapped[str | None] = mapped_column(String(64))
    ctwa_clid: Mapped[str | None] = mapped_column(String(255))
    # When the lead last messaged us from a Click-to-WhatsApp ad. Replying within
    # 24h of this opens the 72h free entry window (set by the Send Gate).
    ctwa_message_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    # Qualification
    product_interest: Mapped[str | None] = mapped_column(String(255))
    qualify_state: Mapped[str | None] = mapped_column(String(64))
    qualify_slots: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    qualification_score: Mapped[int | None] = mapped_column(Integer)
    score_rationale: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default=LeadStatus.NEW)
    # Week 8 (D-045): who owns the lead. Only admins assign; a referral link assigns its owner.
    assigned_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))
    assigned_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # The salesperson whose referral link brought the customer. Set once, never changed.
    sourced_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # when Bought / Lost
    is_human_takeover: Mapped[bool] = mapped_column(Boolean, default=False)
    conversation_summary: Mapped[str | None] = mapped_column(Text)

    # Consent
    whatsapp_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    opt_in_source: Mapped[str | None] = mapped_column(String(32))
    opt_in_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    opted_out_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # When the assistant asked in the chat for permission to send offers/reminders (asked once; Week 5)
    opt_in_asked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    # Messaging windows
    last_inbound_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    service_window_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    free_entry_window_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    # Nurture
    nurture_step: Mapped[int] = mapped_column(Integer, default=0)
    nurture_next_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    messaging_cost_estimate: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_activity_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Personal data erased on the customer's request (Week 5); the row stays for analytics
    erased_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Product(Base):
    """Spec Section 4.2. Feeds the vector store from Week 2."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("business_id", "sku"),
        Index(None, "business_id", "category"),
    )

    product_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    sku: Mapped[str] = mapped_column(String(64))  # business's own code; stable import key
    name: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(128))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    description: Mapped[str] = mapped_column(Text, default="")
    key_attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    stock_status: Mapped[str] = mapped_column(String(16), default=StockStatus.IN_STOCK)
    source_url: Mapped[str | None] = mapped_column(String(1024))
    last_updated: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Message(Base):
    """Spec Section 4.3. One row per message on any channel.

    Outbound rows double as the outbox (docs/DECISIONS.md D-009): the Send Gate
    writes them as `queued` in the same transaction as the agent's other
    changes; the outbox worker sends them after that transaction commits.
    """

    __tablename__ = "messages"
    __table_args__ = (
        Index(None, "lead_id", "timestamp"),
        Index(None, "platform_message_id"),
        Index(None, "delivery_status", "next_attempt_at"),
        UniqueConstraint("idempotency_key"),
    )

    message_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.lead_id"))
    channel: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(16))
    sender: Mapped[str] = mapped_column(String(16))
    sent_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))  # Week 8
    text: Mapped[str | None] = mapped_column(Text)
    media_type: Mapped[str] = mapped_column(String(16), default="none")
    platform_message_id: Mapped[str | None] = mapped_column(String(255))
    template_name: Mapped[str | None] = mapped_column(String(255))
    pricing_category: Mapped[str | None] = mapped_column(String(16))
    delivery_status: Mapped[str] = mapped_column(String(16), default=DeliveryStatus.PENDING)
    estimated_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0"))
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    # Outbox fields (outbound only)
    idempotency_key: Mapped[str | None] = mapped_column(String(255))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # template params, language
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    error: Mapped[str | None] = mapped_column(Text)


class ProductEmbedding(Base):
    """Vector for one product, stored in the main database (docs/DECISIONS.md D-007).

    `text_hash` detects when the product's searchable text changed, so only
    changed products are re-embedded; `model` detects an embedding model switch.
    """

    __tablename__ = "product_embeddings"
    __table_args__ = (Index(None, "business_id", "model"),)

    product_id: Mapped[str] = mapped_column(
        ForeignKey("products.product_id", ondelete="CASCADE"), primary_key=True
    )
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    model: Mapped[str] = mapped_column(String(128))
    dim: Mapped[int] = mapped_column(Integer)
    vector: Mapped[list[float]] = mapped_column(JSON)
    text_hash: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class ConsentEvent(Base):
    """Spec Section 4.4. Append-only audit trail of opt-ins and opt-outs."""

    __tablename__ = "consent_events"
    __table_args__ = (Index(None, "lead_id", "timestamp"),)

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.lead_id"))
    type: Mapped[str] = mapped_column(String(16))
    channel: Mapped[str] = mapped_column(String(16))
    source: Mapped[str | None] = mapped_column(String(64))
    wording_shown: Mapped[str | None] = mapped_column(Text)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class InboundEvent(Base):
    """Stored webhook events: de-duplication + durable work queue.

    Replaces spec Section 4.5 `processed_events` (see docs/DECISIONS.md D-002).
    One webhook POST from Meta can contain several events; each becomes a row.
    """

    __tablename__ = "inbound_events"
    __table_args__ = (
        UniqueConstraint("platform_event_id"),
        Index(None, "status", "next_attempt_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    platform_event_id: Mapped[str] = mapped_column(String(255))
    business_id: Mapped[str | None] = mapped_column(ForeignKey("businesses.business_id"))
    endpoint: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(48))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    trace_id: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default=EventStatus.PENDING)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    error: Mapped[str | None] = mapped_column(Text)  # last failure
    result_note: Mapped[str | None] = mapped_column(Text)  # what the handler did (shown in /api/events)


class BusinessSetting(Base):
    """Per-business configuration stored as JSON (qualification rules, sync state, ...)."""

    __tablename__ = "business_settings"

    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Notification(Base):
    """Alerts for the salesperson (hot lead, handoff, ...). Sent by the worker like the outbox.

    The Week 4 dashboard reads the same rows for its live notification feed.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("idempotency_key"),
        Index(None, "business_id", "created_at"),
        Index(None, "status", "next_attempt_at"),
    )

    notification_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    lead_id: Mapped[str | None] = mapped_column(ForeignKey("leads.lead_id"))
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    channels_sent: Mapped[list[str]] = mapped_column(JSON, default=list)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    error: Mapped[str | None] = mapped_column(Text)
    # Week 8: closed for everyone (e.g. the lead's data was erased). Each person's own
    # "read" is in notification_reads.
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class LeadActivity(Base):
    """What people (and the system) did to a lead: status changes, takeover, release, manual messages.

    Shown on the lead page; also the record of when a lead was marked converted
    (for analytics and the Meta feedback loop later).
    """

    __tablename__ = "lead_activity"
    __table_args__ = (Index(None, "lead_id", "created_at"),)

    activity_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.lead_id"))
    actor: Mapped[str] = mapped_column(String(255))  # the person's email, or "system"
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))  # Week 7
    kind: Mapped[str] = mapped_column(String(32))  # status | assign | takeover | release | message
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MetaEvent(Base):
    """A lead stage reported back to Meta (Conversions API), sent by the worker like the outbox (Week 6).

    kind "crm": lead-form leads (lead_id); kind "messaging": Click-to-WhatsApp leads (ctwa_clid).
    """

    __tablename__ = "meta_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key"),
        Index(None, "status", "next_attempt_at"),
        Index(None, "lead_id"),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.lead_id"))
    kind: Mapped[str] = mapped_column(String(16))  # crm | messaging
    stage: Mapped[str] = mapped_column(String(32))  # lead | qualified | contacted | bought | lost
    event_name: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(
        String(16), default="queued"
    )  # queued | sent | logged | failed | cancelled
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AuditEvent(Base):
    """Who did what to the team, the settings and the security of the account (Week 7, D-042).

    Lead work (status, takeover, messages) stays in lead_activity; this table is
    for everything else an admin may need to trace. Never updated, never deleted:
    from Week 10 database triggers enforce that, and a hash chain shows if it happened anyway.
    """

    __tablename__ = "audit_log"
    __table_args__ = (
        Index(None, "business_id", "created_at"),
        Index(None, "business_id", "action"),
        UniqueConstraint("business_id", "seq"),
    )

    audit_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))
    actor: Mapped[str] = mapped_column(String(255))  # email, or "system"
    action: Mapped[str] = mapped_column(String(64))  # e.g. team.user_created (app/domain/audit.py)
    target_type: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Week 10 (D-054): the tamper-evident chain. Filled by the worker ("sealed") within seconds;
    # after that the database refuses any change to the row, and none can be deleted.
    seq: Mapped[int | None] = mapped_column(Integer)  # 1, 2, 3 ... per business
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    entry_hash: Mapped[str | None] = mapped_column(String(64))


class LeadAssignment(Base):
    """Every change of a lead's owner (Week 8, D-045). Append-only: the assignment history."""

    __tablename__ = "lead_assignments"
    __table_args__ = (Index(None, "business_id", "created_at"), Index(None, "lead_id", "created_at"))

    assignment_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.lead_id"))
    from_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))
    to_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))  # None = back to the queue
    assigned_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))  # None = system
    reason: Mapped[str] = mapped_column(String(32))  # app.domain.assignment.AssignReason
    note: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class CreditEntry(Base):
    """The performance credit ledger (Week 8, D-046). Append-only.

    Points are only ever written by the credit rules (app/domain/credits.py) from
    events the system recorded itself. Nobody can add, edit or delete an entry;
    a correction is a new entry that reverses an earlier one (reverses_entry_id).
    """

    __tablename__ = "credit_entries"
    __table_args__ = (
        UniqueConstraint("idempotency_key"),
        Index(None, "business_id", "user_id", "created_at"),
        Index(None, "lead_id"),
    )

    entry_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"))
    lead_id: Mapped[str | None] = mapped_column(ForeignKey("leads.lead_id"))
    rule: Mapped[str] = mapped_column(String(40))  # app.domain.credits.Rule
    points: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(255))  # shown on the person's credit statement
    reverses_entry_id: Mapped[str | None] = mapped_column(ForeignKey("credit_entries.entry_id"))
    idempotency_key: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class NotificationRead(Base):
    """Who has read which alert (Week 8): an admin opening an alert doesn't hide it from the owner."""

    __tablename__ = "notification_reads"

    notification_id: Mapped[str] = mapped_column(
        ForeignKey("notifications.notification_id"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), primary_key=True)
    read_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AlertPreference(Base):
    """How one person wants alerts outside the dashboard (Week 9, D-050).

    Email always goes to their sign-in address (an admin sets it on the Team page),
    so a customer's details can't be routed to an outside inbox. No row = email on,
    every kind.
    """

    __tablename__ = "alert_preferences"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), primary_key=True)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    email_on: Mapped[bool] = mapped_column(Boolean, default=True)
    telegram_chat_id: Mapped[str] = mapped_column(String(64), default="")
    kinds: Mapped[list[str]] = mapped_column(JSON, default=list)
    push_on: Mapped[bool] = mapped_column(Boolean, default=True)  # Week 12: on their phones/computers
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class NotificationDelivery(Base):
    """One alert to one address on one channel (Week 9, D-050). Retried on its own."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        UniqueConstraint("notification_id", "channel", "address"),
        Index(None, "notification_id"),
    )

    delivery_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    notification_id: Mapped[str] = mapped_column(ForeignKey("notifications.notification_id"))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"))  # null = the shop's own address
    channel: Mapped[str] = mapped_column(String(16))  # email | telegram
    address: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued | sent | logged | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class SignInAttempt(Base):
    """Every sign-in attempt, for the lockout rules and for checking later (Week 9, D-052).

    Not tied to a business: the email may not exist. Kept 30 days.
    """

    __tablename__ = "sign_in_attempts"
    __table_args__ = (Index(None, "email", "created_at"), Index(None, "ip", "created_at"))

    attempt_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255))  # lower-case, as typed
    ip: Mapped[str] = mapped_column(String(64), default="")
    outcome: Mapped[str] = mapped_column(String(16))  # SignInOutcome
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PushSubscription(Base):
    """One phone or computer that gets alerts as notifications (Week 12, D-066).

    Made when someone presses "Turn on notifications" in the dashboard on that device.
    The endpoint is the push service's address for it (Google, Mozilla, Apple, Microsoft);
    p256dh and auth are the browser's keys for encrypting what is sent to it.
    """

    __tablename__ = "push_subscriptions"
    __table_args__ = (UniqueConstraint("endpoint"), Index(None, "user_id"))

    subscription_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"))
    endpoint: Mapped[str] = mapped_column(Text)
    p256dh: Mapped[str] = mapped_column(String(128))
    auth: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(120), default="")  # "Chrome on Android"
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_ok_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(Text)


class RevokedToken(Base):
    """A sign-in token that was signed out before it expired (Week 11, D-063).

    Checked on every request; removed once the token would have expired anyway.
    """

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)


class SystemStatus(Base):
    """Facts about the installation itself, kept between restarts (Week 11, D-058).

    One row per key: the last off-site backup, the last uptime ping, when the
    admins were last told about a problem (so they are not told every minute).
    Not tied to a business: one installation, one server.
    """

    __tablename__ = "system_status"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class OutboundEmail(Base):
    """An account email waiting to go, sent, or failed (Week 13, D-070).

    Invitations, reset codes and security notices are queued here inside the request's
    transaction and sent by the worker: the request never waits for the mail server, and a
    "forgot password" answer takes the same time whether or not the account exists.
    When email is not set up (no SMTP_HOST) the message is kept as "logged" for the test
    mailbox. Bodies of sensitive emails (links and codes) are removed once sent.
    """

    __tablename__ = "outbound_emails"
    __table_args__ = (Index(None, "status", "next_attempt_at"), Index(None, "created_at"))

    email_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str | None] = mapped_column(ForeignKey("businesses.business_id"))
    to_address: Mapped[str] = mapped_column(String(320))
    purpose: Mapped[str] = mapped_column(String(32))  # invite, reset_code, password_changed, ...
    subject: Mapped[str] = mapped_column(String(255))
    body_text: Mapped[str] = mapped_column(Text)
    body_html: Mapped[str] = mapped_column(Text, default="")
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued, sent, logged, failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class UserToken(Base):
    """A one-time secret for an account (Week 13, D-072): an invitation link, a password-reset
    code, or a code confirming a new email address.

    Only a keyed hash of the secret is stored. Each is for one person and one purpose, works
    once, expires, and is refused after too many wrong tries. Making a new one of the same
    purpose ends the older ones.
    """

    __tablename__ = "user_tokens"
    __table_args__ = (Index(None, "user_id", "purpose"), Index(None, "secret_hash"))

    token_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"))
    purpose: Mapped[str] = mapped_column(String(16))  # invite, reset, email_change
    secret_hash: Mapped[str] = mapped_column(String(64))
    new_email: Mapped[str | None] = mapped_column(String(255))  # email_change only
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by_user_id: Mapped[str | None] = mapped_column(String(36))


class RateLimitHit(Base):
    """One counted request for a rate limit, e.g. "reset:ip:1.2.3.4" (Week 13).

    Rows older than the longest window are pruned by the worker.
    """

    __tablename__ = "rate_limit_hits"
    __table_args__ = (Index(None, "key", "at"),)

    hit_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(320))
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class UserSession(Base):
    """One signed-in device (Week 14, D-078). The token's "jti" is the session ID.

    A session works while it has not ended, has not expired, and was issued under the
    person's current token_version (a password change or "sign out everywhere" ends all of
    them at once). last_seen_at is refreshed at most once a minute.
    """

    __tablename__ = "user_sessions"
    __table_args__ = (Index(None, "user_id", "ended_at"),)

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"))
    business_id: Mapped[str] = mapped_column(ForeignKey("businesses.business_id"))
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ended_reason: Mapped[str | None] = mapped_column(String(32))


class ErrorGroup(Base):
    """One kind of error, however often it happens (Week 14, D-079).

    Errors from the server, the background worker and people's browsers with the same
    fingerprint (type + where it happened) are counted here. Status open, resolved or
    ignored; a resolved error that happens again is reopened ("regression").
    """

    __tablename__ = "error_groups"
    __table_args__ = (Index(None, "status", "last_seen_at"),)

    group_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    source: Mapped[str] = mapped_column(String(16))  # server, worker, browser
    kind: Mapped[str] = mapped_column(String(120))  # exception type or "Error"
    message: Mapped[str] = mapped_column(String(500))
    location: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(16), default="open")  # open, resolved, ignored
    count: Mapped[int] = mapped_column(Integer, default=0)
    users: Mapped[list[str]] = mapped_column(JSON, default=list)  # up to 100 distinct user IDs
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    first_release: Mapped[str] = mapped_column(String(40), default="")
    last_release: Mapped[str] = mapped_column(String(40), default="")
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_by: Mapped[str | None] = mapped_column(String(255))
    regressed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class ErrorEvent(Base):
    """One occurrence of an error group (the newest 50 per group are kept, 30 days)."""

    __tablename__ = "error_events"

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    group_id: Mapped[str] = mapped_column(ForeignKey("error_groups.group_id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    trace_id: Mapped[str] = mapped_column(String(32), default="")
    user_id: Mapped[str | None] = mapped_column(String(36))
    release: Mapped[str] = mapped_column(String(40), default="")
    where: Mapped[str] = mapped_column(String(300), default="")  # route, job or page
    device: Mapped[str] = mapped_column(String(120), default="")  # browser errors
    detail: Mapped[str] = mapped_column(Text, default="")  # stack trace, personal data masked


class PerfBucket(Base):
    """Timings for one thing in one time bucket (Week 14, D-080).

    kind: http ("GET /api/leads/{lead_id}"), job (a worker step), model (an AI call),
    vital (a page-load measure from browsers: LCP, INP, CLS, FCP, TTFB). Minute buckets
    (span 60) are kept 2 days, then rolled up into hours (span 3600), kept 30 days.
    `buckets` counts values per upper bound in HISTOGRAM_BOUNDS (app/ops/perf.py).
    """

    __tablename__ = "perf_buckets"

    start: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    span: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[float] = mapped_column(Float, default=0.0)
    maximum: Mapped[float] = mapped_column(Float, default=0.0)
    buckets: Mapped[list[int]] = mapped_column(JSON, default=list)
