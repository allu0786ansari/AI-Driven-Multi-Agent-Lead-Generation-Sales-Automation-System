"""Week 11: deploy/update.py - update with a backup first and an automatic rollback (D-062).

git and Docker are replaced by a scripted fake; CI runs the real thing against the
production compose stack (".github/workflows/ci.yml", job "deploy").
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("deploy_update", ROOT / "deploy" / "update.py")
update = importlib.util.module_from_spec(spec)
sys.modules["deploy_update"] = update  # dataclasses look their module up here
spec.loader.exec_module(update)  # type: ignore[union-attr]

OLD, NEW = "a" * 40, "b" * 40


class FakeHost:
    """Answers git and docker commands like a server would; records what was run."""

    def __init__(self, health: list[str], build_ok: bool = True, dirty: bool = False) -> None:
        self.calls: list[str] = []
        self.health: Iterator[str] = iter(health)
        self.build_ok = build_ok
        self.dirty = dirty
        self.head = OLD

    def __call__(self, *args: str, check: bool = True, capture: bool = True) -> str:  # noqa: ARG002
        line = " ".join(args)
        self.calls.append(line)
        if args[:2] == ("git", "status"):
            return " M backend/app/main.py" if self.dirty else ""
        if args[:3] == ("git", "rev-parse", "HEAD"):
            return self.head
        if args[:2] == ("git", "rev-parse"):
            return NEW
        if args[:2] == ("git", "checkout"):
            self.head = args[-1]
            return ""
        if args[:2] == ("git", "log"):
            return f"{NEW[:7]} Week 12"
        if "config" in args:
            return json.dumps({"services": {"app": {"image": "leadgen-agent:prod"}}})
        if "scripts.backup" in args and "now" in args:
            return "Backed up to /data/backups/app-20261205-101500.db (400 KB)"
        if "build" in args and not self.build_ok:
            raise update.UpdateError("`docker compose build app` failed:\n    npm ERR!")
        if "ps" in args:
            return "c0ffee"
        if args[:2] == ("docker", "inspect"):
            return next(self.health)
        return ""


def _updater(host: FakeHost) -> update.Updater:
    said: list[str] = []
    u = update.Updater(host, timeout=60, sleep=lambda _s: None, say=said.append)
    u.said = said  # type: ignore[attr-defined]
    return u


def _index(calls: list[str], needle: str) -> int:
    return next(i for i, c in enumerate(calls) if needle in c)


def test_a_good_update_backs_up_first_and_keeps_the_new_version() -> None:
    host = FakeHost(["running starting 0", "running healthy 0"])
    u = _updater(host)
    assert u.update("origin/main") == 0
    calls = host.calls
    assert (
        _index(calls, "scripts.backup now")
        < _index(calls, f"git checkout --quiet {NEW}")
        < _index(calls, "build app")
    )
    assert _index(calls, "build app") < _index(calls, "up -d --no-deps app")  # built while the old one runs
    assert "docker image tag leadgen-agent:prod leadgen-agent:rollback" in calls
    assert not any("restore" in c for c in calls) and host.head == NEW
    assert "5/5 Updated to bbbbbbbb. The pre-update backup is app-20261205-101500.db." in u.said  # type: ignore[attr-defined]


def test_an_unhealthy_update_puts_back_the_code_and_the_database() -> None:
    host = FakeHost(["running starting 0", "running unhealthy 0", "running healthy 0"])
    u = _updater(host)
    assert u.update("origin/main") == 2
    calls = host.calls
    restore = _index(calls, "scripts.backup restore app-20261205-101500.db --yes")
    assert _index(calls, f"git checkout --quiet {OLD}") < restore
    assert _index(calls, "docker image tag leadgen-agent:rollback leadgen-agent:prod") < restore
    assert _index(calls, "stop app") < restore < _index(calls, "up -d --no-deps --force-recreate app")
    assert host.head == OLD
    assert u.said[-1].startswith("Rolled back to aaaaaaaa")  # type: ignore[attr-defined]


def test_a_version_that_keeps_restarting_is_rolled_back_without_waiting() -> None:
    host = FakeHost(["restarting starting 2", "running healthy 0"])
    assert _updater(host).update("origin/main") == 2


def test_a_failed_rollback_says_where_the_backup_is() -> None:
    host = FakeHost(["running unhealthy 0", "exited unhealthy 0"])
    u = _updater(host)
    assert u.update("origin/main") == 3
    assert "ROLLBACK FAILED" in u.said[-1] and "app-20261205-101500.db" in u.said[-1]  # type: ignore[attr-defined]


def test_a_build_failure_changes_nothing() -> None:
    host = FakeHost([], build_ok=False)
    u = _updater(host)
    assert u.update("origin/main") == 1
    assert host.head == OLD and not any("up -d" in c for c in host.calls)


def test_refuses_hand_edited_files_and_skips_when_up_to_date() -> None:
    host = FakeHost([], dirty=True)
    assert _updater(host).update("origin/main") == 1
    assert host.calls == ["git status --porcelain --untracked-files=no"]

    host = FakeHost([])
    host.head = NEW
    u = _updater(host)
    assert u.update("origin/main") == 0 and not any("backup" in c for c in host.calls)


def test_office_pc_compose_file_without_env_file() -> None:
    host = FakeHost(["running healthy 0"])
    u = update.Updater(
        host, compose_file="docker-compose.yml", env_file="", sleep=lambda _s: None, say=lambda _m: None
    )
    assert u.update("origin/main") == 0
    assert all("--env-file" not in c for c in host.calls)
    assert "docker compose -f docker-compose.yml build app" in host.calls


def test_dry_run_only_looks(capsys: pytest.CaptureFixture[str]) -> None:
    run = update.Runner(dry_run=True)
    assert run("docker", "compose", "-f", "x.yml", "up", "-d") == ""
    assert "(dry run) docker compose -f x.yml up -d" in capsys.readouterr().out
    assert update._read_only(("git", "rev-parse", "HEAD"))
    assert update._read_only(("docker", "compose", "-f", "x.yml", "ps", "-q", "app"))
    assert not update._read_only(("git", "checkout", "abc"))
