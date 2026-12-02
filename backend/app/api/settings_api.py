"""Business settings: qualification rules, post/ad -> product links, follow-ups."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.auth.deps import CurrentPrincipal, allow
from app.catalog.links import ContentLinks, get_links, save_links
from app.db.models import Lead
from app.db.session import get_db
from app.domain.assignment import AssignmentConfig
from app.domain.audit import AuditAction
from app.domain.roles import Permission
from app.nurture import config as nurture_config
from app.qualify.config import QualificationConfig, get_config, save_config
from app.services.assignment import assignment_config, save_assignment_config
from app.services.audit import AuditService

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get(
    "/qualification", response_model=QualificationConfig, dependencies=[allow(Permission.SETTINGS_VIEW)]
)
def get_qualification(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> QualificationConfig:
    """Qualifying questions (asked in this order), scoring weights and hot/warm thresholds."""
    return get_config(db, me.business_id)


@router.put(
    "/qualification", response_model=QualificationConfig, dependencies=[allow(Permission.SETTINGS_MANAGE)]
)
def put_qualification(
    config: QualificationConfig, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> QualificationConfig:
    """Replace the qualification rules. Applies to the next message each lead sends."""
    save_config(db, me.business_id, config)
    AuditService(db, me).record(
        AuditAction.SETTINGS_CHANGED, target_type="setting", target_id="qualification"
    )
    db.commit()
    return config


@router.get("/content-products", response_model=ContentLinks, dependencies=[allow(Permission.SETTINGS_VIEW)])
def get_content_products(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> ContentLinks:
    """Which product each post / reel / ad shows: {"links": {"<content id>": "<SKU>"}}."""
    return get_links(db, me.business_id)


@router.put(
    "/content-products", response_model=ContentLinks, dependencies=[allow(Permission.SETTINGS_MANAGE)]
)
def put_content_products(
    links: ContentLinks, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> ContentLinks:
    """Replace all links. Content IDs: Instagram media ID, Facebook post ID, or Click-to-WhatsApp ad ID."""
    unknown = save_links(db, me.business_id, links)
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown SKU(s): {', '.join(unknown)}")
    AuditService(db, me).record(
        AuditAction.SETTINGS_CHANGED, target_type="setting", target_id="content_products"
    )
    db.commit()
    return links


@router.get(
    "/nurture", response_model=nurture_config.NurtureConfig, dependencies=[allow(Permission.SETTINGS_VIEW)]
)
def get_nurture(
    me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> nurture_config.NurtureConfig:
    """Follow-ups: on/off, the sequence of templates, the offer text, limit per lead, sending hours."""
    return nurture_config.get_config(db, me.business_id)


@router.put(
    "/nurture", response_model=nurture_config.NurtureConfig, dependencies=[allow(Permission.SETTINGS_MANAGE)]
)
def put_nurture(
    config: nurture_config.NurtureConfig, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> nurture_config.NurtureConfig:
    """Replace the follow-up rules. Every lead's next follow-up is recalculated on the next pass."""
    nurture_config.save_config(db, me.business_id, config)
    db.execute(
        update(Lead).where(Lead.business_id == me.business_id).values(nurture_next_at=None, nurture_step=0)
    )
    AuditService(db, me).record(AuditAction.SETTINGS_CHANGED, target_type="setting", target_id="nurture")
    db.commit()
    return config


# ------------------------------------------------------------------ Week 8: assignment


@router.get("/assignment", response_model=AssignmentConfig, dependencies=[allow(Permission.SETTINGS_VIEW)])
def get_assignment(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> AssignmentConfig:
    """Open-lead limit per salesperson and working hours (used to time first replies)."""
    return assignment_config(db, me.business_id)


@router.put("/assignment", response_model=AssignmentConfig, dependencies=[allow(Permission.SETTINGS_MANAGE)])
def put_assignment(
    config: AssignmentConfig, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> AssignmentConfig:
    save_assignment_config(db, me, config)
    db.commit()
    return config
