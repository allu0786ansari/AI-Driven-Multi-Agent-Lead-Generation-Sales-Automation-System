"""Business settings as typed, validated objects (Week 9, D-049).

Each kind of setting is a `SettingsSection`: a key in `business_settings`, a
pydantic model that says what a valid value is, and a default. Reading always
returns a valid model; saving validates, runs the section's own checks, writes,
and records in the audit log which fields changed (and, unless the section holds
something private, from what to what).

Before Week 9 each module had its own copy of "read the row, validate, write the
row". Sections that need more than that subclass `SettingsSection`:
  - `check()`      - rules that need the database (e.g. "that SKU exists");
  - `after_save()` - what a change sets off (e.g. re-plan follow-ups);
  - `load_raw()` / `store_raw()` - a section kept somewhere other than
    business_settings (the business profile lives in `businesses`).

The API (app/api/settings_api.py) builds GET/PUT routes for every registered
section, so permissions and auditing are the same everywhere.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.db.models import BusinessSetting
from app.domain.audit import AuditAction
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.services.audit import AuditService

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class SettingsSection(Generic[T]):
    """One kind of business setting.

    `default` builds the value used until an admin saves one (it may read .env,
    so installations keep their old behaviour after an upgrade). `private` keeps
    the values out of the audit log (only the names of the changed fields go in).
    """

    def __init__(
        self,
        key: str,
        model: type[T],
        *,
        title: str,
        default: Callable[[], T] | None = None,
        private: bool = False,
    ) -> None:
        self.key = key
        self.model = model
        self.title = title
        self.private = private
        self._default = default or model

    @property
    def slug(self) -> str:
        """The URL part: /api/settings/<slug>."""
        return self.key.replace("_", "-")

    def default(self) -> T:
        return self._default()

    # ------------------------------------------------------------- storage

    def load_raw(self, session: Session, business_id: str) -> dict[str, Any] | None:
        row = session.get(BusinessSetting, (business_id, self.key))
        return row.value if row is not None else None

    def store_raw(self, session: Session, business_id: str, value: dict[str, Any]) -> None:
        row = session.get(BusinessSetting, (business_id, self.key))
        if row is None:
            session.add(BusinessSetting(business_id=business_id, key=self.key, value=value))
        else:
            row.value = value
        session.flush()

    # ------------------------------------------------------------ reading

    def load(self, session: Session, business_id: str) -> T:
        """The saved value, or the default. Never raises for a bad stored value.

        Fields added in a later version get their defaults. A value that no longer
        passes validation (it was saved by an older version with looser rules) is
        logged as an error and the default is used, so a lead is never stuck on it;
        the admin sees the default in the dashboard and can save again.
        """
        raw = self.load_raw(session, business_id)
        if raw is None:
            return self.default()
        try:
            return self.model.model_validate(raw)
        except ValidationError as exc:
            log.error(
                "stored setting is not valid; using the default",
                extra={"setting": self.key, "business_id": business_id, "errors": exc.error_count()},
            )
            return self.default()

    def is_saved(self, session: Session, business_id: str) -> bool:
        return self.load_raw(session, business_id) is not None

    # ------------------------------------------------------------ writing

    def check(self, session: Session, business_id: str, value: T) -> None:
        """Rules that need the database. Raise RuleViolation to refuse the change."""

    def after_save(self, session: Session, business_id: str, old: T, new: T) -> None:
        """What a change sets off. Runs in the same transaction as the save."""

    def write(self, session: Session, business_id: str, value: T) -> None:
        """Write without permission checks or audit: for scripts and the system itself."""
        self.check(session, business_id, value)
        self.store_raw(session, business_id, value.model_dump(mode="json"))

    def save(self, session: Session, principal: Principal, value: T) -> T:
        """An admin's change: permission, checks, write, side effects, audit. Returns the saved value."""
        principal.require(Permission.SETTINGS_MANAGE)
        old = self.load(session, principal.business_id)
        self.write(session, principal.business_id, value)
        self.after_save(session, principal.business_id, old, value)
        before, after = old.model_dump(mode="json"), value.model_dump(mode="json")
        changed = sorted(k for k in after if before.get(k) != after.get(k))
        detail: dict[str, Any] = {"changed": changed}
        if not self.private:
            detail["old"] = {k: before.get(k) for k in changed}
            detail["new"] = {k: after.get(k) for k in changed}
        AuditService(session, principal).record(
            AuditAction.SETTINGS_CHANGED, target_type="setting", target_id=self.key, **detail
        )
        session.flush()
        return value


class SettingsRegistry:
    """All sections, by key. The API and the dashboard list them from here."""

    def __init__(self, sections: Iterable[SettingsSection[Any]] = ()) -> None:
        self._by_key: dict[str, SettingsSection[Any]] = {}
        for section in sections:
            self.add(section)

    def add(self, section: SettingsSection[Any]) -> None:
        if section.key in self._by_key:
            raise ValueError(f"settings section {section.key!r} registered twice")
        self._by_key[section.key] = section

    def get(self, key: str) -> SettingsSection[Any]:
        return self._by_key[key]

    def __iter__(self) -> Iterator[SettingsSection[Any]]:
        return iter(self._by_key.values())

    def __len__(self) -> int:
        return len(self._by_key)
