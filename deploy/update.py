#!/usr/bin/env python3
"""Update the lead desk safely, with an automatic rollback (Week 11, D-062).

    python3 deploy/update.py                         # server: newest main, Caddy compose file
    python  deploy\\update.py --compose docker-compose.yml --env-file ""   # office PC (Docker Desktop)
    python3 deploy/update.py --ref v0.12.0            # a specific version (tag or commit)
    python3 deploy/update.py --dry-run                # show what would happen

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
        self.run("docker", "image", "tag", image, rollback_image)

        self.say("2/5 Building the new version (the current one keeps running)")
        self.run("git", "checkout", "--quiet", new)
        try:
            self.compose("build", self.service)
        except UpdateError as exc:
            self.run("git", "checkout", "--quiet", old)
            self.say(f"The new version did not build; nothing was changed.\n{exc}")
            return 1

        self.say("3/5 Starting the new version")
        self.compose("up", "-d", "--no-deps", self.service)
        self.say("4/5 Waiting for it to be healthy")
        if self.wait_healthy():
            self.say(f"5/5 Updated to {new[:8]}. The pre-update backup is {backup}.")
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
    args = parser.parse_args(argv)
    run = Runner(dry_run=args.dry_run)
    updater = Updater(run, compose_file=args.compose, env_file=args.env_file, timeout=args.timeout)
    if args.dry_run:
        updater.wait_healthy = lambda: True  # type: ignore[method-assign]
        updater.backup = lambda: "app-<time>.db"  # type: ignore[method-assign]
    try:
        return updater.update(args.ref, fetch=not args.no_fetch, force=args.force)
    except UpdateError as exc:
        print(f"Update stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
