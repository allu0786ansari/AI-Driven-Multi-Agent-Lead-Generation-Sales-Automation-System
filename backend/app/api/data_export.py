"""All of the business's data as a ZIP of CSV files (Week 14, D-077). Admins only; audited."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.auth.deps import CurrentPrincipal, Db, allow, client_ip
from app.domain.roles import Permission
from app.services.accounts import RateLimiter
from app.services.profile import business_export

router = APIRouter(prefix="/api/export", tags=["export"])


@router.get("/business", dependencies=[allow(Permission.DATA_EXPORT)])
def export_business(me: CurrentPrincipal, db: Db, request: Request) -> Response:
    """leads, messages, consent, assignments, credits, products, team, settings, audit log ... as CSV."""
    RateLimiter(db).check("export:user", me.user_id, "Too many downloads. Try again in an hour.")
    name, data = business_export(db, me, client_ip(request))
    db.commit()
    return Response(
        data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
