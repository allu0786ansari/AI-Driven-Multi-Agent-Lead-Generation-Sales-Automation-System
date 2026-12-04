"""The actions recorded in the audit log (D-042). One place, so the Audit page can filter by them."""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class AuditAction(StrEnum):
    LOGIN = "auth.login"
    LOGIN_FAILED = "auth.login_failed"
    PASSWORD_CHANGED = "auth.password_changed"
    SIGNED_OUT_EVERYWHERE = "auth.signed_out_everywhere"  # Week 11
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


# ------------------------------------------------------------ Week 10: reading the log

CATEGORIES: dict[str, tuple[str, str]] = {
    # key: (label, action prefix)
    "sign_in": ("Sign-ins", "auth."),
    "team": ("Team", "team."),
    "settings": ("Settings", "settings."),
    "catalog": ("Products", "catalog."),
    "leads": ("Leads", "lead."),
    "alerts": ("Alerts", "alerts."),
    "follow_ups": ("Follow-ups", "nurture."),
}

LABELS: dict[str, str] = {
    AuditAction.LOGIN: "Signed in",
    AuditAction.LOGIN_FAILED: "Failed sign-in",
    AuditAction.LOGIN_LOCKED: "Locked out",
    AuditAction.PASSWORD_CHANGED: "Changed own password",
    AuditAction.SIGNED_OUT_EVERYWHERE: "Signed out on all devices",
    AuditAction.USER_CREATED: "Person added",
    AuditAction.USER_UPDATED: "Person changed",
    AuditAction.USER_DEACTIVATED: "Person deactivated",
    AuditAction.USER_REACTIVATED: "Person reactivated",
    AuditAction.PASSWORD_RESET: "Password reset",
    AuditAction.REFERRAL_CODE_ROTATED: "New link code",
    AuditAction.LOGIN_UNLOCKED: "Unlocked",
    AuditAction.SETTINGS_CHANGED: "Settings changed",
    AuditAction.PRODUCT_CHANGED: "Product changed",
    AuditAction.CATALOG_IMPORTED: "Catalog imported",
    AuditAction.LEAD_ASSIGNED: "Lead given out",
    AuditAction.LEAD_ERASED: "Personal data erased",
    AuditAction.ALERT_PREFERENCES_CHANGED: "Alert settings changed",
    AuditAction.NURTURE_RUN: "Follow-ups run",
}

_FIELD = {"max_open_leads": "open-lead limit", "name": "name", "role": "role"}


def category_of(action: str) -> str:
    return next((key for key, (_, prefix) in CATEGORIES.items() if action.startswith(prefix)), "other")


def _value(v: Any) -> str:  # noqa: ANN401
    if v is None or v == "":
        return "none"
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, (list, dict)):
        return "updated"
    text = str(v)
    return text if len(text) <= 60 else text[:57] + "..."


def describe(
    action: str,
    actor: str,
    detail: dict[str, Any],
    target: str | None,
    section_titles: dict[str, str] | None = None,
) -> str:
    """One line in plain words, e.g. "Meena gave Priya's lead to Ravi" (the Audit page and its CSV)."""
    d = detail or {}
    who = target or d.get("email") or "someone"
    if action == AuditAction.LOGIN:
        return f"{actor} signed in"
    if action == AuditAction.LOGIN_FAILED:
        why = {"wrong password": "wrong password", "deactivated": "account switched off"}.get(
            d.get("reason"), ""
        )
        return f"Failed sign-in for {who}" + (f" ({why})" if why else "")
    if action == AuditAction.LOGIN_LOCKED:
        return f"{who} was locked out after {d.get('failures', 'several')} wrong passwords"
    if action == AuditAction.PASSWORD_CHANGED:
        return f"{actor} changed their own password"
    if action == AuditAction.SIGNED_OUT_EVERYWHERE:
        return f"{actor} signed out on all their devices"
    if action == AuditAction.USER_CREATED:
        role = "an admin" if d.get("role") == "admin" else "a salesperson"
        return f"{actor} added {d.get('email', who)} as {role}"
    if action == AuditAction.USER_UPDATED:
        parts = [
            f"{_FIELD.get(k, k)} {_value(v[0])} → {_value(v[1])}"
            for k, v in d.items()
            if isinstance(v, list) and len(v) == 2
        ]
        if d.get("leads_returned_to_queue"):
            parts.append(f"{d['leads_returned_to_queue']} open leads back to the queue")
        return f"{actor} changed {who}" + (f": {'; '.join(parts)}" if parts else "")
    if action == AuditAction.USER_DEACTIVATED:
        back = d.get("leads_returned_to_queue")
        return f"{actor} deactivated {who}" + (f"; {back} open leads went back to the queue" if back else "")
    if action == AuditAction.USER_REACTIVATED:
        return f"{actor} reactivated {who}"
    if action == AuditAction.PASSWORD_RESET:
        return f"{actor} reset {who}'s password"
    if action == AuditAction.REFERRAL_CODE_ROTATED:
        return f"{actor} gave {who} a new link code ({d.get('new', '?')})"
    if action == AuditAction.LOGIN_UNLOCKED:
        return f"{actor} unlocked {who}" + ("" if d.get("was_locked", True) else " (was not locked)")
    if action == AuditAction.SETTINGS_CHANGED:
        section = (section_titles or {}).get(str(target), str(target))
        changed = d.get("changed")
        if changed is None:  # entries from before Week 9 only named the section
            return f"{actor} changed {section}"
        if not changed:
            return f"{actor} saved {section} (no changes)"
        old, new = d.get("old") or {}, d.get("new") or {}
        if old or new:
            parts = [f"{k} {_value(old.get(k))} → {_value(new.get(k))}" for k in changed]
        else:
            parts = list(changed)
        return f"{actor} changed {section}: {'; '.join(parts)}"
    if action == AuditAction.PRODUCT_CHANGED:
        fields = d.get("fields")
        return f"{actor} {d.get('change', 'changed')} product {d.get('sku', '')}".rstrip() + (
            f" ({', '.join(fields)})" if fields else ""
        )
    if action == AuditAction.CATALOG_IMPORTED:
        return (
            f"{actor} imported {d.get('file') or 'a catalog file'}: {d.get('created', 0)} new, "
            f"{d.get('updated', 0)} changed"
        )
    if action == AuditAction.LEAD_ASSIGNED:
        lead = target or "a lead"
        to, previous = d.get("to"), d.get("previous")
        if to and previous:
            text = f"{actor} moved {lead} from {previous} to {to}"
        elif to:
            text = f"{actor} gave {lead} to {to}"
        else:
            text = f"{actor} put {lead} back in the queue" + (f" (was {previous})" if previous else "")
        return text + (f" - note: {d['note']}" if d.get("note") else "")
    if action == AuditAction.LEAD_ERASED:
        text = f"{actor} erased the personal data of {target or 'a lead'}"
        if d.get("reason") == "retention":  # Week 11: Settings -> Customer data
            text += f" (no activity for {d.get('months')} months)"
        return text
    if action == AuditAction.ALERT_PREFERENCES_CHANGED:
        email = "email on" if d.get("email_on") else "email off"
        telegram = "Telegram on" if d.get("telegram") else "Telegram off"
        return f"{actor} changed their alert settings ({email}, {telegram})"
    if action == AuditAction.NURTURE_RUN:
        return f"{actor} ran follow-ups now: {d.get('sent', 0)} sent"
    return f"{actor}: {action}"
