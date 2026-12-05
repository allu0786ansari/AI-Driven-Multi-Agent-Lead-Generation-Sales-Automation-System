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
    # Week 13: accounts by email (D-072)
    INVITE_SENT = "team.invite_sent"  # also a resend
    INVITE_CANCELLED = "team.invite_cancelled"
    INVITE_ACCEPTED = "auth.invite_accepted"  # the person chose their password from the email link
    RESET_EMAIL_SENT = "team.reset_email_sent"  # an admin sent someone a reset code
    RESET_REQUESTED = "auth.reset_requested"  # "Forgot password?" for an existing account
    PASSWORD_RESET_BY_CODE = "auth.password_reset_by_code"
    RESET_CODE_BLOCKED = "auth.reset_code_blocked"  # too many wrong codes: that code stops working
    EMAIL_CHANGE_REQUESTED = "auth.email_change_requested"
    EMAIL_CHANGED = "auth.email_changed"
    PROFILE_CHANGED = "auth.profile_changed"  # own name
    EMAIL_VERIFIED = "auth.email_verified"  # confirmed an address that was never proven
    LEAD_EXPORTED = "lead.exported"  # a copy of a customer's data was downloaded (right of access)
    # Week 14: sessions (D-078), profile and accounts (D-076, D-077), error tracking (D-079)
    SESSION_ENDED = "auth.session_ended"  # signed out one of your own devices
    OTHER_SESSIONS_ENDED = "auth.other_sessions_ended"  # every device but this one
    SESSION_ENDED_BY_ADMIN = "team.session_ended"
    SESSIONS_ENDED_BY_ADMIN = "team.sessions_ended"  # all of someone's devices
    MY_DATA_EXPORTED = "auth.data_exported"  # a person downloaded the data held about them
    ACCOUNT_DELETED = "auth.account_deleted"  # a person deleted their own account
    USER_DELETED = "team.user_deleted"  # an admin deleted someone's account
    BUSINESS_EXPORTED = "settings.business_exported"  # all the business's data, as a ZIP
    ERROR_STATUS_CHANGED = "system.error_status"  # an error marked resolved, ignored or reopened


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
    "system": ("System", "system."),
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
    AuditAction.INVITE_SENT: "Invitation sent",
    AuditAction.INVITE_CANCELLED: "Invitation cancelled",
    AuditAction.INVITE_ACCEPTED: "Invitation accepted",
    AuditAction.RESET_EMAIL_SENT: "Reset code sent",
    AuditAction.RESET_REQUESTED: "Asked for a reset code",
    AuditAction.PASSWORD_RESET_BY_CODE: "Password reset by code",
    AuditAction.RESET_CODE_BLOCKED: "Reset code blocked",
    AuditAction.EMAIL_CHANGE_REQUESTED: "Asked to change email",
    AuditAction.EMAIL_CHANGED: "Email changed",
    AuditAction.PROFILE_CHANGED: "Changed own name",
    AuditAction.EMAIL_VERIFIED: "Email confirmed",
    AuditAction.LEAD_EXPORTED: "Customer data downloaded",
    AuditAction.SESSION_ENDED: "Signed out a device",
    AuditAction.OTHER_SESSIONS_ENDED: "Signed out other devices",
    AuditAction.SESSION_ENDED_BY_ADMIN: "Device signed out by an admin",
    AuditAction.SESSIONS_ENDED_BY_ADMIN: "All devices signed out by an admin",
    AuditAction.MY_DATA_EXPORTED: "Own data downloaded",
    AuditAction.ACCOUNT_DELETED: "Own account deleted",
    AuditAction.USER_DELETED: "Account deleted",
    AuditAction.BUSINESS_EXPORTED: "All business data exported",
    AuditAction.ERROR_STATUS_CHANGED: "Error status changed",
}

_PROFILE_FIELD = {"name": "name", "phone": "phone", "job_title": "job title", "theme": "theme"}
_FIELD = {"max_open_leads": "open-lead limit", "name": "name", "role": "role", "email_address": "email"}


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
    if action == AuditAction.INVITE_SENT:
        again = " again" if d.get("resend") else ""
        return f"{actor} sent {who} an invitation{again} by email"
    if action == AuditAction.INVITE_CANCELLED:
        return f"{actor} cancelled {who}'s invitation"
    if action == AuditAction.INVITE_ACCEPTED:
        return f"{actor} accepted the invitation and chose a password"
    if action == AuditAction.RESET_EMAIL_SENT:
        return f"{actor} sent {who} a password reset code by email"
    if action == AuditAction.RESET_REQUESTED:
        return f"{actor} asked for a password reset code"
    if action == AuditAction.PASSWORD_RESET_BY_CODE:
        return f"{actor} reset their password with a code sent by email"
    if action == AuditAction.RESET_CODE_BLOCKED:
        return f"{who}'s reset code stopped working after {d.get('attempts', 'several')} wrong tries"
    if action == AuditAction.EMAIL_CHANGE_REQUESTED:
        return f"{actor} asked to change their email to {d.get('new_email', 'a new address')}"
    if action == AuditAction.EMAIL_CHANGED:
        return f"{actor} changed their email from {d.get('old', '?')} to {d.get('new', '?')}"
    if action == AuditAction.LEAD_EXPORTED:
        return f"{actor} downloaded the data of {target or 'a lead'} (a copy for the customer)"
    if action == AuditAction.EMAIL_VERIFIED:
        return f"{actor} confirmed their email {d.get('email', '')}".rstrip()
    if action == AuditAction.PROFILE_CHANGED:
        if "changes" in d:  # Week 14: several profile fields
            parts = [
                f"{_PROFILE_FIELD.get(k, k)} {_value(v.get('old'))} → {_value(v.get('new'))}"
                for k, v in d["changes"].items()
            ]
            return f"{actor} changed their profile: " + "; ".join(parts)
        return f"{actor} changed their name: {_value(d.get('old'))} → {_value(d.get('new'))}"
    if action == AuditAction.SESSION_ENDED:
        return f"{actor} signed out {d.get('device', 'a device')}"
    if action == AuditAction.OTHER_SESSIONS_ENDED:
        return f"{actor} signed out {d.get('count', 'all')} other device(s)"
    if action == AuditAction.SESSION_ENDED_BY_ADMIN:
        return f"{actor} signed {who} out of {d.get('device', 'a device')}"
    if action == AuditAction.SESSIONS_ENDED_BY_ADMIN:
        return f"{actor} signed {who} out on all their devices"
    if action == AuditAction.MY_DATA_EXPORTED:
        return f"{actor} downloaded the data held about them"
    if action == AuditAction.ACCOUNT_DELETED:
        return f"{actor} deleted their own account"
    if action == AuditAction.USER_DELETED:
        return f"{actor} deleted the account of {d.get('name') or who}"
    if action == AuditAction.BUSINESS_EXPORTED:
        return f"{actor} exported all the business's data"
    if action == AuditAction.ERROR_STATUS_CHANGED:
        return f"{actor} marked an error as {d.get('status', '?')}: {d.get('message', '')}".rstrip(": ")
    if action == AuditAction.NURTURE_RUN:
        return f"{actor} ran follow-ups now: {d.get('sent', 0)} sent"
    return f"{actor}: {action}"
