"""The credit ledger. Append-only: this class can add entries and read them, nothing else."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select

from app.db.models import CreditEntry
from app.repositories.base import BusinessScopedRepository


class CreditRepository(BusinessScopedRepository[CreditEntry]):
    model = CreditEntry
    label = "Credit entry"

    def exists(self, key: str) -> bool:
        return (
            self.session.scalar(select(CreditEntry.entry_id).where(CreditEntry.idempotency_key == key))
            is not None
        )

    def for_lead(self, lead_id: str) -> list[CreditEntry]:
        return self.find(CreditEntry.lead_id == lead_id, order_by=[CreditEntry.created_at])

    def statement(self, user_id: str, start: datetime | None = None, limit: int = 200) -> list[CreditEntry]:
        where = [CreditEntry.user_id == user_id]
        if start is not None:
            where.append(CreditEntry.created_at >= start)
        return self.find(*where, order_by=[CreditEntry.created_at.desc()], limit=limit)

    def totals(self, start: datetime | None = None) -> dict[str, int]:
        """Points per person (net of reversals), since `start` or ever."""
        q = select(CreditEntry.user_id, func.coalesce(func.sum(CreditEntry.points), 0)).where(
            CreditEntry.business_id == self.business_id
        )
        if start is not None:
            q = q.where(CreditEntry.created_at >= start)
        return {uid: int(total) for uid, total in self.session.execute(q.group_by(CreditEntry.user_id)).all()}
