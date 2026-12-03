"""WhatsApp message templates (spec 3.2: GET /api/templates; Week 9, D-049).

Live mode with WHATSAPP_BUSINESS_ACCOUNT_ID set: read from Meta, with approval status.
Otherwise: the template list kept in Settings -> WhatsApp templates (status "not checked").

Either way each template says what it is used for here (the lead-form welcome, each
follow-up), and `problems` lists what would make a send fail: a template that is used
but missing, not approved, or given a different number of values than it has.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth.deps import CurrentPrincipal, allow
from app.config import get_settings
from app.db.session import get_db
from app.domain.roles import Permission
from app.integrations.errors import ExternalAPIError
from app.integrations.graph_http import request
from app.nurture.config import get_config as nurture_config
from app.services.business_settings import MESSAGING, TEMPLATES

router = APIRouter(prefix="/api", tags=["templates"])

_PARAM = re.compile(r"\{\{\s*(\d+)\s*\}\}")


class TemplateOut(BaseModel):
    name: str
    language: str
    category: str  # marketing | utility | authentication
    status: str  # APPROVED | PENDING | REJECTED | ... | not checked
    body: str | None = None
    param_count: int = 0
    used_for: list[str] = []  # "Lead form welcome", "Follow-up 1 (after 2 days)" (Week 9)


class TemplatesResponse(BaseModel):
    source: str  # meta | settings
    templates: list[TemplateOut]
    error: str | None = None
    problems: list[str] = []  # Week 9


@dataclass(frozen=True)
class Use:
    label: str
    name: str
    values: int  # how many {{n}} values this use sends


def _count_params(body: str | None) -> int:
    return len(set(_PARAM.findall(body or "")))


def _uses(session: Session, business_id: str) -> list[Use]:
    """Where this system sends templates, and with how many values."""
    uses = [Use("Lead form welcome", MESSAGING.load(session, business_id).lead_form_template, 2)]
    nurture = nurture_config(session, business_id)
    if nurture.enabled:
        for i, step in enumerate(nurture.steps, start=1):
            days = f"{step.after_days:g}"
            uses.append(Use(f"Follow-up {i} (after {days} days)", step.template, len(step.params)))
    return uses


def _from_list(session: Session, business_id: str) -> list[TemplateOut]:
    return [
        TemplateOut(
            name=t.name,
            language=t.language,
            category=t.category,
            status="not checked",
            body=t.body,
            param_count=t.param_count,
        )
        for t in TEMPLATES.load(session, business_id).templates
    ]


def _from_meta() -> list[TemplateOut]:
    s = get_settings()
    base = f"{s.meta_graph_base_url.rstrip('/')}/{s.meta_graph_version}"
    url = f"{base}/{s.whatsapp_business_account_id}/message_templates"
    with httpx.Client(
        timeout=s.meta_api_timeout_seconds, headers={"Authorization": f"Bearer {s.whatsapp_access_token}"}
    ) as http:
        data = request(
            http,
            "GET",
            url,
            "List templates",
            params={"fields": "name,status,category,language,components", "limit": 100},
        )
    out = []
    for t in data.get("data", []):
        body = next((c.get("text") for c in t.get("components", []) if c.get("type") == "BODY"), None)
        out.append(
            TemplateOut(
                name=t["name"],
                language=t.get("language", ""),
                category=str(t.get("category", "")).lower(),
                status=t.get("status", ""),
                body=body,
                param_count=_count_params(body),
            )
        )
    return out


def _annotate(templates: list[TemplateOut], uses: list[Use], checked: bool) -> list[str]:
    """Fill `used_for` and return the problems. `checked`: the statuses come from Meta."""
    problems: list[str] = []
    by_name: dict[str, list[TemplateOut]] = {}
    for t in templates:
        by_name.setdefault(t.name, []).append(t)
    for use in uses:
        found = by_name.get(use.name)
        if not found:
            where = "at Meta" if checked else "in the template list"
            problems.append(f'{use.label} uses "{use.name}", which is not {where}.')
            continue
        for t in found:
            t.used_for.append(use.label)
        t = found[0]
        if checked and not any(x.status == "APPROVED" for x in found):
            problems.append(f'{use.label} uses "{use.name}", which Meta has not approved ({t.status}).')
        if t.body is not None and t.param_count != use.values:
            problems.append(
                f'{use.label} sends {use.values} value(s) but "{use.name}" has {t.param_count}: '
                "WhatsApp will refuse it."
            )
    return problems


@router.get("/templates", response_model=TemplatesResponse, dependencies=[allow(Permission.TEMPLATES_VIEW)])
async def list_templates(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> TemplatesResponse:
    s = get_settings()
    uses = await run_in_threadpool(_uses, db, me.business_id)
    error = None
    if s.meta_api_mode == "live" and s.whatsapp_business_account_id and s.whatsapp_access_token:
        try:
            templates = await run_in_threadpool(_from_meta)
            return TemplatesResponse(
                source="meta", templates=templates, problems=_annotate(templates, uses, True)
            )
        except ExternalAPIError as exc:
            error = str(exc)
    templates = await run_in_threadpool(_from_list, db, me.business_id)
    return TemplatesResponse(
        source="settings", templates=templates, error=error, problems=_annotate(templates, uses, False)
    )
