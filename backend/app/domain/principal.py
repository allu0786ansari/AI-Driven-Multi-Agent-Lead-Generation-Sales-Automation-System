"""The person (or the system) doing something - passed to every service call that changes data."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.db.enums import Role
from app.domain.errors import PermissionDenied
from app.domain.roles import Permission, permissions_of

SYSTEM = "system"


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is acting, for which business, and what they may do.

    Immutable, so a service cannot widen what the caller is allowed to do.
    `email` is the label written into activity and audit records.
    """

    business_id: str
    user_id: str | None
    email: str
    role: Role | None
    name: str = ""
    permissions: frozenset[Permission] = field(default=frozenset(), compare=False, repr=False)

    @classmethod
    def for_user(
        cls, *, user_id: str, business_id: str, email: str, role: Role | str, name: str = ""
    ) -> Principal:
        role = Role(role)
        return cls(business_id, user_id, email, role, name, permissions_of(role))

    @classmethod
    def system(cls, business_id: str) -> Principal:
        """The worker, webhooks and scripts: allowed everything, recorded as "system"."""
        return cls(business_id, None, SYSTEM, None, "System", frozenset(Permission))

    @property
    def is_system(self) -> bool:
        return self.user_id is None

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    @property
    def label(self) -> str:
        return self.email

    def can(self, permission: Permission) -> bool:
        return permission in self.permissions

    def require(self, permission: Permission) -> None:
        if not self.can(permission):
            raise PermissionDenied("Your role does not allow this. Ask an admin.")
