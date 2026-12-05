"""Who may do what (Week 7, D-041).

Routes never check a role by name; they ask for a Permission. Adding a role, or
moving a permission between roles, is a change to ROLE_PERMISSIONS only.
"""

from __future__ import annotations

from enum import StrEnum

from app.db.enums import Role


class Permission(StrEnum):
    # Leads and conversations
    LEADS_VIEW = "leads.view"  # the leads you own (Week 8: a salesperson sees only these)
    LEADS_VIEW_ALL = "leads.view_all"  # every lead, including the unassigned queue
    LEADS_WORK = "leads.work"  # reply, take over, change status, give feedback (on leads you can see)
    LEADS_ASSIGN = "leads.assign"  # give a lead to a salesperson, move it, put it back in the queue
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
    ANALYTICS_VIEW = "analytics.view"  # the whole business's numbers
    COSTS_VIEW = "costs.view"
    PERFORMANCE_OWN = "performance.own"  # your own results, credits and referral link
    PERFORMANCE_TEAM = "performance.team"  # every salesperson's results and credits
    # Running the system
    SYSTEM_VIEW = "system.view"  # webhook events, Meta feedback queue
    TEAM_MANAGE = "team.manage"
    AUDIT_VIEW = "audit.view"
    # Everyone
    NOTIFICATIONS = "notifications"
    # Week 14 (D-077): download everything the business holds, as a ZIP
    DATA_EXPORT = "data.export"


# Week 8 (D-045): a salesperson works in their own space - their leads, their results.
# The business's settings, analytics and other people's leads are for admins.
_SALESPERSON = frozenset(
    {
        Permission.LEADS_VIEW,
        Permission.LEADS_WORK,
        Permission.CATALOG_VIEW,
        Permission.TEMPLATES_VIEW,
        Permission.NOTIFICATIONS,
        Permission.PERFORMANCE_OWN,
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
