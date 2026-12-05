"""Sign in, who am I, change my password; Week 13: invitations, forgot password, change of
email and name, the password check for the dashboard's forms."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from app.auth.deps import CurrentToken, Db, SignedInUser, auth_service, client_ip, oauth2_scheme
from app.auth.security import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, password_problems
from app.config import get_settings
from app.db.models import User
from app.domain.email import EmailAddress
from app.domain.roles import ROLE_LABELS, permissions_of
from app.services.accounts import AccountService, RateLimiter
from app.services.auth import AuthService, SignedIn, principal_of
from app.services.profile import ProfileService
from app.services.sessions import SessionService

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
    # Week 13
    email_verified: bool = False
    password_changed_at: datetime | None = None
    pending_email: str | None = None  # a change of email waiting for its two codes
    # Week 14: profile (D-076)
    phone: str | None = None
    job_title: str | None = None
    theme: str = "system"
    created_at: datetime | None = None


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
        email_verified=user.email_verified_at is not None,
        password_changed_at=user.password_changed_at,
        phone=user.phone,
        job_title=user.job_title,
        theme=user.theme or "system",
        created_at=user.created_at,
    )


@router.post("/login", response_model=TokenResponse)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: Db, request: Request) -> TokenResponse:
    """Standard OAuth2 password form: fields `username` (the email) and `password`."""
    signed = auth_service(db, request).sign_in(form.username, form.password)
    db.commit()
    return _token(signed)


@router.get("/me", response_model=MeResponse)
def me(user: SignedInUser, db: Db) -> MeResponse:
    """Works with a temporary password too, so the dashboard can ask for a new one."""
    out = me_of(user)
    out.pending_email = AccountService(db).pending_email_change(user)
    return out


@router.post("/logout", status_code=204)
def logout(user: SignedInUser, db: Db, token: Annotated[str, Depends(oauth2_scheme)]) -> Response:  # noqa: ARG001
    """Sign out here: this token stops working at once, on the server too (Week 11)."""
    AuthService(db).sign_out(token)
    db.commit()
    return Response(status_code=204)


@router.post("/logout-everywhere", status_code=204)
def logout_everywhere(user: SignedInUser, db: Db, request: Request) -> Response:
    """Sign out on every device (e.g. a lost phone). Sign in again afterwards."""
    auth_service(db, request).sign_out_everywhere(user)
    db.commit()
    return Response(status_code=204)


@router.post("/password", response_model=TokenResponse)
def change_password(body: PasswordChange, user: SignedInUser, db: Db, request: Request) -> TokenResponse:
    """Change your own password. Other devices are signed out; this one gets a new token."""
    signed = auth_service(db, request).change_password(
        principal_of(user), body.current_password, body.new_password
    )
    db.commit()
    return _token(signed)


# ------------------------------------------------------------- Week 13: accounts by email


class Message(BaseModel):
    message: str


class ForgotIn(BaseModel):
    email: str = Field(max_length=320)


class ResetIn(BaseModel):
    email: str = Field(max_length=320)
    code: str = Field(max_length=20)
    new_password: str = Field(max_length=1000)


class InviteTokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class InviteOut(BaseModel):
    email: str
    name: str
    business_name: str
    expires_at: datetime


class InviteAcceptIn(InviteTokenIn):
    password: str = Field(max_length=1000)


class InviteAcceptedOut(BaseModel):
    email: str
    message: str


class PasswordCheckIn(BaseModel):
    password: str = Field(max_length=1000)
    email: str = Field(default="", max_length=320)
    name: str = Field(default="", max_length=255)
    business: str = Field(default="", max_length=255)


class PasswordCheckOut(BaseModel):
    ok: bool
    problems: list[str]
    min_length: int = MIN_PASSWORD_LENGTH
    max_length: int = MAX_PASSWORD_LENGTH


class ProfileIn(BaseModel):
    """Week 14: any of these; a field left out is not changed, "" clears phone or job title."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=30)
    job_title: str | None = Field(default=None, max_length=80)
    theme: Literal["system", "light", "dark"] | None = None


class EmailChangeIn(BaseModel):
    new_email: EmailAddress
    current_password: str = Field(max_length=1000)


class EmailChangeOut(BaseModel):
    pending_email: str
    message: str


class EmailConfirmIn(BaseModel):
    code_new: str = Field(max_length=20)  # from the email sent to the new address
    code_old: str = Field(max_length=20)  # from the email sent to the current address


def _wake(request: Request) -> None:
    worker = getattr(request.app.state, "worker", None)
    if worker is not None:
        worker.wake()  # the email goes out now, not at the next poll


@router.post("/forgot", response_model=Message)
def forgot_password(body: ForgotIn, db: Db, request: Request) -> Message:
    """Email a 6-digit reset code. The answer is the same whether or not the email has an account."""
    answer = AccountService(db, client_ip(request)).request_reset(body.email)
    db.commit()
    _wake(request)
    return Message(message=answer)


@router.post("/reset", response_model=Message)
def reset_password(body: ResetIn, db: Db, request: Request) -> Message:
    """Choose a new password with the code from the email. Signs out every device; sign in again."""
    AccountService(db, client_ip(request)).reset_with_code(body.email, body.code, body.new_password)
    db.commit()
    _wake(request)
    return Message(message="Your password is changed. Sign in with it now.")


@router.post("/invite/check", response_model=InviteOut)
def check_invitation(body: InviteTokenIn, db: Db, request: Request) -> InviteOut:
    """Who an invitation link is for (410 if it expired or was used). The token travels in the body,
    never in a URL the server logs."""
    inv = AccountService(db, client_ip(request)).invitation(body.token)
    db.commit()
    return InviteOut(
        email=inv.user.email,
        name=inv.user.name,
        business_name=inv.user.business.business_name,
        expires_at=inv.expires_at,
    )


@router.post("/invite/accept", response_model=InviteAcceptedOut)
def accept_invitation(body: InviteAcceptIn, db: Db, request: Request) -> InviteAcceptedOut:
    """Choose your password from the invitation email. Then sign in with it."""
    user = AccountService(db, client_ip(request)).accept_invitation(body.token, body.password)
    db.commit()
    return InviteAcceptedOut(email=user.email, message="Your password is set. Sign in with it now.")


@router.post("/password-check", response_model=PasswordCheckOut)
def check_password(body: PasswordCheckIn, db: Db, request: Request) -> PasswordCheckOut:
    """The same rules as saving a password, so forms can show problems while typing. Nothing is stored."""
    limiter = RateLimiter(db)
    limiter.check("check:ip", client_ip(request), "Too many checks. Wait a minute.")
    db.commit()
    problems = password_problems(body.password, email=body.email or None, name=body.name or None,
                                 business=body.business or None)  # fmt: skip
    return PasswordCheckOut(ok=not problems, problems=problems)


@router.patch("/me", response_model=MeResponse)
def change_my_profile(body: ProfileIn, user: SignedInUser, db: Db, request: Request) -> MeResponse:
    """Change your own name, phone, job title or theme (shown to the team; audited)."""
    ProfileService(db, client_ip(request)).update(
        principal_of(user), name=body.name, phone=body.phone, job_title=body.job_title, theme=body.theme
    )
    db.commit()
    return me_of(user)


@router.post("/email", response_model=EmailChangeOut)
def request_email_change(body: EmailChangeIn, user: SignedInUser, db: Db, request: Request) -> EmailChangeOut:
    """Start changing your email: your password, then codes sent to the new and the current address."""
    new = AccountService(db, client_ip(request)).request_email_change(
        principal_of(user), body.new_email, body.current_password
    )
    db.commit()
    _wake(request)
    minutes = get_settings().reset_code_minutes
    return EmailChangeOut(
        pending_email=new,
        message=f"We sent a code to {new} and one to {user.email}. Enter both within {minutes} minutes.",
    )


@router.post("/email/confirm", response_model=TokenResponse)
def confirm_email_change(body: EmailConfirmIn, user: SignedInUser, db: Db, request: Request) -> TokenResponse:
    """Finish changing your email with both codes. Other devices are signed out; this one gets a new token."""
    service = AccountService(db, client_ip(request))
    changed = service.confirm_email_change(principal_of(user), body.code_new, body.code_old)
    signed = auth_service(db, request).issue_token(changed)
    db.commit()
    _wake(request)
    return _token(signed)


class CodeIn(BaseModel):
    code: str = Field(max_length=20)


@router.post("/email/verify", response_model=Message)
def send_verification(user: SignedInUser, db: Db, request: Request) -> Message:
    """Email a code to your current address, to confirm it (accounts made before Week 13)."""
    AccountService(db, client_ip(request)).send_verification(principal_of(user))
    db.commit()
    _wake(request)
    return Message(
        message=f"We sent a code to {user.email}. It works for {get_settings().reset_code_minutes} minutes."
    )


@router.post("/email/verify/confirm", response_model=MeResponse)
def confirm_verification(body: CodeIn, user: SignedInUser, db: Db, request: Request) -> MeResponse:
    AccountService(db, client_ip(request)).confirm_verification(principal_of(user), body.code)
    db.commit()
    return me_of(user)


# ------------------------------------------------------------ Week 14: devices (D-078)


class SessionOut(BaseModel):
    session_id: str
    device: str  # "Chrome on Windows"
    ip: str | None
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool = False  # this device


class SessionEndOut(BaseModel):
    signed_out_here: bool = False
    ended: int = 1


@router.get("/sessions", response_model=list[SessionOut])
def my_sessions(user: SignedInUser, db: Db, token: CurrentToken) -> list[SessionOut]:
    """The devices you are signed in on now, this one first."""
    current = AuthService.session_id_of(token)
    return [SessionOut(**v.__dict__) for v in SessionService(db).live(user, current)]


@router.delete("/sessions/{session_id}", response_model=SessionEndOut)
def end_my_session(
    session_id: str, user: SignedInUser, db: Db, request: Request, token: CurrentToken
) -> SessionEndOut:
    """Sign out one of your devices (this one too: then sign in again)."""
    here = SessionService(db, client_ip(request)).end_own(
        principal_of(user), user, session_id, AuthService.session_id_of(token)
    )
    db.commit()
    return SessionEndOut(signed_out_here=here)


@router.post("/sessions/end-others", response_model=SessionEndOut)
def end_my_other_sessions(user: SignedInUser, db: Db, request: Request, token: CurrentToken) -> SessionEndOut:
    """Sign out every device except this one."""
    n = SessionService(db, client_ip(request)).end_others(
        principal_of(user), user, AuthService.session_id_of(token)
    )
    db.commit()
    return SessionEndOut(ended=n)


# ------------------------------------------------------------ Week 14: your data (D-077)


@router.get("/me/export")
def export_my_data(user: SignedInUser, db: Db, request: Request) -> Response:
    """Everything held about you, as a JSON file (right of access). Audited; 5 an hour."""
    import json

    RateLimiter(db).check("export:user", user.user_id, "Too many downloads. Try again in an hour.")
    data = ProfileService(db, client_ip(request)).my_data(principal_of(user))
    db.commit()
    body = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    return Response(
        body,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="lead-desk-my-data.json"'},
    )


class DeleteAccountIn(BaseModel):
    password: str = Field(max_length=200)
    confirm: str = Field(max_length=20)  # the word DELETE


@router.post("/me/delete", status_code=204)
def delete_my_account(body: DeleteAccountIn, user: SignedInUser, db: Db, request: Request) -> Response:
    """Delete your own account: you are signed out everywhere and can't sign in again."""
    RateLimiter(db).check("delete:user", user.user_id, "Too many tries. Try again later.")
    ProfileService(db, client_ip(request)).delete_own(principal_of(user), body.password, body.confirm)
    db.commit()
    _wake(request)
    return Response(status_code=204)
