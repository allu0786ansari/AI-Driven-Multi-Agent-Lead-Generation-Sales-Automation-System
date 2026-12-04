"""The go-live checklist from the command line (Week 12; the same as Settings -> Go-live checklist).

    python -m scripts.golive            # every check, grouped; exit 1 if anything is "bad"
    docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env exec app python -m scripts.golive

Guide: docs/go_live.md
"""

from __future__ import annotations

import sys

from sqlalchemy import select

from app.config import get_settings
from app.db.models import Business
from app.db.session import init_engine, session_scope
from app.ops.golive import GoLiveCheck

MARK = {"ok": "OK  ", "warn": "WARN", "bad": "BAD ", "skip": "--  "}


def main() -> int:
    init_engine(get_settings().database_url)
    with session_scope() as s:
        business_id = s.scalar(select(Business.business_id).where(Business.is_active.is_(True)))
        if business_id is None:
            print("No business yet: create the first account (python -m scripts.create_user).")
            return 1
        result = GoLiveCheck(s, business_id).run()
    area = None
    for item in result["items"]:
        if item["area"] != area:
            area = item["area"]
            print(f"\n{area}")
        print(f"  {MARK[item['status']]} {item['label']}: {item['detail']}")
        if item["fix"] and item["status"] in ("bad", "warn"):
            print(f"         -> {item['fix']}")
    c = result["counts"]
    print(f"\n{c['ok']} ok, {c['warn']} to look at, {c['bad']} to fix, {c['skip']} not used.")
    print(
        "READY for real customers."
        if result["ready"]
        else "NOT READY yet: fix the BAD lines (docs/go_live.md)."
    )
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
