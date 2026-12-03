"""Catalog import and export from the dashboard (Week 9, D-053).

Export: the whole catalog as CSV (opens in Excel) or JSON (the same format as
data/catalog.sample.json and `python -m scripts.load_catalog`).

Import: a CSV or JSON file is read row by row, every row is checked with the
same rules as adding a product by hand, and the result is shown as a preview:
new, changed (which fields), unchanged, or an error with its row number. Nothing
is saved unless the whole file is valid; then the changes are saved in one
transaction. Products missing from the file are left as they are (never deleted).

CSV columns: sku, name, category, price, currency, stock_status, description,
source_url, and one column per product detail named "attr:<detail>" (e.g.
"attr:power_watts"). Commas or semicolons both work (Excel uses semicolons in
some countries), prices may be written "3,499" or "₹3499". A column the file
leaves out keeps each existing product's value; a new product needs at least sku,
name, category and price.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog.loader import ProductIn
from app.db.models import Product

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
BASE_COLUMNS = ["sku", "name", "category", "price", "currency", "stock_status", "description", "source_url"]
ATTR_PREFIX = "attr:"
FIELDS = [
    "name",
    "category",
    "price",
    "currency",
    "description",
    "key_attributes",
    "stock_status",
    "source_url",
]


class CatalogFileError(ValueError):
    """The file as a whole can't be read (wrong type, too big, not CSV/JSON)."""


@dataclass
class RowResult:
    row: int  # 1-based, as a spreadsheet numbers data rows (header = row 1 in CSV, so data starts at 2)
    sku: str
    action: str  # create | update | unchanged | error
    changes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class ImportPlan:
    rows: list[RowResult]
    valid: list[ProductIn]

    @property
    def ok(self) -> bool:
        return not any(r.action == "error" for r in self.rows)

    def count(self, action: str) -> int:
        return sum(1 for r in self.rows if r.action == action)


# ------------------------------------------------------------------ export


def _products(session: Session, business_id: str) -> list[Product]:
    return list(
        session.scalars(select(Product).where(Product.business_id == business_id).order_by(Product.sku))
    )


def _json_value(p: Product) -> dict[str, Any]:
    return {
        "sku": p.sku,
        "name": p.name,
        "category": p.category,
        "price": float(p.price) if Decimal(str(p.price)) % 1 else int(p.price),
        "currency": p.currency,
        "description": p.description,
        "key_attributes": p.key_attributes or {},
        "stock_status": p.stock_status,
        "source_url": p.source_url,
    }


def export_json(session: Session, business_id: str) -> str:
    return json.dumps(
        {"products": [_json_value(p) for p in _products(session, business_id)]}, ensure_ascii=False, indent=2
    )


def export_csv(session: Session, business_id: str) -> str:
    """UTF-8 with a byte-order mark, so Excel shows ₹ and Indian-language text correctly."""
    products = _products(session, business_id)
    attr_keys = sorted({k for p in products for k in (p.key_attributes or {})})
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(BASE_COLUMNS + [ATTR_PREFIX + k for k in attr_keys])
    for p in products:
        attrs = p.key_attributes or {}
        writer.writerow(
            [
                p.sku,
                p.name,
                p.category,
                f"{Decimal(str(p.price)):f}",
                p.currency,
                p.stock_status,
                p.description,
                p.source_url or "",
            ]
            + [_attr_text(attrs.get(k)) for k in attr_keys]
        )
    return "﻿" + out.getvalue()


def _attr_text(v: Any) -> str:  # noqa: ANN401
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


# ------------------------------------------------------------------ import

_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def _attr_value(text: str) -> Any:  # noqa: ANN401
    t = text.strip()
    if t.lower() in ("true", "false"):
        return t.lower() == "true"
    if _NUMBER.match(t):
        return float(t) if "." in t else int(t)
    if t[:1] in "[{":
        try:
            return json.loads(t)
        except json.JSONDecodeError:
            return t
    return t


def _price(text: str) -> Any:  # noqa: ANN401
    t = re.sub(r"(?i)^(₹|rs\.?|inr)\s*", "", text.strip()).replace(",", "").replace(" ", "")
    try:
        return Decimal(t)
    except InvalidOperation:
        return text  # validation reports it


def _decode(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise CatalogFileError("The file is larger than 2 MB. Split it into smaller files.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CatalogFileError("Save the file as UTF-8 (Excel: Save As -> CSV UTF-8).") from None


def _rows_from_csv(text: str) -> list[tuple[int, dict[str, Any]]]:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample.splitlines()[0] if sample else ",", delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    header = [(f or "").strip().lower() for f in reader.fieldnames or []]
    if "sku" not in header:
        raise CatalogFileError('The first row must be the column names, including "sku".')
    has_attrs = any(h.startswith(ATTR_PREFIX) for h in header)
    rows: list[tuple[int, dict[str, Any]]] = []
    for i, raw in enumerate(reader, start=2):
        cells = {(k or "").strip(): (v or "").strip() for k, v in raw.items() if k is not None}
        if not any(cells.values()):
            continue  # blank line
        item: dict[str, Any] = {}
        attrs: dict[str, Any] = {}
        for key, value in cells.items():
            low = key.lower()
            if low.startswith(ATTR_PREFIX):
                if value:
                    attrs[key[len(ATTR_PREFIX) :].strip()] = _attr_value(value)
            elif low in BASE_COLUMNS:
                if value:
                    item[low] = _price(value) if low == "price" else value
                elif low == "description":
                    item[low] = ""
                elif low == "source_url":
                    item[low] = None
        if has_attrs:
            item["key_attributes"] = attrs  # the attr: columns replace the product's details
        rows.append((i, item))
    return rows


def _rows_from_json(text: str) -> list[tuple[int, dict[str, Any]]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CatalogFileError(f"The file is not valid JSON: {exc.msg} (line {exc.lineno}).") from None
    items = data.get("products") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise CatalogFileError('JSON must be {"products": [...]} or a list of products.')
    return [(i, item if isinstance(item, dict) else {}) for i, item in enumerate(items, start=1)]


def read_file(filename: str, data: bytes) -> list[tuple[int, dict[str, Any]]]:
    text = _decode(data)
    name = filename.lower()
    if name.endswith(".json"):
        rows = _rows_from_json(text)
    elif name.endswith((".csv", ".txt")):
        rows = _rows_from_csv(text)
    elif name.endswith((".xlsx", ".xls")):
        raise CatalogFileError("Save the sheet as CSV first (Excel: Save As -> CSV UTF-8).")
    else:
        raise CatalogFileError("Upload a .csv or .json file.")
    if len(rows) > MAX_ROWS:
        raise CatalogFileError(f"The file has {len(rows)} products; the limit is {MAX_ROWS} per import.")
    if not rows:
        raise CatalogFileError("The file has no products.")
    return rows


def _same(field_name: str, current: Any, new: Any) -> bool:  # noqa: ANN401
    if field_name == "price":
        return Decimal(str(current)).quantize(Decimal("0.01")) == Decimal(str(new)).quantize(Decimal("0.01"))
    return (current or None) == (new or None) if field_name in ("source_url",) else current == new


def plan_import(session: Session, business_id: str, rows: list[tuple[int, dict[str, Any]]]) -> ImportPlan:
    existing = {p.sku: p for p in _products(session, business_id)}
    seen: dict[str, int] = {}
    results: list[RowResult] = []
    valid: list[ProductIn] = []
    for row_no, item in rows:
        sku = str(item.get("sku", "")).strip()
        current = existing.get(sku)
        if current is not None:
            # Only what the file has changes: a column it leaves out keeps the product's value.
            item = {"sku": sku, **{f: getattr(current, f) for f in FIELDS}, **item}
        try:
            product = ProductIn.model_validate(item)
        except ValidationError as exc:
            errors = [
                f"{'.'.join(str(p) for p in e['loc']) or 'row'}: {e['msg']}"
                for e in exc.errors(include_url=False)
            ]
            results.append(RowResult(row_no, sku, "error", errors=errors))
            continue
        if product.sku in seen:
            results.append(
                RowResult(row_no, product.sku, "error", errors=[f"sku: also on row {seen[product.sku]}"])
            )
            continue
        seen[product.sku] = row_no
        if current is None:
            results.append(RowResult(row_no, product.sku, "create"))
        else:
            values = product.model_dump()
            changes = [f for f in FIELDS if not _same(f, getattr(current, f), values[f])]
            results.append(RowResult(row_no, product.sku, "update" if changes else "unchanged", changes))
        valid.append(product)
    return ImportPlan(results, valid)
