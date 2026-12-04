"""Every settings section of a business, in the order the dashboard shows them (D-049)."""

from __future__ import annotations

from app.analytics.baseline import SECTION as BASELINE
from app.catalog.links import SECTION as CONTENT_LINKS
from app.nurture.config import SECTION as NURTURE
from app.ops.retention import SECTION as RETENTION
from app.privacy import SECTION as PRIVACY
from app.qualify.config import SECTION as QUALIFICATION
from app.services.assignment import SECTION as ASSIGNMENT
from app.services.business_settings import ALERTS, BUSINESS, MESSAGING, RATES, TEMPLATES
from app.services.settings_store import SettingsRegistry

SETTINGS = SettingsRegistry(
    [
        BUSINESS,
        QUALIFICATION,
        ASSIGNMENT,
        NURTURE,
        MESSAGING,
        TEMPLATES,
        RATES,
        ALERTS,
        CONTENT_LINKS,
        RETENTION,
        PRIVACY,
        BASELINE,
    ]
)
