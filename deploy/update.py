#!/usr/bin/env python3
"""Update the lead desk safely, with an automatic rollback (Week 11, D-062).

    python3 deploy/update.py                         # server: newest main, Caddy compose file
    python  deploy\\update.py --compose docker-compose.yml --env-file ""   # office PC (Docker Desktop)
    python3 deploy/update.py --ref v0.12.0            # a specific version (tag or commit)
    python3 deploy/update.py --dry-run                # show what would happen
    python3 deploy/update.py --rollback               # Week 14: back to the version before the last update
    python3 deploy/update.py --history                # the updates and rollbacks done here

What it does:
  1. Refuses if files in this folder were edited by hand (they would be lost).
  2. Backs up the database inside the running app.
  3. Builds the new version while the old one keeps serving.
  4. Swaps the app container. The new version upgrades the database on start.
  5. Waits for the new version to report healthy (Docker health check).
  6. If it does not: puts the previous code AND the pre-update database back, starts
     the previous version, and waits for it to be healthy again. Nothing a customer
     wrote during the few minutes is lost from Meta's side (Meta retries webhooks),
     but changes made in the dashboard during the failed attempt are rolled back.

Manual rollback (Week 14, D-083), when a problem shows up hours or days after an update:
  1. Backs up the database.
  2. Stops the app and steps the database schema back to the previous version's
     (scripts/schema.py downgrade) - data written since the update is KEPT, except what
     only the newer version stored (its new tables or columns).
  3. Builds and starts the previous version and waits for it to be healthy.
  4. If that fails, puts this version and the backup from step 1 back.
Each rollback goes one update further back (the history is in deploy/.deploy-history.json).

Needs only Python 3.9+, git and Docker with the compose plugin. Run it from anywhere.
Exit codes: 0 updated (or already up to date), 1 nothing changed (refused / build
failed), 2 the update failed and was rolled back, 3 rollback failed (see the message).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HISTORY = ROOT / "deploy" / ".deploy-history.json"


class UpdateError(RuntimeError):
    pass


def _read_only(args: Sequence[str]) -> bool:
    """Commands a dry run still runs: they only look."""
    if args[:2] == ("git", "status") or args[:2] == ("git", "rev-parse") or args[:2] == ("git", "log"):
        return True
    if args[:2] == ("docker", "inspect"):
        return True
    return args[:2] == ("docker", "compose") and any(a in ("config", "ps") for a in args[2:])


@dataclass
class Runner:
    """Runs commands in the repository folder; `dry_run` only prints them."""

    dry_run: bool = False
    log: list[str] = field(default_factory=list)

    def __call__(self, *args: str, check: bool = True, capture: bool = True) -> str:
        line = " ".join(args)
        self.log.append(line)
        if self.dry_run and not _read_only(args):
            print(f"  (dry run) {line}")
            return ""
        result = subprocess.run(args, cwd=ROOT, capture_output=capture, text=True)  # noqa: S603
        if check and result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()[-5:]
            raise UpdateError(f"`{line}` failed:\n    " + "\n    ".join(detail))
        return (result.stdout or "").strip()


@dataclass
class Updater:
    run: Callable[..., str]
    compose_file: str = "deploy/docker-compose.prod.yml"
    env_file: str = "deploy/.env"
    service: str = "app"
    timeout: float = 300.0
    sleep: Callable[[float], None] = time.sleep
    say: Callable[[str], None] = print
    # Read at construction (not import), so tests that point HISTORY elsewhere never touch the real one.
    history_file: Path = field(default_factory=lambda: HISTORY)

    # ------------------------------------------------------------------ helpers

    def compose(self, *args: str, **kw: object) -> str:
        base = ["docker", "compose", "-f", self.compose_file]
        if self.env_file:
            base += ["--env-file", self.env_file]
        return self.run(*base, *args, **kw)

    def image(self) -> str:
        config = json.loads(self.compose("config", "--format", "json") or "{}")
        image = config.get("services", {}).get(self.service, {}).get("image")
        if not image:
            raise UpdateError(f"the compose file has no image name for the {self.service!r} service")
        return image

    def backup(self) -> str:
        """Back up inside the running app; returns the backup's file name."""
        try:
            out = self.compose("exec", "-T", self.service, "python", "-m", "scripts.backup", "now")
        except UpdateError:
            self.say("  the app is not running; backing up with a one-off container")
            out = self.compose(
                "run", "--rm", "--no-deps", self.service, "python", "-m", "scripts.backup", "now"
            )
        match = re.search(r"Backed up to (\S+)", out)
        if not match:
            raise UpdateError(f"could not read the backup's name from: {out[-300:]}")
        return Path(match.group(1)).name

    def schema(self) -> str:
        """The database's schema version (e.g. "0014"), read inside the running app."""
        out = self.compose("exec", "-T", self.service, "python", "-m", "scripts.schema", check=False)
        last = out.strip().splitlines()[-1] if out.strip() else ""
        return last if re.fullmatch(r"\d{4}|none", last) else "unknown"

    def history(self) -> list[dict[str, object]]:
        try:
            return json.loads(self.history_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def record(self, **entry: object) -> None:
        items = self.history()
        items.append({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **entry})
        try:
            self.history_file.write_text(json.dumps(items[-50:], indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            self.say(f"  (could not write {self.history_file.name}: {exc})")

    def build(self, commit: str) -> None:
        self.compose("build", "--build-arg", f"GIT_COMMIT={commit}", self.service)

    def wait_healthy(self) -> bool:
        """True once the app's Docker health check says healthy; False if unhealthy or it keeps restarting."""
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            cid = self.compose("ps", "-q", self.service, check=False)
            if cid:
                state = self.run(
                    "docker", "inspect", "--format",
                    "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} "
                    "{{.RestartCount}}",
                    cid.splitlines()[0], check=False,
                )  # fmt: skip
                parts = state.split()
                if len(parts) == 3:
                    status, health, restarts = parts
                    self.say(f"  app: {status}, health: {health}")
                    if health == "healthy":
                        return True
                    if health == "unhealthy" or status in ("exited", "dead") or int(restarts or 0) > 0:
                        return False
            self.sleep(5)
        self.say("  gave up waiting")
        return False

    # ------------------------------------------------------------------ the update

    def update(self, ref: str, fetch: bool = True, force: bool = False) -> int:
        if self.run("git", "status", "--porcelain", "--untracked-files=no"):
            self.say("Files in this folder were changed by hand (git status). Commit or undo them first.")
            return 1
        old = self.run("git", "rev-parse", "HEAD")
        if fetch:
            self.run("git", "fetch", "--tags", "--quiet", "origin")
        new = self.run("git", "rev-parse", f"{ref}^{{commit}}")
        if new == old and not force:
            self.say(f"Already at {ref} ({old[:8]}). Nothing to do.")
            return 0
        self.say(f"Updating {old[:8]} -> {new[:8]} ({ref})")
        changes = self.run("git", "log", "--oneline", f"{old}..{new}", check=False)
        if changes:
            self.say("  " + "\n  ".join(changes.splitlines()[:15]))

        image = self.image()
        rollback_image = f"{image.rsplit(':', 1)[0]}:rollback"
        self.say("1/5 Backing up the database")
        backup = self.backup()
        self.say(f"  {backup}")
        schema_before = self.schema()
        self.run("docker", "image", "tag", image, rollback_image)

        self.say("2/5 Building the new version (the current one keeps running)")
        self.run("git", "checkout", "--quiet", new)
        try:
            self.build(new)
        except UpdateError as exc:
            self.run("git", "checkout", "--quiet", old)
            self.say(f"The new version did not build; nothing was changed.\n{exc}")
            return 1

        self.say("3/5 Starting the new version")
        self.compose("up", "-d", "--no-deps", self.service)
        self.say("4/5 Waiting for it to be healthy")
        if self.wait_healthy():
            self.say(f"5/5 Updated to {new[:8]}. The pre-update backup is {backup}.")
            self.record(
                kind="update", from_commit=old, to_commit=new, ref=ref,
                schema_from=schema_before, schema_to=self.schema(), backup=backup,
            )  # fmt: skip
            self.run("docker", "image", "prune", "-f", check=False)
            return 0

        self.say("The new version is not healthy. Rolling back code and database.")
        logs = self.compose("logs", "--tail", "30", self.service, check=False)
        if logs:
            self.say("  last lines of its log:\n    " + "\n    ".join(logs.splitlines()[-30:]))
        try:
            self.run("git", "checkout", "--quiet", old)
            self.run("docker", "image", "tag", rollback_image, image)
            self.compose("stop", self.service)
            self.compose(
                "run",
                "--rm",
                "--no-deps",
                self.service,
                "python",
                "-m",
                "scripts.backup",
                "restore",
                backup,
                "--yes",
            )
            self.compose("up", "-d", "--no-deps", "--force-recreate", self.service)
            if not self.wait_healthy():
                raise UpdateError("the previous version did not become healthy either")
        except UpdateError as exc:
            self.say(
                f"ROLLBACK FAILED: {exc}\nThe database backup from before the update is {backup} "
                "(docs/deployment.md, 'Restore by hand')."
            )
            return 3
        self.say(f"Rolled back to {old[:8]}; the database is as it was before the update ({backup}).")
        return 2

    # ------------------------------------------------------------------ manual rollback

    def last_update(self) -> dict[str, object] | None:
        """The newest update not rolled back yet."""
        undone = {e.get("undoes") for e in self.history() if e.get("kind") == "rollback"}
        for entry in reversed(self.history()):
            if entry.get("kind") == "update" and entry.get("at") not in undone:
                return entry
        return None

    def rollback(self, force: bool = False) -> int:
        if self.run("git", "status", "--porcelain", "--untracked-files=no"):
            self.say("Files in this folder were changed by hand (git status). Commit or undo them first.")
            return 1
        entry = self.last_update()
        if entry is None:
            self.say("No update recorded here to roll back (deploy/.deploy-history.json).")
            return 1
        current = self.run("git", "rev-parse", "HEAD")
        target, done = str(entry["from_commit"]), str(entry["to_commit"])
        if current != done and not force:
            self.say(
                f"The running version is {current[:8]}, not {done[:8]} from the last update. "
                "Use --force to roll back to the version before that update anyway."
            )
            return 1
        schema_to = str(entry.get("schema_from") or "unknown")
        self.say(
            f"Rolling back {current[:8]} -> {target[:8]} (the version before the update of {entry['at']})"
        )

        image = self.image()
        undo_image = f"{image.rsplit(':', 1)[0]}:undo-rollback"
        self.say("1/5 Backing up the database")
        backup = self.backup()
        self.say(f"  {backup}")
        schema_now = self.schema()
        self.run("docker", "image", "tag", image, undo_image)

        self.say("2/5 Building the previous version (the current one keeps running)")
        self.run("git", "checkout", "--quiet", target)
        try:
            self.build(target)
        except UpdateError as exc:
            self.run("git", "checkout", "--quiet", current)
            self.say(f"The previous version did not build; nothing was changed.\n{exc}")
            return 1

        self.say(f"3/5 Stepping the database back: schema {schema_now} -> {schema_to}")
        self.compose("stop", self.service)
        try:
            if schema_to not in ("unknown", "none") and schema_now not in ("unknown", "none", schema_to):
                # Only the newer code knows how to undo its own changes: run its image for this step.
                previous_image = f"{image.rsplit(':', 1)[0]}:previous"
                self.run("docker", "image", "tag", image, previous_image)
                self.run("docker", "image", "tag", undo_image, image)
                try:
                    self.compose(
                        "run", "--rm", "--no-deps", self.service,
                        "python", "-m", "scripts.schema", "downgrade", schema_to,
                    )  # fmt: skip
                finally:
                    self.run("docker", "image", "tag", previous_image, image)
            self.say("4/5 Starting the previous version")
            self.compose("up", "-d", "--no-deps", "--force-recreate", self.service)
            if not self.wait_healthy():
                raise UpdateError("the previous version is not healthy")
        except UpdateError as exc:
            self.say(f"Rollback did not work ({exc}). Putting {current[:8]} and the database back.")
            try:
                self.run("git", "checkout", "--quiet", current)
                self.run("docker", "image", "tag", undo_image, image)
                self.compose("stop", self.service)
                self.compose(
                    "run", "--rm", "--no-deps", self.service,
                    "python", "-m", "scripts.backup", "restore", backup, "--yes",
                )  # fmt: skip
                self.compose("up", "-d", "--no-deps", "--force-recreate", self.service)
                if not self.wait_healthy():
                    raise UpdateError(f"{current[:8]} did not become healthy again")
            except UpdateError as again:
                self.say(f"PUTTING BACK FAILED: {again}\nThe backup from before the rollback is {backup}.")
                return 3
            return 2
        self.say(f"5/5 Rolled back to {target[:8]}. The backup from just before is {backup}.")
        self.record(
            kind="rollback", from_commit=current, to_commit=target, undoes=entry["at"],
            schema_from=schema_now, schema_to=self.schema(), backup=backup,
        )  # fmt: skip
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--ref", default="origin/main", help="version to update to (default: origin/main)")
    parser.add_argument("--compose", default="deploy/docker-compose.prod.yml", help="compose file")
    parser.add_argument("--env-file", default="deploy/.env", help='compose settings file ("" for none)')
    parser.add_argument("--timeout", type=float, default=300.0, help="seconds to wait for healthy")
    parser.add_argument("--no-fetch", action="store_true", help="do not fetch from GitHub first")
    parser.add_argument("--force", action="store_true", help="rebuild even if already at that version")
    parser.add_argument("--dry-run", action="store_true", help="only print the commands")
    parser.add_argument(
        "--rollback", action="store_true", help="go back to the version before the last update"
    )
    parser.add_argument("--history", action="store_true", help="list the updates and rollbacks done here")
    args = parser.parse_args(argv)
    run = Runner(dry_run=args.dry_run)
    updater = Updater(run, compose_file=args.compose, env_file=args.env_file, timeout=args.timeout)
    if args.dry_run:
        updater.wait_healthy = lambda: True  # type: ignore[method-assign]
        updater.backup = lambda: "app-<time>.db"  # type: ignore[method-assign]
    if args.history:
        for e in updater.history():
            commits = f"{str(e.get('from_commit'))[:8]} -> {str(e.get('to_commit'))[:8]}"
            print(
                f"{e.get('at')}  {e.get('kind'):8}  {commits}"
                f"  schema {e.get('schema_from')} -> {e.get('schema_to')}  backup {e.get('backup')}"
            )
        return 0
    try:
        if args.rollback:
            if args.dry_run:
                updater.schema = lambda: "0000"  # type: ignore[method-assign]
            return updater.rollback(force=args.force)
        return updater.update(args.ref, fetch=not args.no_fetch, force=args.force)
    except UpdateError as exc:
        print(f"Update stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
