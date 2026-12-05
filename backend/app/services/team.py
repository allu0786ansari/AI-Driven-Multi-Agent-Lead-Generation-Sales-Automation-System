"""Managing the team: adding people, roles, deactivating, password resets (Week 7, D-041).

Rules enforced here (and nowhere else):
- only someone with TEAM_MANAGE (admins) can use this service;
- emails are unique across the installation;
- you cannot change your own role or deactivate yourself;
- the business always keeps at least one active admin;
- deactivating someone or resetting their password signs them out at once;
- a new account or a reset gets a temporary password that must be changed at the next sign-in.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.auth.security import hash_password, validate_password
from app.db.base import utcnow
from app.db.enums import Role
from app.db.models import Business, User
from app.domain.audit import AuditAction
from app.domain.email import EmailProblem, validate_email
from app.domain.errors import Conflict, RuleViolation
from app.domain.principal import Principal
from app.domain.roles import Permission
from app.repositories.users import UserRepository
from app.services.audit import AuditService
from app.services.sign_in_guard import LockState, SignInGuard

# No 0/O, 1/l/I: the admin may read it out over the phone.
_TEMP_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def temporary_password() -> str:
    """Like "k7mq-x2fa-9hte-c4wr": 16 random characters (about 79 bits), easy to read and type.
    19 with the dashes: above the 15-character minimum (Week 13)."""
    chars = "".join(secrets.choice(_TEMP_ALPHABET) for _ in range(16))
    return "-".join(chars[i : i + 4] for i in range(0, 16, 4))


def _checked_email(raw: str) -> str:
    try:
        return validate_email(raw)
    except EmailProblem as exc:
        raise RuleViolation(str(exc)) from exc


@dataclass(frozen=True)
class NewCredentials:
    """Returned once when an account is created or reset; the password is never stored in clear.

    Week 13: usually nothing secret comes back - the person gets an invitation or a reset code
    by email (`invited` / `emailed`). A temporary password is the fallback.
    """

    user: User
    temporary_password: str | None = None
    invited: bool = False
    emailed: bool = False


class TeamService:
    def __init__(self, session: Session, principal: Principal, ip: str | None = None) -> None:
        principal.require(Permission.TEAM_MANAGE)
        self._session = session
        self._principal = principal
        self._users = UserRepository(session, principal.business_id)
        self._audit = AuditService(session, principal, ip)
        self._ip = ip

    # ------------------------------------------------------------------ reads

    def members(self) -> list[User]:
        return self._users.team()

    def member(self, user_id: str) -> User:
        return self._users.get_or_raise(user_id)

    # ----------------------------------------------------------------- writes

    def add(
        self, email: str, name: str = "", role: Role | str = Role.SALESPERSON, *, method: str = "invite"
    ) -> NewCredentials:
        """Add a person. `method="invite"` (Week 13): they get an email to choose their own password.
        `method="password"`: a temporary password to hand over, changed at first sign-in."""
        from app.services.accounts import AccountService

        email = _checked_email(email)
        if UserRepository.email_taken(self._session, email):
            raise Conflict(f"{email} already has an account")
        accounts = AccountService(self._session, self._ip)
        if method == "invite" and not accounts.can_email():
            raise RuleViolation(
                "Email is not set up on the server, so an invitation can't be sent. "
                "Choose a temporary password instead."
            )
        password = temporary_password() if method == "password" else None
        user = self._users.add(
            User(
                email=email,
                name=" ".join(name.split())[:255],
                role=Role(role),
                password_hash=hash_password(password) if password else "",
                must_change_password=password is not None,
            )
        )
        ensure_referral_code(self._session, user)
        self._audit.record(
            AuditAction.USER_CREATED, target_type="user", target_id=user.user_id, email=email, role=user.role
        )
        if password is None:
            accounts.send_invitation(self._principal, user)
            return NewCredentials(user, invited=True)
        return NewCredentials(user, password)

    def update(
        self,
        user_id: str,
        *,
        name: str | None = None,
        email: str | None = None,
        role: Role | str | None = None,
        is_active: bool | None = None,
        max_open_leads: int | None = None,
        clear_max_open_leads: bool = False,
    ) -> User:
        """Change a person. `max_open_leads` sets their own limit; `clear_max_open_leads` returns
        them to the business default (Week 8)."""
        from app.domain.assignment import AssignReason
        from app.services.assignment import release_open_leads

        user = self._users.get_or_raise(user_id)
        changes: dict[str, object] = {}
        if clear_max_open_leads and user.max_open_leads is not None:
            changes["max_open_leads"] = [user.max_open_leads, None]
            user.max_open_leads = None
        elif max_open_leads is not None and max_open_leads != user.max_open_leads:
            if not 1 <= max_open_leads <= 500:
                raise RuleViolation("The open-lead limit must be between 1 and 500")
            changes["max_open_leads"] = [user.max_open_leads, max_open_leads]
            user.max_open_leads = max_open_leads
        if name is not None and " ".join(name.split())[:255] != user.name:
            changes["name"] = [user.name, " ".join(name.split())[:255]]
            user.name = " ".join(name.split())[:255]
        if email is not None and _checked_email(email) != user.email:
            changes["email_address"] = self._change_email(user, _checked_email(email))
        if role is not None and Role(role) != user.role:
            self._not_yourself(user, "change your own role")
            self._keep_an_admin(user, losing="role")
            changes["role"] = [user.role, str(Role(role))]
            user.role = Role(role)
            if user.role == Role.SALESPERSON:
                ensure_referral_code(self._session, user)
            else:  # admins don't own leads (Week 8): theirs go back to the queue
                changes["leads_returned_to_queue"] = release_open_leads(
                    self._session, user, self._principal, AssignReason.OWNER_NOT_SALESPERSON
                )
        if is_active is not None and is_active != user.is_active:
            if not is_active:
                self._not_yourself(user, "deactivate yourself")
                self._keep_an_admin(user, losing="active")
            user.is_active = is_active
            user.token_version += 1  # signed out everywhere, now (and a reactivated account starts fresh)
            returned = 0 if is_active else release_open_leads(self._session, user, self._principal)
            self._audit.record(
                AuditAction.USER_REACTIVATED if is_active else AuditAction.USER_DEACTIVATED,
                target_type="user",
                target_id=user.user_id,
                email=user.email,
                leads_returned_to_queue=returned or None,
            )
        if changes:
            self._audit.record(
                AuditAction.USER_UPDATED,
                target_type="user",
                target_id=user.user_id,
                email=user.email,
                **changes,
            )
        self._session.flush()
        return user

    def rotate_referral_code(self, user_id: str) -> User:
        """A new code for a salesperson's link (e.g. the old one was misused). The old one stops working."""
        user = self._users.get_or_raise(user_id)
        if user.role != Role.SALESPERSON:
            raise RuleViolation("Only salespeople have a referral link")
        old = user.referral_code
        user.referral_code = None
        ensure_referral_code(self._session, user)
        self._audit.record(
            AuditAction.REFERRAL_CODE_ROTATED, target_type="user", target_id=user.user_id,
            email=user.email, old=old, new=user.referral_code,
        )  # fmt: skip
        return user

    def _change_email(self, user: User, new: str) -> list[str]:
        """An admin corrects someone's email (Week 13). Their sessions end; both addresses are told."""
        from app.mail import outbox, templates
        from app.services.accounts import AccountService

        self._not_yourself(user, "change your own email here - use the You page")
        if UserRepository.email_taken(self._session, new):
            raise Conflict(f"{new} already has an account")
        old = user.email
        user.email = new
        user.email_verified_at = None
        user.token_version += 1
        when = AccountService._when(utcnow())
        for to in (old, new):
            outbox.queue(
                self._session,
                templates.email_changed(
                    business=user.business.business_name, name=user.name, old=old, new=new, when=when
                ),
                to=to,
                business_id=user.business_id,
            )
        if not user.password_hash:  # still invited: the invitation goes to the right address
            AccountService(self._session, self._ip).send_invitation(self._principal, user, resend=True)
        return [old, new]

    def reset_password(self, user_id: str, method: str = "password") -> NewCredentials:
        """`method="email"` (Week 13): a reset code by email - nothing secret passes through the admin.
        `method="password"`: a temporary password to hand over. Someone still invited gets the
        invitation again instead."""
        from app.services.accounts import AccountService

        user = self._users.get_or_raise(user_id)
        self._not_yourself(user, "reset your own password here - use Change password")
        accounts = AccountService(self._session, self._ip)
        if method == "email":
            if not accounts.can_email():
                raise RuleViolation("Email is not set up on the server. Make a temporary password instead.")
            if not user.password_hash:
                accounts.send_invitation(self._principal, user, resend=True)
                return NewCredentials(user, invited=True)
            accounts.send_reset_code(self._principal, user)
            return NewCredentials(user, emailed=True)
        password = temporary_password()
        user.password_hash = hash_password(password)
        user.must_change_password = True
        user.token_version += 1
        user.password_changed_at = utcnow()
        SignInGuard(self._session).unlock(user.email)  # a new password ends any lockout (D-052)
        self._audit.record(
            AuditAction.PASSWORD_RESET, target_type="user", target_id=user.user_id, email=user.email
        )
        AccountService(self._session, self._ip).notify_password_changed(
            user, "Your admin made you a temporary password"
        )
        return NewCredentials(user, password)

    def sign_in_state(self, user: User) -> LockState:
        """Whether repeated wrong passwords have locked this person out (Week 9)."""
        return SignInGuard(self._session).state(user.email)

    def unlock(self, user_id: str) -> User:
        """Let someone sign in again after too many wrong passwords. Audited."""
        user = self._users.get_or_raise(user_id)
        state = self.sign_in_state(user)
        SignInGuard(self._session).unlock(user.email)
        self._audit.record(
            AuditAction.LOGIN_UNLOCKED,
            target_type="user",
            target_id=user.user_id,
            email=user.email,
            was_locked=state.locked,
            failures=state.failures_in_a_row,
        )
        return user

    # ------------------------------------------------------------------ rules

    def delete(self, user_id: str) -> None:
        """Delete someone's account (Week 14, D-077): anonymised, signed out, leads to the queue."""
        from app.services.profile import erase_account

        user = self._users.get_or_raise(user_id)
        self._not_yourself(user, "delete your own account here - use the You page")
        erase_account(self._session, user, self._principal, by_admin=True, ip=self._ip)

    def _not_yourself(self, user: User, what: str) -> None:
        if user.user_id == self._principal.user_id:
            raise RuleViolation(f"You can't {what}. Ask another admin.")

    def _keep_an_admin(self, user: User, losing: str) -> None:
        """`user` is about to stop being an active admin: make sure another one remains."""
        if user.role == Role.ADMIN and user.is_active and self._users.active_admin_count() <= 1:
            what = "change the role of" if losing == "role" else "deactivate"
            raise RuleViolation(f"You can't {what} the last active admin. Make someone else an admin first.")


def ensure_referral_code(session: Session, user: User) -> None:
    """Give a salesperson a referral code if they have none (unique in the installation)."""
    if user.referral_code or user.role != Role.SALESPERSON:
        return
    from sqlalchemy import select

    from app.domain.referral import new_code

    while True:
        code = new_code()
        if session.scalar(select(User.user_id).where(User.referral_code == code)) is None:
            user.referral_code = code
            session.flush()
            return


class BusinessService:
    """Setting up a business with its first admin (first start, scripts, tests)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def register(
        self,
        *,
        admin_email: str,
        admin_password: str,
        business_name: str = "",
        product_category: str = "",
        admin_name: str = "",
    ) -> User:
        email = _checked_email(admin_email)
        validate_password(admin_password, email, name=admin_name, business=business_name)
        if UserRepository.email_taken(self._session, email):
            raise Conflict(f"{email} already has an account")
        business = Business(business_name=business_name, product_category=product_category)
        self._session.add(business)
        self._session.flush()
        admin = UserRepository(self._session, business.business_id).add(
            User(
                email=email,
                name=admin_name,
                role=Role.ADMIN,
                password_hash=hash_password(admin_password),
                password_changed_at=utcnow(),
            )
        )
        AuditService(self._session, Principal.system(business.business_id)).record(
            AuditAction.USER_CREATED,
            target_type="user",
            target_id=admin.user_id,
            email=email,
            role=Role.ADMIN,
        )
        return admin
