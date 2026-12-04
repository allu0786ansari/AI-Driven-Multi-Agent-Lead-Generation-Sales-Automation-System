"""The test mailbox (Week 13, D-070): account emails that were not sent because email is not set up.

Only when `mailbox_enabled()` - outside production with no SMTP_HOST, or TEST_MAILBOX=true, and
never with live Meta. It is deliberately open without signing in: the person reading it is
usually signed out (a forgotten password). Otherwise every route here answers 404.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.auth.deps import Db
from app.db.base import utcnow
from app.db.models import OutboundEmail
from app.mail.outbox import mailbox_enabled

router = APIRouter(prefix="/api/mailbox", tags=["mailbox"])


class MailOut(BaseModel):
    email_id: str
    to: str
    subject: str
    purpose: str
    created_at: datetime
    text: str


@router.get("", response_model=list[MailOut])
def mailbox(db: Db, to: str = "") -> list[MailOut]:
    """The newest 50 emails of the last day that were kept instead of sent; `to` filters by address."""
    if not mailbox_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    q = (
        select(OutboundEmail)
        .where(OutboundEmail.status == "logged", OutboundEmail.created_at > utcnow() - timedelta(days=1))
        .order_by(OutboundEmail.created_at.desc())
        .limit(50)
    )
    if to.strip():
        q = q.where(OutboundEmail.to_address == to.strip().lower())
    return [
        MailOut(
            email_id=m.email_id,
            to=m.to_address,
            subject=m.subject,
            purpose=m.purpose,
            created_at=m.created_at,
            text=m.body_text,
        )
        for m in db.scalars(q)
    ]
