"""Numbers for the Analytics page (spec 3.2: GET /api/analytics/summary and /costs).

The work is done by the query classes in app/analytics/queries.py (Week 10, D-056);
these two functions are the stable entry points the API and the tests use.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.analytics.queries import CostReport, SummaryReport


def summary(
    session: Session, business_id: str, days: int = 30, now: datetime | None = None
) -> dict[str, Any]:
    return SummaryReport(session, business_id, days, now).run()


def costs(session: Session, business_id: str, days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    return CostReport(session, business_id, days, now).run()
