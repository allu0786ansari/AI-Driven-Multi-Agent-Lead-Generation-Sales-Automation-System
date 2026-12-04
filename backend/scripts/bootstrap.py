"""Container start-up (Docker): get everything ready, then run the server.

    python -m scripts.bootstrap          # prepare only
    python -m scripts.bootstrap serve    # prepare, then start the web server (the image's default)

Steps, all safe to repeat on every start:
1. Refuse to start on an unsafe configuration: the default JWT_SECRET (anyone
   could sign tokens with the published default), unsigned webhooks, an off-site
   backup without its key ... (app/ops/config_check.py; Week 11). Warnings are printed.
2. Bring the database up to date (Alembic migrations).
3. If there is no account yet and INITIAL_USER_EMAIL / INITIAL_USER_PASSWORD
   are set, create it (business name from INITIAL_BUSINESS_NAME or BUSINESS_NAME).
4. If the business has no products and LOAD_CATALOG_ON_START is not "false",
   import the catalog at CATALOG_PATH.

One server process only: the background worker (webhooks, outbox, follow-ups,
backups) runs inside it, so do not start several replicas.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from app.config import BACKEND_DIR, get_settings

log = logging.getLogger("bootstrap")


def _say(msg: str) -> None:
    print(f"[bootstrap] {msg}", flush=True)


def check_secrets() -> bool:
    """Refuse to start on an unsafe configuration (app/ops/config_check.py); report the rest."""
    from app.ops import config_check

    ok = True
    for f in config_check.findings(get_settings()):
        if f.level == "error":
            _say(f"cannot start: {f.text}")
            ok = False
        else:
            _say(f"warning: {f.text}")
    return ok


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    url = get_settings().database_url
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")
    _say("database is up to date")


def first_account_and_catalog() -> None:
    from sqlalchemy import func, select

    from app.auth.security import password_problems
    from app.catalog.loader import CatalogError, import_catalog, load_catalog_file
    from app.db.models import Product, User
    from app.db.session import init_engine, session_scope
    from app.domain.email import EmailProblem, validate_email
    from app.services.team import BusinessService

    init_engine(get_settings().database_url)
    with session_scope() as s:
        users = s.scalars(select(User).order_by(User.created_at)).all()
        if not users:
            email = os.getenv("INITIAL_USER_EMAIL", "").strip()
            password = os.getenv("INITIAL_USER_PASSWORD", "")
            if not (email and password):
                _say(
                    "no account yet: set INITIAL_USER_EMAIL and INITIAL_USER_PASSWORD, or run "
                    "docker compose exec app python -m scripts.create_user --email you@example.com"
                )
                return
            name = os.getenv("INITIAL_BUSINESS_NAME") or get_settings().business_name
            problems = password_problems(password, email=email, business=name)
            if problems:  # Week 13: the same rules as everywhere (15+ characters ...)
                _say(f"INITIAL_USER_PASSWORD can't be used: {problems[0]} No account created.")
                return
            try:
                email = validate_email(email)
            except EmailProblem as exc:
                _say(f"INITIAL_USER_EMAIL can't be used: {exc}. No account created.")
                return
            users = [
                BusinessService(s).register(admin_email=email, admin_password=password, business_name=name)
            ]
            _say(f"created the first account (admin): {email}")
        user = users[0]
        if os.getenv("LOAD_CATALOG_ON_START", "true").strip().lower() in ("0", "false", "no"):
            return
        has_products = s.scalar(select(func.count()).where(Product.business_id == user.business_id))
        if has_products:
            return
        path = get_settings().catalog_path
        try:
            result = import_catalog(s, user.business_id, load_catalog_file(path))
        except (CatalogError, OSError) as exc:
            _say(
                f"catalog not loaded ({exc}); add products on the Products page or with scripts.load_catalog"
            )
            return
        _say(f"loaded the catalog from {path}: {result}")


def check_writable() -> None:
    """Warn early, with the fix, when a folder the server writes to is not writable.

    Typical case: on a Linux host, Docker creates the ./exports bind mount owned by
    root, while the server runs as user 10001 (Docker Desktop on Windows/macOS is fine).
    """
    s = get_settings()
    folders = (
        {"lead mirror (SHEETS_CSV_PATH)": Path(s.sheets_csv_path).parent} if s.sheets_mode == "csv" else {}
    )
    folders["backups (BACKUP_DIR)"] = Path(s.backup_dir)
    for what, folder in folders.items():
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / ".write-test"
            probe.write_text("ok")
            probe.unlink()
        except OSError:
            uid = getattr(os, "getuid", lambda: 10001)()  # os.getuid does not exist on Windows
            gid = getattr(os, "getgid", lambda: 10001)()
            _say(
                f"warning: cannot write to {folder} for the {what}. On a Linux host run once: "
                f"sudo chown -R {uid}:{gid} <the folder mounted at {folder}>"
            )


def serve() -> None:
    port = os.getenv("PORT", "8000")
    args = [
        "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", port,
        "--proxy-headers", "--forwarded-allow-ips", os.getenv("FORWARDED_ALLOW_IPS", "*"),
    ]  # fmt: skip
    _say(f"starting the server on port {port}")
    os.chdir(BACKEND_DIR)
    os.execvp(args[0], args)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not check_secrets():
        return 2
    migrate()
    first_account_and_catalog()
    check_writable()
    if argv[:1] == ["serve"]:
        serve()  # does not return
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
