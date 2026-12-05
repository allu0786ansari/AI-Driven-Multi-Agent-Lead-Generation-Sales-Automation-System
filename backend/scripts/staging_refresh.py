"""Fill a staging copy with production's data, anonymised (Week 14, D-082).

Run on the STAGING server (it refuses where APP_ENV=production):

    python -m scripts.staging_refresh BACKUP --password STAGING-PASSWORD [--restore]

BACKUP is a production backup: an app-<time>.db, or an encrypted off-site copy (.enc) with
production's key in PROD_BACKUP_ENCRYPTION_KEY (or --key). The result is written to
BACKUP_DIR as staging-refresh-<time>.db; with --restore it also replaces this server's
database (stop the app first). In Docker:

    docker compose ... stop app
    docker compose ... run --rm -v /path/on/host:/import app \\
        python -m scripts.staging_refresh /import/app-20261208.db --password '...' --restore
    docker compose ... start app

What changes in the copy:
  customers   names, phones, emails, Instagram/Messenger/Facebook IDs, summaries and the
              text of every message are replaced ("Customer 17", "+910000000017",
              "[inbound message, 42 characters]"); the city is removed from their details
  raw data    webhook payloads, Meta feedback payloads, alert texts, queued emails deleted
  the team    everyone keeps their name, email and role; every password becomes
              STAGING-PASSWORD; sessions, reset codes, phones for push and Telegram chat
              IDs are removed (staging never alerts anyone's phone)
  audit log   emptied (it names customers; a staging log starts fresh)
Products, settings, statuses, scores, credits and timestamps stay, so reports and flows
behave as in production.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

TRIGGERS_SQL = "select name, sql from sqlite_master where type = 'trigger' and tbl_name = 'audit_log'"


class RefreshError(RuntimeError):
    pass


def anonymise(db: Path, password_hash: str) -> dict[str, int]:
    """Anonymise the database file in place. Returns how many rows each step changed."""
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    done: dict[str, int] = {}
    try:
        cur = con.cursor()
        ids = [r["lead_id"] for r in cur.execute("select lead_id from leads order by created_at, lead_id")]
        for n, lead_id in enumerate(ids, start=1):
            cur.execute(
                """update leads set
                     name = case when name is null then null else ? end,
                     contact_phone = case when contact_phone is null then null else ? end,
                     contact_email = case when contact_email is null then null else ? end,
                     instagram_scoped_id = case when instagram_scoped_id is null then null else ? end,
                     messenger_scoped_id = case when messenger_scoped_id is null then null else ? end,
                     facebook_user_id = case when facebook_user_id is null then null else ? end,
                     meta_lead_id = case when meta_lead_id is null then null else ? end,
                     ctwa_clid = case when ctwa_clid is null then null else ? end,
                     conversation_summary = case when conversation_summary is null then null
                                                 else '(anonymised for staging)' end,
                     qualify_slots = json_remove(coalesce(qualify_slots, '{}'), '$.city', '$.name', '$.phone')
                   where lead_id = ?""",
                (
                    f"Customer {n}", f"+91{n:010d}", f"customer{n}@example.invalid",
                    f"staging-ig-{n}", f"staging-msgr-{n}", f"staging-fb-{n}",
                    f"staging-lead-{n}", f"staging-clid-{n}", lead_id,
                ),
            )  # fmt: skip
        done["customers"] = len(ids)
        done["messages"] = cur.execute(
            """update messages set
                 text = case when text is null or text = '' then text
                             else '[' || direction || ' message, ' || length(text) || ' characters]' end,
                 payload = '{}', error = null"""
        ).rowcount
        done["lead_activity"] = cur.execute(
            "update lead_activity set detail = json_remove(coalesce(detail, '{}'), '$.text', '$.note')"
        ).rowcount
        done["notifications"] = cur.execute(
            "update notifications set title = '(alert, anonymised for staging)', body = '', error = null"
        ).rowcount
        cur.execute("update meta_events set payload = '{}'")
        cur.execute("update lead_assignments set note = null")
        for table in (
            "inbound_events", "outbound_emails", "notification_deliveries", "user_tokens",
            "user_sessions", "revoked_tokens", "push_subscriptions", "rate_limit_hits",
            "sign_in_attempts", "error_events", "error_groups", "system_status",
        ):  # fmt: skip
            done[table] = cur.execute(f"delete from {table}").rowcount  # noqa: S608 - fixed names
        cur.execute("update alert_preferences set telegram_chat_id = null, email_on = 0, push_on = 0")
        done["team"] = cur.execute(
            """update users set password_hash = ?, must_change_password = 0,
                 token_version = token_version + 1
               where deleted_at is null and password_hash != ''""",
            (password_hash,),
        ).rowcount
        # The audit log refuses changes (D-054); a staging copy starts a fresh one.
        triggers = cur.execute(TRIGGERS_SQL).fetchall()
        for t in triggers:
            cur.execute(f"drop trigger {t['name']}")
        done["audit_log"] = cur.execute("delete from audit_log").rowcount
        for t in triggers:
            cur.execute(t["sql"])
        con.commit()
        cur.execute("vacuum")
        ok = cur.execute("pragma integrity_check").fetchone()[0]
        if ok != "ok":
            raise RefreshError(f"integrity check failed: {ok}")
    finally:
        con.close()
    return done


def _source(path: Path, key: str | None, workdir: Path) -> Path:
    if path.suffix == ".enc":
        from app.ops.crypto import decrypt_file, parse_key

        text = key or os.environ.get("PROD_BACKUP_ENCRYPTION_KEY", "")
        if not text:
            raise RefreshError(
                "An encrypted copy needs production's key: set PROD_BACKUP_ENCRYPTION_KEY or --key"
            )
        out = workdir / "decrypted.db"
        decrypt_file(path, out, parse_key(text))
        return out
    copy = workdir / "copy.db"
    shutil.copy2(path, copy)
    return copy


def main(argv: list[str] | None = None) -> int:
    from app.auth.security import hash_password, password_problems
    from app.config import get_settings

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("backup", type=Path, help="a production backup (.db) or encrypted copy (.enc)")
    parser.add_argument("--password", required=True, help="the password every staging account gets")
    parser.add_argument("--key", help="production's BACKUP_ENCRYPTION_KEY, for a .enc file")
    parser.add_argument("--restore", action="store_true", help="also replace this server's database")
    args = parser.parse_args(argv)

    settings = get_settings()
    if settings.app_env == "production":
        print(
            "This is a production server (APP_ENV=production). Run it on the staging server.", file=sys.stderr
        )
        return 2
    problems = password_problems(args.password)
    if problems:
        print(f"Choose another staging password: {problems[0]}", file=sys.stderr)
        return 2
    if not args.backup.exists():
        print(f"No such file: {args.backup}", file=sys.stderr)
        return 2

    from app.backup import backup_dir, check, restore

    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = _source(args.backup, args.key, Path(tmp))
            check(work)
            done = anonymise(work, hash_password(args.password))
            stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
            out = backup_dir() / f"staging-refresh-{stamp}.db"
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(work, out)
    except (RefreshError, OSError, sqlite3.Error, ValueError) as exc:
        print(f"Refresh stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Anonymised copy: {out}")
    print("  " + ", ".join(f"{k} {v}" for k, v in done.items() if v))
    if args.restore:
        safety = restore(out)
        print(f"This server's database is now the copy (the previous one is kept as {safety.name}).")
        print("Start the app; everyone signs in with their own email and the staging password.")
    else:
        print(f"To use it: stop the app, then python -m scripts.backup restore {out.name} --yes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
