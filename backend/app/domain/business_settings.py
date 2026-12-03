"""Business settings an admin changes in the dashboard (Week 9, D-049).

Pure models: what a valid value is, and the default. Until an admin saves a
section, its default comes from `.env`, so an upgraded installation behaves
exactly as before. Secrets (tokens, SMTP password) are never here: they stay in
`.env`.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.db.enums import NotificationKind, PricingCategory

TEMPLATE_NAME = r"^[a-z0-9_]{1,512}$"  # Meta's rule for template names
LANGUAGE = r"^[a-z]{2,3}(_[A-Z]{2})?$"  # en, hi, ta, en_US, pt_BR
_PARAM = re.compile(r"\{\{\s*(\d+)\s*\}\}")


# ----------------------------------------------------------------- business


class BusinessProfile(BaseModel):
    """Who the assistant speaks for. Kept on the `businesses` row, shown everywhere."""

    business_name: str = Field(min_length=1, max_length=255)
    product_category: str = Field(default="", max_length=255)

    @field_validator("business_name", "product_category")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def _named(self) -> BusinessProfile:
        if not self.business_name:
            raise ValueError("business_name must not be blank")
        return self


# ---------------------------------------------------------------- messaging


class MessagingSettings(BaseModel):
    """How the assistant writes, and the lead-form and comment behaviour."""

    reply_max_words: int = Field(default=90, ge=30, le=300)
    template_language: str = Field(default="en", pattern=LANGUAGE)
    lead_form_template: str = Field(default="lead_form_welcome", pattern=TEMPLATE_NAME)
    # Field names in the Meta lead form (the "key" of each custom question).
    lead_form_optin_field: str = Field(default="whatsapp_opt_in", min_length=1, max_length=100)
    lead_form_product_field: str = Field(default="product_interest", min_length=1, max_length=100)
    # The consent wording shown on the form; recorded with each opt-in.
    lead_form_optin_wording: str = Field(
        default=(
            "Yes, the business may contact me on WhatsApp at this number about my enquiry "
            "and related offers. I can reply STOP at any time."
        ),
        min_length=5,
        max_length=500,
    )
    comment_public_reply: bool = True
    comment_public_reply_text: str = Field(default="Thanks! We've sent you a message 😊", max_length=300)
    comment_hide_spam: bool = True

    @model_validator(mode="after")
    def _public_reply_text(self) -> MessagingSettings:
        if self.comment_public_reply and not self.comment_public_reply_text.strip():
            raise ValueError("comment_public_reply_text is needed when public replies are on")
        return self

    @classmethod
    def from_env(cls, s: Any) -> MessagingSettings:  # noqa: ANN401 - app.config.Settings
        return cls(
            reply_max_words=min(max(s.reply_max_words, 30), 300),
            template_language=s.template_language,
            lead_form_template=s.template_lead_form_welcome,
            lead_form_optin_field=s.leadform_optin_field,
            lead_form_product_field=s.leadform_product_field,
            lead_form_optin_wording=s.leadform_optin_wording,
            comment_public_reply=s.comment_public_reply,
            comment_public_reply_text=s.comment_public_reply_text,
            comment_hide_spam=s.comment_hide_spam,
        )


# -------------------------------------------------------------------- rates


class RateCard(BaseModel):
    """What Meta charges per delivered WhatsApp message, by category (INR, before tax).

    Used for the cost estimate recorded with each message when it is queued; a
    change applies to messages from then on. Meta's invoice is the real figure.
    """

    marketing: Decimal = Field(default=Decimal("0.8631"), ge=0, le=100, max_digits=8, decimal_places=4)
    utility: Decimal = Field(default=Decimal("0.12"), ge=0, le=100, max_digits=8, decimal_places=4)
    service: Decimal = Field(default=Decimal("0.12"), ge=0, le=100, max_digits=8, decimal_places=4)
    currency: Literal["INR"] = "INR"
    note: str = Field(default="", max_length=200)  # e.g. "Meta rate card, India, 1 Oct 2026"

    def rate(self, category: PricingCategory) -> Decimal:
        return {
            PricingCategory.MARKETING: self.marketing,
            PricingCategory.UTILITY: self.utility,
            PricingCategory.SERVICE: self.service,
        }.get(category, Decimal("0"))

    @classmethod
    def from_env(cls, s: Any) -> RateCard:  # noqa: ANN401
        def q(v: float) -> Decimal:
            return Decimal(str(v)).quantize(Decimal("0.0001"))

        return cls(
            marketing=q(s.wa_rate_marketing_inr),
            utility=q(s.wa_rate_utility_inr),
            service=q(s.wa_rate_service_inr),
        )


# ---------------------------------------------------------------- templates


class WhatsAppTemplate(BaseModel):
    """A template the business submitted to Meta, as it was submitted.

    Meta approves templates, not this system. The list says which templates exist,
    so the dashboard can show their text, count their {{n}} values and warn when
    the lead form or a follow-up uses one that is not here (or not approved).
    """

    name: str = Field(pattern=TEMPLATE_NAME)
    language: str = Field(default="en", pattern=LANGUAGE)
    category: Literal["marketing", "utility"] = "marketing"
    body: str = Field(min_length=1, max_length=1024)

    @property
    def param_count(self) -> int:
        return len(set(_PARAM.findall(self.body)))

    @model_validator(mode="after")
    def _numbered(self) -> WhatsAppTemplate:
        numbers = sorted({int(n) for n in _PARAM.findall(self.body)})
        if numbers and numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"template {self.name}: values must be numbered {{{{1}}}}, {{{{2}}}}, ... in order"
            )
        return self


def default_templates(
    lead_form_template: str = "lead_form_welcome", language: str = "en"
) -> list[WhatsAppTemplate]:
    """The templates drafted in docs/meta_setup.md section 4."""
    bodies = {
        lead_form_template: (
            "Hi {{1}}, thanks for your interest in {{2}}! I'm the assistant for <Business Name>. "
            "I can share prices, offers and delivery details right here on WhatsApp. "
            "What would you like to know?"
        ),
        "nurture_followup_1": (
            "Hi {{1}}, just checking in about {{2}}. Do you have any questions I can answer?"
        ),
        "nurture_offer": "Hi {{1}}, {{2}} is still available and we have a special offer this week: {{3}}.",
        "nurture_last_check": (
            "Hi {{1}}, this is our last reminder about {{2}}. If you're still interested, just reply."
        ),
    }
    return [WhatsAppTemplate(name=n, language=language, body=b) for n, b in bodies.items()]


class TemplateList(BaseModel):
    templates: list[WhatsAppTemplate] = Field(default_factory=default_templates, max_length=100)

    @model_validator(mode="after")
    def _unique(self) -> TemplateList:
        seen = [(t.name, t.language) for t in self.templates]
        if len(seen) != len(set(seen)):
            raise ValueError("each template name can be listed once per language")
        return self

    def find(self, name: str) -> WhatsAppTemplate | None:
        return next((t for t in self.templates if t.name == name), None)


# ------------------------------------------------------------------- alerts

ALERT_KINDS: tuple[NotificationKind, ...] = (
    NotificationKind.HOT_LEAD,
    NotificationKind.HANDOFF,
    NotificationKind.CUSTOMER_REPLIED,
    NotificationKind.MESSAGE_FAILED,
    NotificationKind.LEAD_ASSIGNED,
)


class AlertRouting(BaseModel):
    """Who is sent each alert by email / Telegram (the dashboard always shows them; D-050).

    - An alert about a lead someone owns goes to that owner.
    - An alert about a lead nobody owns goes to every active admin.
    - `admins_copy`: kinds that also go to the admins when someone owns the lead.
    - The shop's own address in .env (ALERT_EMAIL_TO / TELEGRAM_CHAT_ID), if set,
      gets everything, only the unowned leads' alerts, or nothing.
    Each person also chooses, on their own page, which kinds they want and where.
    """

    admins_copy: list[NotificationKind] = Field(default_factory=list)
    shop_address: Literal["all", "unowned", "off"] = "all"

    @field_validator("admins_copy")
    @classmethod
    def _known(cls, v: list[NotificationKind]) -> list[NotificationKind]:
        return sorted(set(v))
