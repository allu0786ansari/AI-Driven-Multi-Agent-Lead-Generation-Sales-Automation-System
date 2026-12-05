"""Team members of one business."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import Role
from app.db.models import User
from app.domain.email import normalize_email
from app.repositories.base import BusinessScopedRepository


class UserRepository(BusinessScopedRepository[User]):
    model = User
    label = "Team member"

    @staticmethod
    def find_for_login(session: Session, email: str) -> User | None:
        """Sign-in happens before we know the business, so this one lookup is not scoped.

        Emails are unique across the whole installation, so it finds at most one person.
        """
        return session.scalar(select(User).where(User.email == normalize_email(email)))

    @staticmethod
    def email_taken(session: Session, email: str) -> bool:
        return UserRepository.find_for_login(session, email) is not None

    def team(self) -> list[User]:
        """Admins first, then by name/email; deactivated people last."""
        return self.find(
            User.deleted_at.is_(None),  # Week 14: deleted accounts stay only as records
            order_by=[User.is_active.desc(), User.role, User.name, User.email],
        )

    def active_admin_count(self) -> int:
        return self.count(User.role == Role.ADMIN, User.is_active.is_(True))

    def active_salespeople(self) -> list[User]:
        return self.find(User.role == Role.SALESPERSON, User.is_active.is_(True), order_by=[User.created_at])
