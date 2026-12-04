"""Encrypted copies of the daily backup, somewhere other than this machine (Week 11, D-060).

The daily backup (app/backup.py) sits next to the database, so a dead disk, a
stolen PC or ransomware takes both. Once a day the worker encrypts the newest
backup (app/ops/crypto.py) and copies it to:

  OFFSITE_BACKUP=folder  a folder: a USB drive, a network share (NAS), or a folder
                         that Google Drive / OneDrive / Dropbox syncs to the cloud;
  OFFSITE_BACKUP=s3      S3-compatible storage: Amazon S3, Backblaze B2,
                         Cloudflare R2, Wasabi, MinIO ...

Layout at the target (under S3_PREFIX for s3):
  backups/app-YYYYMMDD-HHMMSS.db.enc     the newest OFFSITE_BACKUP_KEEP are kept
  fingerprints/YYYYMMDD-HHMMSS.json      the audit log's latest entry number and
                                         hash for each business (D-054), never pruned

A failed copy is retried every hour and the admins are alerted (once a day) until
it works. Restore: `python -m scripts.backup offsite-list`, then
`offsite-fetch <name>` (downloads, decrypts and checks it into BACKUP_DIR), then
`restore` as usual.
"""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backup import BackupError, BackupInfo, backup_dir, check, list_backups
from app.config import Settings, get_settings
from app.db.base import utcnow
from app.db.models import Business
from app.ops import crypto, status

log = logging.getLogger(__name__)

BACKUPS = "backups/"
FINGERPRINTS = "fingerprints/"
STATUS_KEY = "offsite_backup"


class OffsiteError(RuntimeError):
    pass


@dataclass(frozen=True)
class RemoteCopy:
    name: str  # e.g. backups/app-20261205-013000.db.enc
    size: int
    modified: datetime | None


class OffsiteTarget(Protocol):
    description: str

    def put(self, local: Path, name: str) -> None: ...
    def put_bytes(self, data: bytes, name: str) -> None: ...
    def list(self, prefix: str) -> list[RemoteCopy]: ...
    def get(self, name: str, local: Path) -> None: ...
    def delete(self, name: str) -> None: ...


class FolderTarget:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.description = f"folder {root}"

    def _path(self, name: str) -> Path:
        path = (self.root / name).resolve()
        if self.root.resolve() not in path.parents:
            raise OffsiteError(f"refusing a name outside the folder: {name}")
        return path

    def _ready(self) -> None:
        if not self.root.is_dir():
            raise OffsiteError(f"the off-site folder {self.root} does not exist (is the drive connected?)")

    def put(self, local: Path, name: str) -> None:
        self._ready()
        target = self._path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".partial")
        shutil.copyfile(local, partial)
        partial.replace(target)

    def put_bytes(self, data: bytes, name: str) -> None:
        self._ready()
        target = self._path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def list(self, prefix: str) -> list[RemoteCopy]:
        self._ready()
        folder = self._path(prefix.rstrip("/") or ".")
        if not folder.is_dir():
            return []
        out = []
        for p in folder.iterdir():
            if p.is_file() and not p.name.endswith(".partial"):
                st = p.stat()
                out.append(RemoteCopy(f"{prefix}{p.name}", st.st_size, datetime.fromtimestamp(st.st_mtime)))
        return out

    def get(self, name: str, local: Path) -> None:
        self._ready()
        source = self._path(name)
        if not source.is_file():
            raise OffsiteError(f"no off-site copy called {name}")
        shutil.copyfile(source, local)

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)


class S3Target:
    def __init__(self, s: Settings, client: Any = None) -> None:
        if client is None:
            import boto3  # only needed when S3 is used
            from botocore.config import Config

            client = boto3.client(
                "s3",
                endpoint_url=s.s3_endpoint_url or None,
                region_name=None if s.s3_region in ("", "auto") and not s.s3_endpoint_url else s.s3_region,
                aws_access_key_id=s.s3_access_key_id or None,
                aws_secret_access_key=s.s3_secret_access_key or None,
                config=Config(
                    retries={"max_attempts": 5, "mode": "standard"}, connect_timeout=10, read_timeout=60
                ),
            )
        self._s3 = client
        self._bucket = s.s3_bucket
        self._prefix = s.s3_prefix.lstrip("/")
        if self._prefix and not self._prefix.endswith("/"):
            self._prefix += "/"
        where = s.s3_endpoint_url or "Amazon S3"
        self.description = f"bucket {s.s3_bucket} at {where}"

    def _call(self, what: str, fn: Any, **kwargs: Any) -> Any:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return fn(Bucket=self._bucket, **kwargs)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            raise OffsiteError(f"{what} failed: {code or exc}") from exc
        except BotoCoreError as exc:
            raise OffsiteError(f"{what} failed: {exc}") from exc

    def put(self, local: Path, name: str) -> None:
        with local.open("rb") as body:
            self._call("upload", self._s3.put_object, Key=self._prefix + name, Body=body)

    def put_bytes(self, data: bytes, name: str) -> None:
        self._call("upload", self._s3.put_object, Key=self._prefix + name, Body=data)

    def list(self, prefix: str) -> list[RemoteCopy]:
        out: list[RemoteCopy] = []
        token: str | None = None
        while True:
            extra = {"ContinuationToken": token} if token else {}
            page = self._call("listing", self._s3.list_objects_v2, Prefix=self._prefix + prefix, **extra)
            for item in page.get("Contents", []):
                out.append(
                    RemoteCopy(item["Key"].removeprefix(self._prefix), item["Size"], item.get("LastModified"))
                )
            if not page.get("IsTruncated"):
                return out
            token = page.get("NextContinuationToken")

    def get(self, name: str, local: Path) -> None:
        answer = self._call("download", self._s3.get_object, Key=self._prefix + name)
        with local.open("wb") as f:
            for part in answer["Body"].iter_chunks(1024 * 1024):
                f.write(part)

    def delete(self, name: str) -> None:
        self._call("delete", self._s3.delete_object, Key=self._prefix + name)


# ------------------------------------------------------------------ configuration


def configured(s: Settings | None = None) -> bool:
    return (s or get_settings()).offsite_backup != "off"


def problems(s: Settings | None = None) -> list[str]:
    """What is missing for the configured target (empty = ready). Used by the start-up check."""
    s = s or get_settings()
    out: list[str] = []
    if s.offsite_backup == "off":
        return out
    try:
        crypto.parse_key(s.backup_encryption_key)
    except crypto.BackupCryptoError as exc:
        out.append(str(exc) if s.backup_encryption_key else "BACKUP_ENCRYPTION_KEY is not set")
    if s.offsite_backup == "folder" and not s.offsite_backup_dir:
        out.append("OFFSITE_BACKUP=folder needs OFFSITE_BACKUP_DIR")
    if s.offsite_backup == "s3":
        for name in ("s3_bucket", "s3_access_key_id", "s3_secret_access_key"):
            if not getattr(s, name):
                out.append(f"OFFSITE_BACKUP=s3 needs {name.upper()}")
    if s.offsite_backup_keep < 1:
        out.append("OFFSITE_BACKUP_KEEP must be at least 1")
    return out


def get_target(s: Settings | None = None) -> OffsiteTarget:
    s = s or get_settings()
    missing = problems(s)
    if missing:
        raise OffsiteError("; ".join(missing))
    if s.offsite_backup == "folder":
        return FolderTarget(Path(s.offsite_backup_dir))
    return S3Target(s)


def remote_name(local: BackupInfo | Path) -> str:
    path = local.path if isinstance(local, BackupInfo) else local
    return f"{BACKUPS}{path.name}.enc"


# ------------------------------------------------------------------ the work


def upload(info: BackupInfo, target: OffsiteTarget | None = None) -> str:
    """Encrypt one local backup and copy it off the machine. Returns the remote name."""
    target = target or get_target()
    key = crypto.parse_key(get_settings().backup_encryption_key)
    name = remote_name(info)
    with tempfile.TemporaryDirectory(prefix="offsite-") as tmp:
        sealed = Path(tmp) / Path(name).name
        crypto.encrypt_file(info.path, sealed, key)
        target.put(sealed, name)
        # Check it arrived whole (a restore drill downloads and decrypts: offsite-fetch).
        size = sealed.stat().st_size
        stored = next((c for c in target.list(BACKUPS) if c.name == name), None)
        if stored is None or stored.size != size:
            raise OffsiteError("the off-site copy is missing or a different size from what was sent")
    return name


def prune(target: OffsiteTarget, keep: int | None = None) -> int:
    keep = keep if keep is not None else get_settings().offsite_backup_keep
    copies = sorted(
        (c for c in target.list(BACKUPS) if c.name.endswith(".db.enc")), key=lambda c: c.name, reverse=True
    )
    for old in copies[keep:]:
        target.delete(old.name)
    return max(0, len(copies) - keep)


def fingerprints(session: Session) -> list[dict[str, Any]]:
    """Each business's audit-log head (D-054): the number and hash of its newest sealed entry."""
    from app.services.audit_chain import AuditChain

    out = []
    for bid in session.scalars(select(Business.business_id)):
        report = AuditChain(session, bid).verify()
        out.append(
            {
                "business_id": bid,
                "head_seq": report.head_seq,
                "head_hash": report.head_hash,
                "intact": report.intact,
            }
        )
    return out


def run(session: Session, now: datetime | None = None) -> dict[str, Any]:
    """The worker's hourly step: copy the newest local backup off the machine if not done yet.

    Records the outcome in system_status; on failure the caller alerts the admins.
    Raises OffsiteError / BackupError / OSError on failure.
    """
    now = now or utcnow()
    latest = next(iter(list_backups()), None)
    if latest is None:
        raise OffsiteError("there is no local backup to copy yet")
    last = status.read(session, STATUS_KEY)
    if last.get("ok") and last.get("name") == remote_name(latest):
        return last
    target = get_target()
    name = upload(latest, target)
    pruned = prune(target)
    head = fingerprints(session)
    target.put_bytes(
        json.dumps({"at": now.isoformat(), "backup": name, "audit": head}, indent=2).encode(),
        f"{FINGERPRINTS}{now:%Y%m%d-%H%M%S}.json",
    )
    log.info("off-site backup copied", extra={"copy": name, "pruned": pruned, "target": target.description})
    return status.write(
        session,
        STATUS_KEY,
        ok=True,
        name=name,
        target=target.description,
        size=latest.size,
        at=now.isoformat(),
    )


def fetch(name: str, directory: Path | None = None) -> Path:
    """Download an off-site copy, decrypt it into BACKUP_DIR and check it. Returns the local path."""
    target = get_target()
    key = crypto.parse_key(get_settings().backup_encryption_key)
    if not name.startswith(BACKUPS):
        name = BACKUPS + name
    if not name.endswith(".enc"):
        name += ".enc"
    directory = directory or backup_dir()
    directory.mkdir(parents=True, exist_ok=True)
    local = directory / Path(name).name.removesuffix(".enc")
    with tempfile.TemporaryDirectory(prefix="offsite-") as tmp:
        sealed = Path(tmp) / "copy.enc"
        target.get(name, sealed)
        partial = local.with_suffix(".partial")
        crypto.decrypt_file(sealed, partial, key)
    try:
        check(partial)
    except BackupError:
        partial.unlink(missing_ok=True)
        raise
    partial.replace(local)
    return local


def decrypt_local(src: Path, dst: Path) -> Path:
    """Decrypt a copy you downloaded yourself (e.g. from the storage company's website)."""
    key = crypto.parse_key(get_settings().backup_encryption_key)
    crypto.decrypt_file(src, dst, key)
    check(dst)
    return dst
