"""Your own alert settings (Week 9, D-050): GET/PUT /api/me/alerts, POST /api/me/alerts/test.

Week 12: /api/me/push - notifications on your phones and computers (D-066).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.alerts.senders import channels_available
from app.auth.deps import CurrentPrincipal, allow
from app.config import get_settings
from app.db.session import get_db
from app.domain.roles import Permission
from app.services.alert_routing import AlertPreferences, AlertPreferenceService
from app.services.push import NewDevice, PushDevices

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


# ------------------------------------------------------------------ Week 12: notifications on devices

push_router = APIRouter(prefix="/api/me/push", tags=["alerts"])


class DeviceOut(BaseModel):
    subscription_id: str
    label: str
    created_at: datetime
    last_ok_at: datetime | None
    last_error: str | None


class PushOut(BaseModel):
    public_key: str  # applicationServerKey for pushManager.subscribe()
    devices: list[DeviceOut]


class SubscribeIn(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: dict[str, str]
    label: str = Field(default="", max_length=120)


def _push_out(svc: PushDevices) -> PushOut:
    return PushOut(
        public_key=svc.public_key(),
        devices=[DeviceOut.model_validate(d, from_attributes=True) for d in svc.mine()],
    )


@push_router.get("", response_model=PushOut, dependencies=[allow(Permission.NOTIFICATIONS)])
def get_push(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> PushOut:
    """This server's public key, and your devices with notifications on."""
    out = _push_out(PushDevices(db, me))
    db.commit()  # the key pair is made on first use
    return out


@push_router.post("", response_model=PushOut, dependencies=[allow(Permission.NOTIFICATIONS)])
def subscribe(body: SubscribeIn, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> PushOut:
    """Turn notifications on for the device that sends this (the browser's PushSubscription)."""
    svc = PushDevices(db, me)
    svc.add(NewDevice(body.endpoint, body.keys.get("p256dh", ""), body.keys.get("auth", ""), body.label))
    db.commit()
    return _push_out(svc)


@push_router.delete(
    "/{subscription_id}", response_model=PushOut, dependencies=[allow(Permission.NOTIFICATIONS)]
)
def unsubscribe(
    subscription_id: str, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> PushOut:
    svc = PushDevices(db, me)
    svc.remove(subscription_id)
    db.commit()
    return _push_out(svc)
