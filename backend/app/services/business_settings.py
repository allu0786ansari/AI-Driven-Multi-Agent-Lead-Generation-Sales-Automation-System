"""Settings sections for the business profile, messaging, rates, templates and alerts (Week 9).

Read them with `<SECTION>.load(session, business_id)`; an admin saves them with
`.save(session, principal, value)` (through the API). Defaults come from .env.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Business
from app.domain.business_settings import (
    AlertRouting,
    BusinessProfile,
    MessagingSettings,
    RateCard,
    TemplateList,
    default_templates,
)
from app.domain.errors import NotFound
from app.services.settings_store import SettingsSection


class BusinessProfileSection(SettingsSection[BusinessProfile]):
    """Kept on the `businesses` row (the name was set when the first admin was created)."""

    def load_raw(self, session: Session, business_id: str) -> dict[str, Any] | None:
        business = session.get(Business, business_id)
        if business is None:
            raise NotFound("Business not found")
        name = business.business_name.strip() or get_settings().business_name
        return {"business_name": name, "product_category": business.product_category or ""}

    def store_raw(self, session: Session, business_id: str, value: dict[str, Any]) -> None:
        business = session.get(Business, business_id)
        if business is None:
            raise NotFound("Business not found")
        business.business_name = value["business_name"]
        business.product_category = value["product_category"]
        session.flush()

    def is_saved(self, session: Session, business_id: str) -> bool:  # noqa: ARG002
        return True  # always on the business row


def _templates_default() -> TemplateList:
    s = get_settings()
    return TemplateList(templates=default_templates(s.template_lead_form_welcome, s.template_language))


BUSINESS: SettingsSection[BusinessProfile] = BusinessProfileSection(
    "business", BusinessProfile, title="Business", default=lambda: BusinessProfile(business_name="our store")
)
MESSAGING: SettingsSection[MessagingSettings] = SettingsSection(
    "messaging",
    MessagingSettings,
    title="Replies, lead forms and comments",
    default=lambda: MessagingSettings.from_env(get_settings()),
)
RATES: SettingsSection[RateCard] = SettingsSection(
    "rates", RateCard, title="WhatsApp message prices", default=lambda: RateCard.from_env(get_settings())
)
TEMPLATES: SettingsSection[TemplateList] = SettingsSection(
    "templates", TemplateList, title="WhatsApp templates", default=_templates_default
)
ALERTS: SettingsSection[AlertRouting] = SettingsSection("alerts", AlertRouting, title="Who gets alerts")


def business_name(session: Session, business_id: str) -> str:
    """The name the assistant uses for the business."""
    return BUSINESS.load(session, business_id).business_name
