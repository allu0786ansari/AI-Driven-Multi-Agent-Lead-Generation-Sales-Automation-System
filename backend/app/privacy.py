"""The privacy notice and the customer's copy of their data (Week 13, D-074).

India's Digital Personal Data Protection Act, 2023 and its Rules (notified 13 November 2025;
most duties apply from 13 May 2027) ask a business to tell people, in plain words and apart from
other terms: what personal data it processes and why, how to withdraw consent as easily as it
was given, how to use their rights (access, correction, erasure, nominating someone, grievances
answered within 90 days), and that they can complain to the Data Protection Board of India.
Meta's lead forms also need a privacy policy link.

`notice()` writes that notice from what this installation really does (its settings), with the
business's privacy contact from Settings -> Privacy notice. It is a starting point for the
business and its lawyer, not legal advice. `customer_copy()` is everything held about one
customer (the right of access), as the admin's "Download their data" on the lead page.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Business, BusinessSetting, ConsentEvent, Lead, LeadActivity, Message
from app.domain.email import EmailProblem, validate_email
from app.services.settings_store import SettingsSection

DPDP_LINK = "https://www.dpb.gov.in"


class PrivacyContact(BaseModel):
    """Settings -> Privacy notice: who people contact about their data."""

    contact_name: str = Field(default="", max_length=120)  # the person who answers (grievance officer)
    contact_email: str = Field(default="", max_length=254)
    contact_phone: str = Field(default="", max_length=40)
    postal_address: str = Field(default="", max_length=500)
    extra: str = Field(default="", max_length=4000)  # anything the business adds, shown at the end

    @field_validator("contact_email")
    @classmethod
    def _email(cls, v: str) -> str:
        if not v.strip():
            return ""
        try:
            return validate_email(v)
        except EmailProblem as exc:
            raise ValueError(str(exc)) from exc


SECTION: SettingsSection[PrivacyContact] = SettingsSection("privacy", PrivacyContact, title="Privacy notice")


class NoticeSection(BaseModel):
    title: str
    paragraphs: list[str] = []
    bullets: list[str] = []


class PrivacyNotice(BaseModel):
    business_name: str
    updated_on: date
    contact: PrivacyContact
    ready: bool  # a way to reach the business is filled in
    sections: list[NoticeSection]


def _business(session: Session, business_id: str | None) -> Business | None:
    q = select(Business).where(Business.is_active.is_(True)).order_by(Business.created_at)
    if business_id:
        q = select(Business).where(Business.business_id == business_id)
    return session.scalars(q).first()


def notice(session: Session, business_id: str | None = None) -> PrivacyNotice | None:
    from app.nurture.config import SECTION as NURTURE
    from app.ops.retention import SECTION as RETENTION

    business = _business(session, business_id)
    if business is None:
        return None
    s = get_settings()
    name = business.business_name or "We"
    contact = SECTION.load(session, business.business_id)
    retention = RETENTION.load(session, business.business_id)
    nurture = NURTURE.load(session, business.business_id)
    row = session.get(BusinessSetting, (business.business_id, SECTION.key))
    updated = row.updated_at if row is not None else None

    keep = (
        f"We delete your personal details after {retention.erase_inactive_after_months} months without "
        "any contact from you"
        + (" (if you bought from us, we keep the record of that sale)." if retention.keep_buyers else ".")
        if retention.erase_inactive_after_months
        else "We keep your details while we may still help you, and delete them when you ask us to."
    )
    reach = [x for x in (contact.contact_name, contact.contact_email, contact.contact_phone) if x]
    how_to_reach = ", ".join(reach) if reach else "the business, using the messaging app you wrote to us on"

    purposes = [
        "To answer your questions and send you product details and prices.",
        "To pass your enquiry to one of our salespeople, who may contact you about it.",
    ]
    if nurture.enabled:
        purposes.append(
            "To send you reminders and offers on WhatsApp - only if you agreed. "
            "You can stop them at any time."
        )
    purposes.append("To see which of our ads and posts bring enquiries (in totals, not about you alone).")
    if s.meta_feedback_enabled:
        purposes.append("To tell Meta which ad enquiries became sales, so our ads reach the right people.")

    shared = [
        "Our staff: each salesperson sees only the customers given to them.",
        "Meta (WhatsApp, Instagram, Facebook), which carries the messages between us.",
        "The companies that run our server and email, under our instructions.",
    ]
    if s.offsite_backup != "off":
        shared.append("Our backup storage provider, which only receives encrypted copies it cannot read.")
    shared.append("Nobody else, unless the law requires it. We don't sell your data.")

    sections = [
        NoticeSection(
            title="Who we are",
            paragraphs=[
                f"{name} uses Lead desk to answer the messages you send us on WhatsApp, Instagram and "
                "Facebook Messenger, your comments on our posts and ads, and our enquiry forms. "
                "This notice explains what we keep about you, why, and what you can ask us to do.",
            ],
        ),
        NoticeSection(
            title="What we keep",
            bullets=[
                "Your name or profile name, and your phone number if you write on WhatsApp or fill in "
                "a form.",
                "The Instagram or Facebook account ID that Meta gives us for your messages.",
                "Your messages and comments to us, and our replies.",
                "What you tell us about what you need: product, quantity, budget, city, when you'd buy.",
                "Which ad or post you came from.",
                "Whether you agreed to reminders and offers, or asked us to stop.",
            ],
        ),
        NoticeSection(title="Why", bullets=purposes),
        NoticeSection(
            title="How replies are written",
            paragraphs=[
                "Our first replies are written by an automatic assistant using our product list. Prices and "
                "stock always come from our records. A person from our team can see the conversation and "
                "take over at any time - just ask for one.",
            ],
        ),
        NoticeSection(title="Who sees it", bullets=shared),
        NoticeSection(title="How long we keep it", paragraphs=[keep]),
        NoticeSection(
            title="Your choices and rights",
            bullets=[
                'Stop reminders and offers at any time: reply "STOP". Reply "START" to get them again.',
                "Ask for a copy of what we keep about you.",
                "Ask us to correct it, or to delete it.",
                "Withdraw your consent, as easily as you gave it.",
                "Name someone to act for you if you can't.",
                f"Write to {how_to_reach}. We answer within 90 days at the latest.",
                "If you are not satisfied with our answer, you can complain to the Data Protection Board "
                f"of India ({DPDP_LINK}).",
            ],
        ),
        NoticeSection(
            title="How we protect it",
            paragraphs=[
                "Your data is sent over encrypted connections, only our staff can see it, each person "
                "only what their role needs, every access to settings and data is recorded, and "
                "backups are encrypted.",
            ],
        ),
    ]
    contact_lines = [x for x in (contact.contact_name, contact.contact_email, contact.contact_phone,
                                 contact.postal_address) if x]  # fmt: skip
    if contact_lines:
        sections.append(NoticeSection(title="Contact", paragraphs=contact_lines))
    if contact.extra.strip():
        sections.append(
            NoticeSection(
                title="More from us", paragraphs=[p for p in contact.extra.split("\n\n") if p.strip()]
            )
        )
    return PrivacyNotice(
        business_name=business.business_name,
        updated_on=(updated.date() if updated else business.created_at.date()),
        contact=contact,
        ready=bool(contact.contact_email or contact.contact_phone),
        sections=sections,
    )


def _row(obj: Any, skip: tuple[str, ...] = ()) -> dict[str, Any]:  # noqa: ANN401
    out: dict[str, Any] = {}
    for attr in inspect(obj).mapper.column_attrs:
        if attr.key in skip:
            continue
        value = getattr(obj, attr.key)
        if hasattr(value, "isoformat"):
            value = value.isoformat()
        elif value is not None and not isinstance(value, (str, int, float, bool, dict, list)):
            value = str(value)  # Decimal and the like
        out[attr.key] = value
    return out


def customer_copy(session: Session, lead: Lead) -> dict[str, Any]:
    """Everything held about one customer: the lead, the conversation, consent and history."""
    messages = session.scalars(
        select(Message).where(Message.lead_id == lead.lead_id).order_by(Message.timestamp)
    ).all()
    consent = session.scalars(
        select(ConsentEvent).where(ConsentEvent.lead_id == lead.lead_id).order_by(ConsentEvent.timestamp)
    ).all()
    activity = session.scalars(
        select(LeadActivity).where(LeadActivity.lead_id == lead.lead_id).order_by(LeadActivity.created_at)
    ).all()
    return {
        "about": "Everything this business keeps about you in Lead desk, as of the time of export.",
        "customer": _row(lead, skip=("business_id",)),
        "messages": [
            _row(m, skip=("business_id", "lead_id", "idempotency_key", "payload", "sent_by_user_id"))
            for m in messages
        ],
        "consent": [_row(c, skip=("business_id", "lead_id")) for c in consent],
        "history": [_row(a, skip=("business_id", "lead_id", "actor_user_id")) for a in activity],
    }
