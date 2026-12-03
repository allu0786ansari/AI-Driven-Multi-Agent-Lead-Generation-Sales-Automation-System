"""Product catalog (spec Section 3.2). Changes are picked up by product search automatically:
only the edited product is re-embedded, on the next search."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth.deps import CurrentPrincipal, allow
from app.catalog import transfer
from app.catalog.loader import ProductIn, import_catalog
from app.db.base import utcnow
from app.db.enums import StockStatus
from app.db.models import Product
from app.db.session import get_db
from app.domain.audit import AuditAction
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.rag.query import parse_price_constraints
from app.rag.retrieve import get_product_context
from app.services.audit import AuditService

router = APIRouter(prefix="/api/products", tags=["products"])


class ProductOut(BaseModel):
    product_id: str
    sku: str
    name: str
    category: str
    price: Decimal
    currency: str
    description: str
    key_attributes: dict[str, Any]
    stock_status: str
    source_url: str | None
    last_updated: datetime


class ProductPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=128)
    price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    description: str | None = None
    key_attributes: dict[str, Any] | None = None
    stock_status: StockStatus | None = None
    source_url: str | None = None


def _get(db: Session, business_id: str, product_id: str) -> Product:
    p = db.get(Product, product_id)
    if p is None or p.business_id != business_id:
        raise HTTPException(status_code=404, detail="Product not found")
    return p


@router.get("", response_model=list[ProductOut], dependencies=[allow(Permission.CATALOG_VIEW)])
def list_products(
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> list[ProductOut]:
    query = select(Product).where(Product.business_id == me.business_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.where(
            or_(Product.name.ilike(like), Product.sku.ilike(like), Product.category.ilike(like))
        )
    rows = db.scalars(query.order_by(Product.category, Product.name)).all()
    return [ProductOut.model_validate(r, from_attributes=True) for r in rows]


@router.get("/categories", dependencies=[allow(Permission.CATALOG_VIEW)])
def categories(me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]) -> list[str]:
    rows = db.scalars(
        select(Product.category).where(Product.business_id == me.business_id).group_by(Product.category)
    ).all()
    return sorted(rows)


@router.get("/search", dependencies=[allow(Permission.CATALOG_VIEW)])
def search_products(
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    q: Annotated[str, Query(min_length=1, max_length=500)],
    top_k: Annotated[int, Query(ge=1, le=20)] = 5,
) -> dict[str, Any]:
    """Try the product search the assistant uses. Shows scores, to tune the catalog and model."""
    filters = parse_price_constraints(q)
    has_filter = filters.max_price is not None or filters.min_price is not None
    hits = get_product_context(
        db, me.business_id, q, top_k=top_k, filters=filters if has_filter else None, min_score=0
    )
    db.commit()  # the search may have (re)built product vectors
    return {
        "query": q,
        "filters": {"min_price": filters.min_price, "max_price": filters.max_price},
        "results": [
            {
                "sku": h.product.sku,
                "name": h.product.name,
                "price": h.product.price,
                "stock_status": h.product.stock_status,
                "score": round(h.score, 3),
                "vector_score": round(h.vector_score, 3),
                "keyword_score": round(h.keyword_score, 3),
            }
            for h in hits
        ],
    }


def _audit(db: Session, me: Principal, p: Product, change: str, **detail: object) -> None:
    AuditService(db, me).record(
        AuditAction.PRODUCT_CHANGED,
        target_type="product",
        target_id=p.product_id,
        change=change,
        sku=p.sku,
        **detail,
    )


@router.post("", response_model=ProductOut, status_code=201, dependencies=[allow(Permission.CATALOG_MANAGE)])
def create_product(
    body: ProductIn, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> ProductOut:
    exists = db.scalar(
        select(func.count())
        .select_from(Product)
        .where(Product.business_id == me.business_id, Product.sku == body.sku)
    )
    if exists:
        raise HTTPException(status_code=409, detail=f"A product with SKU {body.sku} already exists")
    p = Product(business_id=me.business_id, **body.model_dump())
    db.add(p)
    db.flush()
    _audit(db, me, p, "created")
    db.commit()
    return ProductOut.model_validate(p, from_attributes=True)


@router.patch("/{product_id}", response_model=ProductOut, dependencies=[allow(Permission.CATALOG_MANAGE)])
def update_product(
    product_id: str, patch: ProductPatch, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> ProductOut:
    p = _get(db, me.business_id, product_id)
    changes = patch.model_dump(exclude_unset=True)
    if not changes:
        return ProductOut.model_validate(p, from_attributes=True)
    merged = {
        k: getattr(p, k)
        for k in (
            "sku",
            "name",
            "category",
            "price",
            "currency",
            "description",
            "key_attributes",
            "stock_status",
            "source_url",
        )
    }
    merged.update(changes)
    try:
        valid = ProductIn.model_validate(merged)  # same rules as a catalog import
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=exc.errors(include_url=False, include_context=False)
        ) from None
    for key, value in valid.model_dump().items():
        if key in changes:
            setattr(p, key, value)
    _audit(db, me, p, "updated", fields=sorted(changes))
    db.commit()
    return ProductOut.model_validate(p, from_attributes=True)


@router.delete("/{product_id}", status_code=204, dependencies=[allow(Permission.CATALOG_MANAGE)])
def delete_product(
    product_id: str, me: CurrentPrincipal, db: Annotated[Session, Depends(get_db)]
) -> Response:
    p = _get(db, me.business_id, product_id)
    _audit(db, me, p, "deleted")
    db.delete(p)  # its search vector is deleted with it (ON DELETE CASCADE)
    db.commit()
    return Response(status_code=204)


# ------------------------------------------------------- import / export (Week 9, D-053)


class ImportRowOut(BaseModel):
    row: int
    sku: str
    action: str  # create | update | unchanged | error
    changes: list[str]
    errors: list[str]


class ImportOut(BaseModel):
    ok: bool  # no errors: the import can be applied
    applied: bool
    created: int
    updated: int
    unchanged: int
    errors: int
    rows: list[ImportRowOut]


@router.get("/export", dependencies=[allow(Permission.CATALOG_VIEW)])
def export_catalog(
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[str, Query(pattern="^(csv|json)$")] = "csv",  # noqa: A002
) -> Response:
    """The whole catalog as CSV (for Excel) or JSON (for scripts.load_catalog)."""
    day = utcnow().date().isoformat()
    if format == "json":
        body, media = transfer.export_json(db, me.business_id), "application/json"
    else:
        body, media = transfer.export_csv(db, me.business_id), "text/csv; charset=utf-8"
    return Response(
        content=body.encode("utf-8"),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="catalog-{day}.{format}"'},
    )


@router.post("/import", response_model=ImportOut, dependencies=[allow(Permission.CATALOG_MANAGE)])
async def import_catalog_file(
    me: CurrentPrincipal,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(description="A .csv or .json catalog, up to 2 MB")],
    apply: bool = False,
) -> ImportOut:
    """Check a catalog file and show what would change; with apply=true, save it (only if it has no errors).

    Products are matched by SKU. Products not in the file are left alone.
    """
    data = await file.read(transfer.MAX_BYTES + 1)
    try:
        rows = transfer.read_file(file.filename or "", data)
    except transfer.CatalogFileError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    plan = await run_in_threadpool(transfer.plan_import, db, me.business_id, rows)
    applied = False
    if apply and plan.ok:
        result = await run_in_threadpool(import_catalog, db, me.business_id, plan.valid)
        AuditService(db, me).record(
            AuditAction.CATALOG_IMPORTED,
            target_type="catalog",
            file=(file.filename or "")[:200],
            created=result.created,
            updated=result.updated,
            unchanged=result.unchanged,
        )
        db.commit()
        applied = True
    return ImportOut(
        ok=plan.ok,
        applied=applied,
        created=plan.count("create"),
        updated=plan.count("update"),
        unchanged=plan.count("unchanged"),
        errors=plan.count("error"),
        rows=[ImportRowOut(**vars(r)) for r in plan.rows],
    )
