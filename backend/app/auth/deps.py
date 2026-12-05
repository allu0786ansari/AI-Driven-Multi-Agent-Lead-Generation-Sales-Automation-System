"""FastAPI dependencies: who is calling, and may they?

    @router.post("/products", dependencies=[allow(Permission.CATALOG_MANAGE)])
    def create_product(body: ProductIn, me: CurrentPrincipal, db: Db) -> ...:

Every /api route declares a permission (tests/test_team.py checks this), so a new
route cannot be added open to everyone by accident.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_db
from app.domain.errors import PermissionDenied
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.services.auth import AuthService, principal_of

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

PASSWORD_CHANGE_REQUIRED = "password_change_required"


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def auth_service(db: Session, request: Request) -> AuthService:
    """AuthService knowing the caller's address and browser (sessions record both, Week 14)."""
    return AuthService(db, client_ip(request), user_agent(request))


def get_signed_in_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
    request: Request,
) -> User:
    """The signed-in person, even if they still have to change a temporary password."""
    return auth_service(db, request).user_from_token(token)


CurrentToken = Annotated[str, Depends(oauth2_scheme)]


def get_principal(user: Annotated[User, Depends(get_signed_in_user)]) -> Principal:
    """The signed-in person, ready to work. A temporary password must be changed first."""
    if user.must_change_password:
        raise PermissionDenied(PASSWORD_CHANGE_REQUIRED)
    return principal_of(user)


SignedInUser = Annotated[User, Depends(get_signed_in_user)]
CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
Db = Annotated[Session, Depends(get_db)]


def require(permission: Permission) -> Callable[[Principal], Principal]:
    def check(me: CurrentPrincipal) -> Principal:
        me.require(permission)
        return me

    check.permission = permission  # type: ignore[attr-defined]  - read by the route audit test
    check.__name__ = f"require_{permission.name.lower()}"
    return check


def allow(permission: Permission) -> Any:
    """For a route's `dependencies=[...]`: the caller must have `permission`."""
    return Depends(require(permission))
