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
    LEAD_ASSIGNED = "lead.assigned"  # Week 8: given to / moved between / taken from a salesperson
    REFERRAL_CODE_ROTATED = "team.referral_code_rotated"
    NURTURE_RUN = "nurture.run"
    # Week 9
    LOGIN_LOCKED = "auth.login_locked"  # too many wrong passwords: that email is locked for a while
    LOGIN_UNLOCKED = "team.login_unlocked"  # an admin cleared a lock
    ALERT_PREFERENCES_CHANGED = "alerts.preferences_changed"  # someone changed their own alert settings
    CATALOG_IMPORTED = "catalog.imported"
