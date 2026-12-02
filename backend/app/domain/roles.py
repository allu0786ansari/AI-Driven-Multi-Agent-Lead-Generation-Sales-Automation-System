"""Who may do what (Week 7, D-041).

Routes never check a role by name; they ask for a Permission. Adding a role, or
moving a permission between roles, is a change to ROLE_PERMISSIONS only.
"""

from __future__ import annotations

from enum import StrEnum

from app.db.enums import Role


class Permission(StrEnum):
    # Leads and conversations
    LEADS_VIEW = "leads.view"
    LEADS_WORK = "leads.work"  # reply, take over, change status, give feedback
    LEADS_ERASE = "leads.erase"  # erase a customer's personal data
    # Catalog, templates, follow-ups
    CATALOG_VIEW = "catalog.view"
    CATALOG_MANAGE = "catalog.manage"
    TEMPLATES_VIEW = "templates.view"
    NURTURE_VIEW = "nurture.view"
    NURTURE_RUN = "nurture.run"
    # Business settings
    SETTINGS_VIEW = "settings.view"
    SETTINGS_MANAGE = "settings.manage"
    # Reports
    ANALYTICS_VIEW = "analytics.view"
    COSTS_VIEW = "costs.view"
    # Running the system
    SYSTEM_VIEW = "system.view"  # webhook events, Meta feedback queue
    TEAM_MANAGE = "team.manage"
    AUDIT_VIEW = "audit.view"
    # Everyone
    NOTIFICATIONS = "notifications"


_SALESPERSON = frozenset(
    {
        Permission.LEADS_VIEW,
        Permission.LEADS_WORK,
        Permission.CATALOG_VIEW,
        Permission.TEMPLATES_VIEW,
        Permission.NURTURE_VIEW,
        Permission.SETTINGS_VIEW,
        Permission.ANALYTICS_VIEW,
        Permission.NOTIFICATIONS,
    }
)

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),  # everything
    Role.SALESPERSON: _SALESPERSON,
}

ROLE_LABELS: dict[Role, str] = {Role.ADMIN: "Admin", Role.SALESPERSON: "Salesperson"}


def permissions_of(role: Role | str) -> frozenset[Permission]:
    try:
        return ROLE_PERMISSIONS[Role(role)]
    except ValueError:
        return frozenset()  # an unknown role may do nothing
