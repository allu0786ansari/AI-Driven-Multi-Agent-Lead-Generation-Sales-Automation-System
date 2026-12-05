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

    def __init__(
        self, health: list[str], build_ok: bool = True, dirty: bool = False, downgrade_ok: bool = True
    ) -> None:
        self.calls: list[str] = []
        self.schema = "0013"
        self.downgrade_ok = downgrade_ok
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
        if "scripts.schema" in args:
            if "downgrade" in args:
                if not self.downgrade_ok:
                    raise update.UpdateError("`downgrade` failed")
                self.schema = args[-1]
                return f"Schema 0014 -> {self.schema}"
            return self.schema
        if "scripts.backup" in args and "now" in args:
            return "Backed up to /data/backups/app-20261205-101500.db (400 KB)"
        if "build" in args and not self.build_ok:
            raise update.UpdateError("`docker compose build app` failed:\n    npm ERR!")
        if "ps" in args:
            return "c0ffee"
        if args[:2] == ("docker", "inspect"):
            return next(self.health)
        return ""


@pytest.fixture(autouse=True)
def _history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Never write the real deploy/.deploy-history.json."""
    path = tmp_path / "history.json"
    monkeypatch.setattr(update, "HISTORY", path)
    return path


def _updater(host: FakeHost) -> update.Updater:
    said: list[str] = []
    u = update.Updater(host, timeout=60, sleep=lambda _s: None, say=said.append, history_file=update.HISTORY)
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
        < _index(calls, "build --build-arg")
    )
    assert _index(calls, "build --build-arg") < _index(
        calls, "up -d --no-deps app"
    )  # built while the old one runs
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
    assert f"docker compose -f docker-compose.yml build --build-arg GIT_COMMIT={NEW} app" in host.calls


def test_tests_never_write_the_real_history(_history: Path) -> None:
    u = update.Updater(FakeHost([]), sleep=lambda _s: None, say=lambda _m: None)
    assert u.history_file == _history != ROOT / "deploy" / ".deploy-history.json"


def test_dry_run_only_looks(capsys: pytest.CaptureFixture[str]) -> None:
    run = update.Runner(dry_run=True)
    assert run("docker", "compose", "-f", "x.yml", "up", "-d") == ""
    assert "(dry run) docker compose -f x.yml up -d" in capsys.readouterr().out
    assert update._read_only(("git", "rev-parse", "HEAD"))
    assert update._read_only(("docker", "compose", "-f", "x.yml", "ps", "-q", "app"))
    assert not update._read_only(("git", "checkout", "abc"))


# ------------------------------------------------------------------ Week 14: manual rollback (D-083)


def _updated(health_after: list[str], **kw: object) -> tuple[FakeHost, update.Updater]:
    """A host that was updated OLD -> NEW (schema 0013 -> 0014) by update.py."""
    host = FakeHost(["running healthy 0", *health_after], **kw)  # type: ignore[arg-type]
    u = _updater(host)
    assert u.update("origin/main") == 0
    host.schema = "0014"
    host.calls.clear()
    return host, u


def test_an_update_is_recorded_with_its_commit_and_schema() -> None:
    host, u = _updated([])
    [entry] = u.history()
    assert entry["kind"] == "update" and entry["from_commit"] == OLD and entry["to_commit"] == NEW
    assert entry["schema_from"] == "0013" and entry["backup"] == "app-20261205-101500.db"


def test_rollback_steps_the_schema_back_with_the_newer_code_then_starts_the_older_version() -> None:
    host, u = _updated(["running healthy 0"])
    assert u.rollback() == 0
    calls = host.calls
    backup = _index(calls, "scripts.backup now")
    build = _index(calls, f"build --build-arg GIT_COMMIT={OLD} app")
    stop = _index(calls, "stop app")
    downgrade = _index(calls, "scripts.schema downgrade 0013")
    up = _index(calls, "up -d --no-deps --force-recreate app")
    assert backup < build < stop < downgrade < up  # built while the newer one still serves
    # the downgrade runs with the NEWER image (only it knows its own migrations)
    assert _index(calls, "docker image tag leadgen-agent:undo-rollback leadgen-agent:prod") < downgrade
    assert downgrade < _index(calls, "docker image tag leadgen-agent:previous leadgen-agent:prod") < up
    assert not any("restore" in c for c in calls)  # data since the update is kept
    assert host.head == OLD and host.schema == "0013"
    assert u.history()[-1]["kind"] == "rollback" and u.last_update() is None
    assert u.rollback() == 1  # nothing left to roll back


def test_a_failed_rollback_puts_the_newer_version_and_its_database_back() -> None:
    host, u = _updated(["running unhealthy 0", "running healthy 0"])
    assert u.rollback() == 2
    calls = host.calls
    restore = _index(calls, "scripts.backup restore app-20261205-101500.db --yes")
    assert _index(calls, f"git checkout --quiet {NEW}") < restore
    assert host.head == NEW
    assert u.last_update() is not None  # still there to try again


def test_a_failed_downgrade_also_puts_everything_back() -> None:
    host, u = _updated(["running healthy 0"], downgrade_ok=False)
    assert u.rollback() == 2
    assert host.head == NEW and any("scripts.backup restore" in c for c in host.calls)


def test_rollback_refuses_when_another_version_is_running() -> None:
    host, u = _updated([])
    host.head = "c" * 40
    assert u.rollback() == 1 and not any("backup" in c for c in host.calls)
    host.calls.clear()
    host.health = iter(["running healthy 0"])
    assert u.rollback(force=True) == 0
