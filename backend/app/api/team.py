"""Team management for admins (Week 7)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth.deps import CurrentPrincipal, Db, allow, client_ip
from app.db.enums import Role
from app.db.models import User
from app.domain.email import EmailAddress
from app.domain.roles import ROLE_LABELS, Permission
from app.mail import outbox
from app.repositories.leads import open_lead_counts
from app.services.accounts import AccountService
from app.services.alert_routing import preferences_of
from app.services.sessions import SessionService, SessionView
from app.services.sign_in_guard import SignInGuard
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
    # Week 8
    referral_code: str | None = None
    max_open_leads: int | None = None  # their own limit; None = the business default
    open_leads: int = 0
    # Week 9
    locked_until: datetime | None = None  # too many wrong passwords; an admin can unlock
    failed_sign_ins: int = 0  # wrong passwords in a row (last 24 hours)
    alert_channels: list[str] = []  # where this person gets alerts outside the dashboard
    # Week 13: accounts by email
    invited: bool = False  # no password yet: waiting for them to accept the email invitation
    invite_expires_at: datetime | None = None  # None with invited=True: the invitation expired
    email_verified: bool = False  # proven by an invitation, reset or change-of-email code
    # Week 14: profile and sessions
    phone: str | None = None
    job_title: str | None = None
    active_sessions: int = 0  # devices signed in now
    last_active_at: datetime | None = None  # the newest of those devices' last use


class MemberIn(BaseModel):
    email: EmailAddress
    name: str = Field(default="", max_length=255)
    role: Role = Role.SALESPERSON
    # Week 13: "invite" emails them a link to choose their password; "password" makes a
    # temporary one to hand over (the only way while email is not set up).
    method: Literal["invite", "password"] = "invite"


class MemberPatch(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    email: EmailAddress | None = None  # Week 13: both addresses are told; they are signed out
    role: Role | None = None
    is_active: bool | None = None
    max_open_leads: int | None = Field(default=None, ge=1, le=500)  # send null to use the business default


class CredentialsOut(BaseModel):
    member: MemberOut
    # Shown once; give it to the person, who must change it at sign-in. None when emailed.
    temporary_password: str | None = None
    invited: bool = False  # an invitation email is on its way
    emailed: bool = False  # a reset code email is on its way


class ResetIn(BaseModel):
    method: Literal["email", "password"] = "password"


class EmailOptionsOut(BaseModel):
    """What the Team page may offer (Week 13)."""

    can_email: bool  # invitations and reset codes reach people (SMTP, or the test mailbox)
    live: bool  # really sent by SMTP
    test_mailbox: bool  # shown in the test mailbox instead (not sent)


def _out(
    user: User, me: CurrentPrincipal, open_counts: dict[str, int] | None = None, db: Session | None = None
) -> MemberOut:
    extra: dict = {}
    if db is not None:
        lock = SignInGuard(db).state(user.email)
        prefs = preferences_of(db, user.user_id)
        invite = AccountService(db).pending_invitation(user)
        live = SessionService(db).live(user)
        extra = {
            "active_sessions": len(live),
            "last_active_at": max((v.last_seen_at for v in live), default=None),
            "locked_until": lock.locked_until,
            "failed_sign_ins": lock.failures_in_a_row,
            "alert_channels": (["email"] if prefs.email_on else [])
            + (["telegram"] if prefs.telegram_chat_id else []),
            "invite_expires_at": invite.expires_at if invite else None,
        }
    return MemberOut(
        **extra,
        referral_code=user.referral_code,
        max_open_leads=user.max_open_leads,
        open_leads=(open_counts or {}).get(user.user_id, 0),
        user_id=user.user_id,
        email=user.email,
        name=user.name,
        role=Role(user.role),
        role_label=ROLE_LABELS[Role(user.role)],
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        invited=not user.password_hash,
        email_verified=user.email_verified_at is not None,
        phone=user.phone,
        job_title=user.job_title,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        is_you=user.user_id == me.user_id,
    )


def _creds(c: NewCredentials, me: CurrentPrincipal, db: Session) -> CredentialsOut:
    return CredentialsOut(
        member=_out(c.user, me, None, db),
        temporary_password=c.temporary_password,
        invited=c.invited,
        emailed=c.emailed,
    )


@router.get("/email", response_model=EmailOptionsOut)
def email_options() -> EmailOptionsOut:
    """Whether invitations and reset codes can be emailed (Week 13)."""
    return EmailOptionsOut(
        can_email=AccountService.can_email(), live=outbox.email_live(), test_mailbox=outbox.mailbox_enabled()
    )


@router.get("", response_model=list[MemberOut])
def list_members(me: CurrentPrincipal, db: Db) -> list[MemberOut]:
    counts = open_lead_counts(db, me.business_id)
    return [_out(u, me, counts, db) for u in TeamService(db, me).members()]


@router.post("", response_model=CredentialsOut, status_code=201)
def add_member(body: MemberIn, me: CurrentPrincipal, db: Db, request: Request) -> CredentialsOut:
    """Add a person: by default they get an email invitation to choose their password (Week 13).
    With method="password" the response has a temporary password - it is not shown again."""
    creds = TeamService(db, me, client_ip(request)).add(body.email, body.name, body.role, method=body.method)
    db.commit()
    _wake(request)
    return _creds(creds, me, db)


@router.patch("/{user_id}", response_model=MemberOut)
def update_member(
    user_id: str, body: MemberPatch, me: CurrentPrincipal, db: Db, request: Request
) -> MemberOut:
    """Rename, change email or role, deactivate or reactivate. Deactivating signs the person out."""
    fields = body.model_fields_set
    user = TeamService(db, me, client_ip(request)).update(
        user_id,
        name=body.name,
        email=body.email,
        role=body.role,
        is_active=body.is_active,
        max_open_leads=body.max_open_leads,
        clear_max_open_leads="max_open_leads" in fields and body.max_open_leads is None,
    )
    db.commit()
    return _out(user, me, open_lead_counts(db, me.business_id), db)


@router.post("/{user_id}/referral-code", response_model=MemberOut)
def rotate_referral_code(user_id: str, me: CurrentPrincipal, db: Db, request: Request) -> MemberOut:
    """A new code for a salesperson's link; the old link stops bringing them leads. Audited."""
    user = TeamService(db, me, client_ip(request)).rotate_referral_code(user_id)
    db.commit()
    return _out(user, me, open_lead_counts(db, me.business_id), db)


@router.post("/{user_id}/unlock", response_model=MemberOut)
def unlock_member(user_id: str, me: CurrentPrincipal, db: Db, request: Request) -> MemberOut:
    """Let someone sign in again after too many wrong passwords (Week 9). Audited."""
    user = TeamService(db, me, client_ip(request)).unlock(user_id)
    db.commit()
    return _out(user, me, open_lead_counts(db, me.business_id), db)


@router.post("/{user_id}/reset-password", response_model=CredentialsOut)
def reset_password(
    user_id: str, me: CurrentPrincipal, db: Db, request: Request, body: ResetIn | None = None
) -> CredentialsOut:
    """Help someone who forgot their password. method="email" (Week 13) sends them a reset code;
    method="password" (the default, as before) makes a temporary password and signs them out."""
    creds = TeamService(db, me, client_ip(request)).reset_password(user_id, method=(body or ResetIn()).method)
    db.commit()
    _wake(request)
    return _creds(creds, me, db)


@router.post("/{user_id}/invite", response_model=MemberOut)
def send_invitation(user_id: str, me: CurrentPrincipal, db: Db, request: Request) -> MemberOut:
    """Send (again) the invitation of someone who hasn't chosen a password yet. The old link stops working."""
    user = TeamService(db, me).member(user_id)
    AccountService(db, client_ip(request)).send_invitation(me, user, resend=True)
    db.commit()
    _wake(request)
    return _out(user, me, open_lead_counts(db, me.business_id), db)


@router.delete("/{user_id}/invite", response_model=MemberOut)
def cancel_invitation(user_id: str, me: CurrentPrincipal, db: Db, request: Request) -> MemberOut:
    """The invitation link stops working (e.g. sent to a wrong address)."""
    user = TeamService(db, me).member(user_id)
    AccountService(db, client_ip(request)).cancel_invitation(me, user)
    db.commit()
    return _out(user, me, open_lead_counts(db, me.business_id), db)


def _wake(request: Request) -> None:
    worker = getattr(request.app.state, "worker", None)
    if worker is not None:
        worker.wake()  # the email goes out now, not at the next poll


# ------------------------------------------------------------ Week 14: devices, deleting


class SessionOut(BaseModel):
    session_id: str
    device: str  # "Chrome on Windows"
    ip: str | None
    created_at: datetime  # signed in
    last_seen_at: datetime
    expires_at: datetime
    current: bool = False  # the device making this request

    @classmethod
    def of(cls, v: SessionView) -> SessionOut:
        return cls(**v.__dict__)


class EndedOut(BaseModel):
    ended: int


@router.get("/{user_id}/sessions", response_model=list[SessionOut])
def member_sessions(user_id: str, me: CurrentPrincipal, db: Db) -> list[SessionOut]:
    """The devices this person is signed in on now (Week 14, D-078)."""
    user = TeamService(db, me).member(user_id)
    return [SessionOut.of(v) for v in SessionService(db).live(user)]


@router.delete("/{user_id}/sessions/{session_id}", status_code=204)
def end_member_session(user_id: str, session_id: str, me: CurrentPrincipal, db: Db, request: Request) -> None:
    user = TeamService(db, me).member(user_id)
    SessionService(db, client_ip(request)).end_by_admin(me, user, session_id)
    db.commit()


@router.delete("/{user_id}/sessions", response_model=EndedOut)
def end_member_sessions(user_id: str, me: CurrentPrincipal, db: Db, request: Request) -> EndedOut:
    """Sign this person out on every device (a lost phone, someone leaving)."""
    user = TeamService(db, me).member(user_id)
    n = SessionService(db, client_ip(request)).end_all_by_admin(me, user)
    db.commit()
    return EndedOut(ended=n)


@router.delete("/{user_id}", status_code=204)
def delete_member(user_id: str, me: CurrentPrincipal, db: Db, request: Request) -> None:
    """Delete someone's account (Week 14, D-077). Their leads go back to the queue; what they
    did stays in the records under "Deleted user"."""
    TeamService(db, me, client_ip(request)).delete(user_id)
    db.commit()
    _wake(request)
