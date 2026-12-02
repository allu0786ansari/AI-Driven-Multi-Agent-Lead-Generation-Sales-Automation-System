"""Generic repositories: the shared query code, written once."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar, Generic, TypeVar

from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domain.errors import NotFound

ModelT = TypeVar("ModelT", bound=Base)


class Repository(Generic[ModelT]):
    """Basic access to one table. Subclasses set `model` and add their own finders."""

    model: ClassVar[type[Base]]
    label: ClassVar[str] = "Record"  # used in "… not found" messages

    def __init__(self, session: Session) -> None:
        self._session = session

    @property
    def session(self) -> Session:
        return self._session

    def _select(self) -> Select[tuple[ModelT]]:
        return select(self.model)  # type: ignore[return-value]

    def get(self, pk: Any) -> ModelT | None:
        return self._session.get(self.model, pk)  # type: ignore[return-value]

    def get_or_raise(self, pk: Any) -> ModelT:
        obj = self.get(pk)
        if obj is None:
            raise NotFound(f"{self.label} not found")
        return obj

    def find(
        self,
        *where: ColumnElement[bool],
        order_by: Sequence[Any] = (),
        limit: int | None = None,
    ) -> list[ModelT]:
        q = self._select().where(*where).order_by(*order_by)
        if limit is not None:
            q = q.limit(limit)
        return list(self._session.scalars(q))

    def first(self, *where: ColumnElement[bool], order_by: Sequence[Any] = ()) -> ModelT | None:
        found = self.find(*where, order_by=order_by, limit=1)
        return found[0] if found else None

    def count(self, *where: ColumnElement[bool]) -> int:
        q = self._select().where(*where).with_only_columns(func.count()).order_by(None)
        return self._session.scalar(q) or 0

    def add(self, obj: ModelT) -> ModelT:
        self._session.add(obj)
        self._session.flush()
        return obj


class BusinessScopedRepository(Repository[ModelT]):
    """A repository that only ever sees one business's rows.

    The business is fixed when the repository is made (from the Principal), and
    every read and write goes through `_select` / `get` / `add`, which apply it.
    """

    def __init__(self, session: Session, business_id: str) -> None:
        super().__init__(session)
        if not business_id:
            raise ValueError("business_id is required")
        self._business_id = business_id

    @property
    def business_id(self) -> str:
        return self._business_id

    def _select(self) -> Select[tuple[ModelT]]:
        return super()._select().where(self.model.business_id == self._business_id)  # type: ignore[attr-defined]

    def get(self, pk: Any) -> ModelT | None:
        obj = super().get(pk)
        if obj is None or obj.business_id != self._business_id:  # type: ignore[attr-defined]
            return None  # another business's row looks exactly like a missing one
        return obj

    def add(self, obj: ModelT) -> ModelT:
        current = getattr(obj, "business_id", None)
        if current is None:
            obj.business_id = self._business_id  # type: ignore[attr-defined]
        elif current != self._business_id:
            raise ValueError("refusing to add a row that belongs to another business")
        return super().add(obj)
