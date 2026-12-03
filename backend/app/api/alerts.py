"""Your own alert settings (Week 9, D-050): GET/PUT /api/me/alerts, POST /api/me/alerts/test."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.alerts.senders import channels_available
from app.auth.deps import CurrentPrincipal, allow
from app.config import get_settings
from app.db.session import get_db
from app.domain.roles import Permission
from app.services.alert_routing import AlertPreferences, AlertPreferenceService

router = APIRouter(prefix="/api/me/alerts", tags=["alerts"])


class AlertSettingsOut(AlertPreferences):
    email: str  # where email alerts go: your sign-in address
    mode: str  # log | live (ALERTS_MODE)
    channels: list[str]  # channels set up on this server (in log mode: all, written to the log)


class TestResultOut(BaseModel):
    channel: str
    result: str  # sent | logged | failed | off
    error: str | None = None


def _out(prefs: AlertPreferences, me: CurrentPrincipal) -> AlertSettingsOut:
    return AlertSettingsOut(
        **prefs.model_dump(),
        email=me.email,
        mode=get_settings().alerts_mode,
        channels=list(channels_available()),
    )


@router.get("", response_model=AlertSettingsOut, dependencies=[allow(Permission.NOTIFICATIONS)])
def get_alert_settings(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> AlertSettingsOut:
    """Which alerts you get by email and Telegram (the dashboard shows them all anyway)."""
    return _out(AlertPreferenceService(db, me).get(), me)


@router.put("", response_model=AlertSettingsOut, dependencies=[allow(Permission.NOTIFICATIONS)])
def put_alert_settings(
    prefs: AlertPreferences, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> AlertSettingsOut:
    saved = AlertPreferenceService(db, me).save(prefs)
    db.commit()
    return _out(saved, me)


@router.post("/test", response_model=list[TestResultOut], dependencies=[allow(Permission.NOTIFICATIONS)])
def send_test_alert(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> list[TestResultOut]:
    """Send a test alert to your email and Telegram as saved. At most once every 30 seconds."""
    results = AlertPreferenceService(db, me).send_test()
    return [TestResultOut(channel=r.channel, result=r.result, error=r.error) for r in results]
