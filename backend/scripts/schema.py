"""The database's schema version, and stepping it back (Week 14, D-083).

    python -m scripts.schema                  # prints the version, e.g. 0014
    python -m scripts.schema downgrade 0013   # undo the changes made after 0013

deploy/update.py records the version before and after each update, and uses
`downgrade` for a manual rollback (`deploy/update.py --rollback`), so data written since
the update is kept. Stop the app first: nothing may write while the tables change.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _config():  # noqa: ANN202
    from alembic.config import Config

    from app.config import get_settings

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = get_settings().database_url
    return cfg


def current() -> str:
    from sqlalchemy import create_engine, inspect, text

    from app.config import get_settings

    engine = create_engine(get_settings().database_url)
    with engine.connect() as conn:
        if "alembic_version" not in inspect(conn).get_table_names():
            return "none"
        return conn.execute(text("select version_num from alembic_version")).scalar() or "none"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", nargs="?", default="current", choices=["current", "downgrade"])
    parser.add_argument("revision", nargs="?", help="the version to go back to, e.g. 0013")
    args = parser.parse_args(argv)
    if args.command == "current":
        print(current())
        return 0
    if not args.revision or not re.fullmatch(r"\d{4}", args.revision):
        print("Give the version to go back to, e.g. 0013", file=sys.stderr)
        return 2
    from alembic import command

    before = current()
    if before == args.revision:
        print(f"Already at {before}.")
        return 0
    if before != "none" and before < args.revision:
        print(f"The database is at {before}, older than {args.revision}: nothing to undo.", file=sys.stderr)
        return 2
    command.downgrade(_config(), args.revision)
    print(f"Schema {before} -> {current()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
