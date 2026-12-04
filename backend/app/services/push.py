"""Turning phone/computer notifications on and off, per device (Week 12, D-066)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts import webpush
from app.db.models import PushSubscription
from app.domain.errors import NotFound, RuleViolation
from app.domain.principal import Principal

MAX_DEVICES = 10


@dataclass(frozen=True)
class NewDevice:
    endpoint: str
    p256dh: str
    auth: str
    label: str = ""


class PushDevices:
    """The signed-in person's devices with notifications on."""

    def __init__(self, session: Session, principal: Principal) -> None:
        self._s = session
        self._me = principal

    def public_key(self) -> str:
        return webpush.vapid_keys(self._s).public_key_b64

    def mine(self) -> list[PushSubscription]:
        return list(
            self._s.scalars(
                select(PushSubscription)
                .where(PushSubscription.user_id == self._me.user_id)
                .order_by(PushSubscription.created_at)
            )
        )

    def add(self, device: NewDevice) -> PushSubscription:
        """Idempotent by endpoint. A device used by someone else before (a shared phone) moves to you."""
        if not webpush.allowed_endpoint(device.endpoint):
            raise RuleViolation("This browser's push service is not supported.")
        try:
            if len(webpush.unb64u(device.p256dh)) != 65 or len(webpush.unb64u(device.auth)) != 16:
                raise ValueError
        except ValueError:
            raise RuleViolation("The browser sent keys that are not valid.") from None
        row = self._s.scalar(select(PushSubscription).where(PushSubscription.endpoint == device.endpoint))
        if row is None:
            if len(self.mine()) >= MAX_DEVICES:
                raise RuleViolation(f"At most {MAX_DEVICES} devices. Turn one off first.")
            row = PushSubscription(endpoint=device.endpoint)
            self._s.add(row)
        row.business_id, row.user_id = self._me.business_id, self._me.user_id
        row.p256dh, row.auth, row.label = device.p256dh, device.auth, device.label[:120]
        row.last_error = None
        self._s.flush()
        return row

    def remove(self, subscription_id: str) -> None:
        row = self._s.get(PushSubscription, subscription_id)
        if row is None or row.user_id != self._me.user_id:
            raise NotFound("No such device")
        self._s.delete(row)
        self._s.flush()

    def remove_endpoint(self, endpoint: str) -> None:
        row = self._s.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
        if row is not None and row.user_id == self._me.user_id:
            self._s.delete(row)
            self._s.flush()
