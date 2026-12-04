"""Database backups from the command line (the server also makes one every day).

    python -m scripts.backup                 # back up now
    python -m scripts.backup list            # the backups there are, newest first
    python -m scripts.backup restore FILE    # put a backup back (stop the server first!)

Off-site copies (Week 11; set OFFSITE_BACKUP and BACKUP_ENCRYPTION_KEY in .env):
    python -m scripts.backup keygen          # a new BACKUP_ENCRYPTION_KEY (keep a copy elsewhere!)
    python -m scripts.backup offsite         # back up now and copy it off the machine
    python -m scripts.backup offsite-list    # the encrypted copies stored off the machine
    python -m scripts.backup offsite-fetch NAME   # download + decrypt + check into BACKUP_DIR
    python -m scripts.backup decrypt FILE.enc OUT.db   # a copy you downloaded yourself

Backups live in BACKUP_DIR (default backend/data/backups; /data/backups in Docker).
Restore keeps the current database next to it as "app.db.before-restore-<time>".
In Docker:  docker compose stop app
            docker compose run --rm app python -m scripts.backup restore /data/backups/<file>
            docker compose start app
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.backup import BackupError, backup_dir, backup_now, list_backups, restore
from app.ops import crypto, offsite

COMMANDS = ["now", "list", "restore", "keygen", "offsite", "offsite-list", "offsite-fetch", "decrypt"]


def _restore(file: str, yes: bool) -> int:
    path = Path(file)
    if not path.exists():
        path = backup_dir() / file
    if not path.exists():
        print(f"No backup {file}", file=sys.stderr)
        return 2
    if not yes:
        answer = input("Stop the server first. Replace the database with this backup? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return 1
    safety = restore(path)
    print(f"Restored {path.name}. The previous database is kept as {safety}.")
    return 0


def _offsite_now() -> int:
    from app.config import get_settings
    from app.db.session import init_engine, session_scope

    info = backup_now()
    print(f"Backed up to {info.path} ({info.size // 1024} KB)")
    init_engine(get_settings().database_url)
    with session_scope() as s:
        result = offsite.run(s)
    print(f"Copied off the machine as {result['name']} ({result['target']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", nargs="?", choices=COMMANDS, default="now")
    parser.add_argument(
        "file", nargs="?", help="backup to restore / off-site copy to fetch / file to decrypt"
    )
    parser.add_argument("out", nargs="?", help="decrypt: where to write the database")
    parser.add_argument("--yes", action="store_true", help="restore without asking (server already stopped)")
    args = parser.parse_args(argv)
    try:
        if args.command == "now":
            info = backup_now()
            print(f"Backed up to {info.path} ({info.size // 1024} KB)")
        elif args.command == "list":
            backups = list_backups()
            if not backups:
                print(f"No backups in {backup_dir()} yet.")
            for b in backups:
                print(f"{b.created_at:%Y-%m-%d %H:%M} UTC  {b.size // 1024:>7} KB  {b.path.name}")
        elif args.command == "restore":
            if not args.file:
                print("Which backup? python -m scripts.backup list", file=sys.stderr)
                return 2
            return _restore(args.file, args.yes)
        elif args.command == "keygen":
            print("Add this line to backend/.env, and keep a copy somewhere other than this computer")
            print("(a password manager). Without it the off-site copies cannot be read by anyone.\n")
            print(f"BACKUP_ENCRYPTION_KEY={crypto.new_key()}")
        elif args.command == "offsite":
            return _offsite_now()
        elif args.command == "offsite-list":
            target = offsite.get_target()
            copies = sorted(target.list(offsite.BACKUPS), key=lambda c: c.name, reverse=True)
            print(f"Off-site copies in {target.description}:")
            if not copies:
                print("  none yet")
            for c in copies:
                print(f"  {c.size // 1024:>7} KB  {Path(c.name).name}")
        elif args.command == "offsite-fetch":
            if not args.file:
                print("Which copy? python -m scripts.backup offsite-list", file=sys.stderr)
                return 2
            local = offsite.fetch(args.file)
            print(f"Downloaded, decrypted and checked: {local}")
            print(f"To use it (server stopped): python -m scripts.backup restore {local.name}")
        else:  # decrypt
            if not (args.file and args.out):
                print("Usage: python -m scripts.backup decrypt FILE.enc OUT.db", file=sys.stderr)
                return 2
            out = offsite.decrypt_local(Path(args.file), Path(args.out))
            print(f"Decrypted and checked: {out}")
    except (BackupError, offsite.OffsiteError, crypto.BackupCryptoError, OSError) as exc:
        print(f"Backup error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
