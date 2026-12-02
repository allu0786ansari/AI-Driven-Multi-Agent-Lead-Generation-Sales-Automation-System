"""Businesses (tenants)."""

from __future__ import annotations

from app.db.models import Business
from app.repositories.base import Repository


class BusinessRepository(Repository[Business]):
    model = Business
    label = "Business"

    def first_active(self) -> Business | None:
        """The business of a one-shop installation (the earliest one, if there are several)."""
        return self.first(Business.is_active.is_(True), order_by=[Business.created_at])
