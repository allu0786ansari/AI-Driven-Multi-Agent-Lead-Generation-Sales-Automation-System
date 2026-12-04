"""Create a sign-in account from the command line.

First account (no business yet) - creates the business and its first admin:
    python -m scripts.create_user --email you@example.com --business-name "My Store"

Later - adds a person to the business (normally done on the Team page). Also the
way back in if every admin has lost access:
    python -m scripts.create_user --email ravi@example.com --name Ravi --role salesperson
    python -m scripts.create_user --email backup-admin@example.com --role admin

You will be asked for the password (or pass --password for automation).
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import func, inspect, select

from app.auth.security import PasswordPolicyError, hash_password, validate_password
from app.db.enums import Role
from app.db.models import User
from app.db.session import get_engine, session_scope
from app.db.tenancy import resolve_business_id
from app.domain.audit import AuditAction
from app.domain.errors import DomainError
from app.domain.principal import Principal
from app.repositories.users import UserRepository, normalize_email
from app.services.audit import AuditService
from app.services.team import BusinessService, ensure_referral_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--email", required=False, help="required unless --count")
    parser.add_argument("--name", default="")
    parser.add_argument(
        "--role",
        choices=[r.value for r in Role],
        default=None,
        help="admin or salesperson (default: admin for the first account, salesperson after that)",
    )
    parser.add_argument("--business-name", default="", help="Only used when creating the business")
    parser.add_argument("--product-category", default="", help="Only used when creating the business")
    parser.add_argument("--password", help="If omitted, you will be prompted (recommended)")
    parser.add_argument("--count", action="store_true", help="only print how many accounts exist (Week 11)")
    args = parser.parse_args(argv)

    if not inspect(get_engine()).has_table("businesses"):
        print("Database tables not found or out of date. Run:  alembic upgrade head", file=sys.stderr)
        return 1
    if args.count:
        with session_scope() as s:
            print(s.scalar(select(func.count()).select_from(User)))
        return 0
    if not args.email:
        parser.error("--email is required")

    password = args.password
    if password is None:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            print("Passwords do not match.", file=sys.stderr)
            return 1
    try:
        validate_password(password)
        with session_scope() as s:
            business_id = resolve_business_id(s)
            if business_id is None:
                user = BusinessService(s).register(
                    admin_email=args.email,
                    admin_password=password,
                    admin_name=args.name,
                    business_name=args.business_name,
                    product_category=args.product_category,
                )
                print(f"Created user {user.email} (admin of a new business, business_id={user.business_id})")
                return 0
            email = normalize_email(args.email)
            if UserRepository.email_taken(s, email):
                print(f"Error: {email} already has an account", file=sys.stderr)
                return 1
            role = Role(args.role or Role.SALESPERSON)
            user = UserRepository(s, business_id).add(
                User(email=email, name=args.name, role=role, password_hash=hash_password(password))
            )
            ensure_referral_code(s, user)
            AuditService(s, Principal.system(business_id)).record(
                AuditAction.USER_CREATED, target_type="user", target_id=user.user_id, email=email, role=role,
                via="command line",
            )  # fmt: skip
            print(f"Created user {user.email} ({role}, business_id={business_id})")
    except (PasswordPolicyError, DomainError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
