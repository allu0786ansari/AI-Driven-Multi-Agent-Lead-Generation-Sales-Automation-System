"""Team management for admins (Week 7)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.auth.deps import CurrentPrincipal, Db, allow, client_ip
from app.db.enums import Role
from app.db.models import User
from app.domain.roles import ROLE_LABELS, Permission
from app.services.team import NewCredentials, TeamService

router = APIRouter(prefix="/api/team", tags=["team"], dependencies=[allow(Permission.TEAM_MANAGE)])


class MemberOut(BaseModel):
    user_id: str
    email: str
    name: str
    role: Role
    role_label: str
    is_active: bool
    must_change_password: bool
    created_at: datetime
    last_login_at: datetime | None
    is_you: bool = False


class MemberIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    name: str = Field(default="", max_length=255)
    role: Role = Role.SALESPERSON


class MemberPatch(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    role: Role | None = None
    is_active: bool | None = None


class CredentialsOut(BaseModel):
    member: MemberOut
    temporary_password: str  # shown once; give it to the person, who must change it at sign-in


def _out(user: User, me: CurrentPrincipal) -> MemberOut:
    return MemberOut(
        user_id=user.user_id,
        email=user.email,
        name=user.name,
        role=Role(user.role),
        role_label=ROLE_LABELS[Role(user.role)],
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        is_you=user.user_id == me.user_id,
    )


def _creds(c: NewCredentials, me: CurrentPrincipal) -> CredentialsOut:
    return CredentialsOut(member=_out(c.user, me), temporary_password=c.temporary_password)


@router.get("", response_model=list[MemberOut])
def list_members(me: CurrentPrincipal, db: Db) -> list[MemberOut]:
    return [_out(u, me) for u in TeamService(db, me).members()]


@router.post("", response_model=CredentialsOut, status_code=201)
def add_member(body: MemberIn, me: CurrentPrincipal, db: Db, request: Request) -> CredentialsOut:
    """Add a person. The response has their temporary password - it is not shown again."""
    creds = TeamService(db, me, client_ip(request)).add(body.email, body.name, body.role)
    db.commit()
    return _creds(creds, me)


@router.patch("/{user_id}", response_model=MemberOut)
def update_member(
    user_id: str, body: MemberPatch, me: CurrentPrincipal, db: Db, request: Request
) -> MemberOut:
    """Rename, change role, deactivate or reactivate. Deactivating signs the person out at once."""
    user = TeamService(db, me, client_ip(request)).update(
        user_id, name=body.name, role=body.role, is_active=body.is_active
    )
    db.commit()
    return _out(user, me)


@router.post("/{user_id}/reset-password", response_model=CredentialsOut)
def reset_password(user_id: str, me: CurrentPrincipal, db: Db, request: Request) -> CredentialsOut:
    """A new temporary password for someone who forgot theirs. Signs them out everywhere."""
    creds = TeamService(db, me, client_ip(request)).reset_password(user_id)
    db.commit()
    return _creds(creds, me)
