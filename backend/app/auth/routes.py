"""Sign in, who am I, change my password."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from app.auth.deps import Db, SignedInUser, client_ip, oauth2_scheme
from app.db.models import User
from app.domain.roles import ROLE_LABELS, permissions_of
from app.services.auth import AuthService, SignedIn, principal_of

router = APIRouter(prefix="/api/auth", tags=["auth"])


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    must_change_password: bool = False


class MeResponse(BaseModel):
    user_id: str
    business_id: str
    email: str
    name: str
    role: str
    role_label: str
    permissions: list[str]  # the dashboard shows only what this person may use
    must_change_password: bool
    business_name: str
    product_category: str
    last_login_at: datetime | None


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=1)


def _token(signed: SignedIn) -> TokenResponse:
    return TokenResponse(
        access_token=signed.access_token,
        expires_in=signed.expires_in,
        must_change_password=signed.user.must_change_password,
    )


def me_of(user: User) -> MeResponse:
    return MeResponse(
        user_id=user.user_id,
        business_id=user.business_id,
        email=user.email,
        name=user.name,
        role=user.role,
        role_label=ROLE_LABELS.get(user.role, user.role),
        permissions=sorted(permissions_of(user.role)),
        must_change_password=user.must_change_password,
        business_name=user.business.business_name,
        product_category=user.business.product_category,
        last_login_at=user.last_login_at,
    )


@router.post("/login", response_model=TokenResponse)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: Db, request: Request) -> TokenResponse:
    """Standard OAuth2 password form: fields `username` (the email) and `password`."""
    signed = AuthService(db, client_ip(request)).sign_in(form.username, form.password)
    db.commit()
    return _token(signed)


@router.get("/me", response_model=MeResponse)
def me(user: SignedInUser) -> MeResponse:
    """Works with a temporary password too, so the dashboard can ask for a new one."""
    return me_of(user)


@router.post("/logout", status_code=204)
def logout(user: SignedInUser, db: Db, token: Annotated[str, Depends(oauth2_scheme)]) -> Response:  # noqa: ARG001
    """Sign out here: this token stops working at once, on the server too (Week 11)."""
    AuthService(db).sign_out(token)
    db.commit()
    return Response(status_code=204)


@router.post("/logout-everywhere", status_code=204)
def logout_everywhere(user: SignedInUser, db: Db, request: Request) -> Response:
    """Sign out on every device (e.g. a lost phone). Sign in again afterwards."""
    AuthService(db, client_ip(request)).sign_out_everywhere(user)
    db.commit()
    return Response(status_code=204)


@router.post("/password", response_model=TokenResponse)
def change_password(body: PasswordChange, user: SignedInUser, db: Db, request: Request) -> TokenResponse:
    """Change your own password. Other devices are signed out; this one gets a new token."""
    signed = AuthService(db, client_ip(request)).change_password(
        principal_of(user), body.current_password, body.new_password
    )
    db.commit()
    return _token(signed)
