"""The public privacy notice (Week 13, D-074): /privacy in the dashboard, and the link for Meta's
lead forms. Open without signing in - it is for customers."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.auth.deps import Db
from app.privacy import PrivacyNotice, notice

router = APIRouter(prefix="/api/privacy", tags=["privacy"])


@router.get("", response_model=PrivacyNotice)
def privacy_notice(db: Db) -> PrivacyNotice:
    found = notice(db)
    if found is None:
        raise HTTPException(status_code=404, detail="No business is set up yet")
    return found
