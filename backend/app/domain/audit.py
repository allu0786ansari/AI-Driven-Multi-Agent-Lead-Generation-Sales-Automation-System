"""The actions recorded in the audit log (D-042). One place, so the Audit page can filter by them."""

from __future__ import annotations

from enum import StrEnum


class AuditAction(StrEnum):
    LOGIN = "auth.login"
    LOGIN_FAILED = "auth.login_failed"
    PASSWORD_CHANGED = "auth.password_changed"
    USER_CREATED = "team.user_created"
    USER_UPDATED = "team.user_updated"  # name or role
    USER_DEACTIVATED = "team.user_deactivated"
    USER_REACTIVATED = "team.user_reactivated"
    PASSWORD_RESET = "team.password_reset"
    SETTINGS_CHANGED = "settings.changed"
    PRODUCT_CHANGED = "catalog.product_changed"
    LEAD_ERASED = "lead.erased"
    NURTURE_RUN = "nurture.run"
