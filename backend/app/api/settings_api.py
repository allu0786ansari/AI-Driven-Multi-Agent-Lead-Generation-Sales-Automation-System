"""Business settings: GET/PUT /api/settings/<section> for every registered section (Week 9, D-049).

Admins only (settings.view / settings.manage). Each PUT validates the whole
section, runs its own checks, saves, sets off what the change needs (e.g. new
follow-up rules re-plan follow-ups) and writes an audit entry, all in one
transaction. See app/services/settings_store.py.

No `from __future__ import annotations` here: the routes are built in a loop and
FastAPI must see each section's model as a real class in the signatures.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.deps import CurrentPrincipal, allow
from app.db.session import get_db
from app.domain.roles import Permission
from app.services.settings_registry import SETTINGS
from app.services.settings_store import SettingsSection

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SectionInfo(BaseModel):
    key: str
    path: str
    title: str
    saved: bool  # false = still the default (for some sections: the value from .env)


@router.get("", response_model=list[SectionInfo], dependencies=[allow(Permission.SETTINGS_VIEW)])
def list_sections(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> list[SectionInfo]:
    """Every settings section, and whether it was changed from its default."""
    return [
        SectionInfo(
            key=s.key, path=f"/api/settings/{s.slug}", title=s.title, saved=s.is_saved(db, me.business_id)
        )
        for s in SETTINGS
    ]


def _add_routes(section: SettingsSection[Any]) -> None:
    model = section.model

    def read(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> Any:  # noqa: ANN401
        return section.load(db, me.business_id)

    def replace(value: model, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> Any:  # type: ignore[valid-type]  # noqa: ANN401
        saved = section.save(db, me, value)
        db.commit()
        return saved

    read.__doc__ = f"{section.title}: the current value (the default until an admin saves one)."
    replace.__doc__ = f"{section.title}: replace the whole section. Validated, audited."
    router.add_api_route(
        f"/{section.slug}",
        read,
        methods=["GET"],
        response_model=model,
        name=f"get_{section.key}",
        dependencies=[allow(Permission.SETTINGS_VIEW)],
    )
    router.add_api_route(
        f"/{section.slug}",
        replace,
        methods=["PUT"],
        response_model=model,
        name=f"put_{section.key}",
        dependencies=[allow(Permission.SETTINGS_MANAGE)],
    )


for _section in SETTINGS:
    _add_routes(_section)
