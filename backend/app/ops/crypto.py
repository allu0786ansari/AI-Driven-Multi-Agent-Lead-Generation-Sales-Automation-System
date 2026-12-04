"""Encrypting backups before they leave the machine (Week 11, D-060).

AES-256-GCM in 1 MiB chunks (the "STREAM" construction), so a backup of any size
is encrypted without holding it in memory, and any change is detected:

    file   = header | chunk 0 | chunk 1 | ... | chunk n
    header = b"LDBK1" + 7 random bytes (nonce prefix)
    chunk  = 4-byte big-endian length | AES-GCM(ciphertext + 16-byte tag)
    nonce  = prefix (7) | chunk number (4, big-endian) | 1 if last chunk else 0 (1)

The header is authenticated with every chunk; the chunk number stops reordering;
the "last" flag stops a copy that was cut short from decrypting as if complete.

The key is 32 random bytes, written as URL-safe base64 in BACKUP_ENCRYPTION_KEY
(`python -m scripts.backup keygen`). Without it the off-site copies cannot be
read - by the storage company, or by you. Keep a copy of the key somewhere other
than the server (a password manager).
"""

from __future__ import annotations

import base64
import binascii
import os
from pathlib import Path
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"LDBK1"
PREFIX_LEN = 7
HEADER_LEN = len(MAGIC) + PREFIX_LEN
CHUNK = 1024 * 1024
TAG = 16


class BackupCryptoError(ValueError):
    pass


def new_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def parse_key(text: str) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(text.strip().encode() + b"=" * (-len(text.strip()) % 4))
    except (binascii.Error, ValueError) as exc:
        raise BackupCryptoError("BACKUP_ENCRYPTION_KEY is not valid base64") from exc
    if len(raw) != 32:
        raise BackupCryptoError(
            "BACKUP_ENCRYPTION_KEY must be 32 bytes (make one with: python -m scripts.backup keygen)"
        )
    return raw


def _nonce(prefix: bytes, index: int, last: bool) -> bytes:
    return prefix + index.to_bytes(4, "big") + (b"\x01" if last else b"\x00")


def encrypt_stream(src: BinaryIO, dst: BinaryIO, key: bytes) -> None:
    aes = AESGCM(key)
    prefix = os.urandom(PREFIX_LEN)
    header = MAGIC + prefix
    dst.write(header)
    index = 0
    chunk = src.read(CHUNK)
    while True:
        following = src.read(CHUNK)
        last = not following
        sealed = aes.encrypt(_nonce(prefix, index, last), chunk, header)
        dst.write(len(sealed).to_bytes(4, "big") + sealed)
        if last:
            return
        chunk, index = following, index + 1
        if index >= 2**32 - 1:
            raise BackupCryptoError("file too large to encrypt")


def decrypt_stream(src: BinaryIO, dst: BinaryIO, key: bytes) -> None:
    aes = AESGCM(key)
    header = src.read(HEADER_LEN)
    if len(header) != HEADER_LEN or not header.startswith(MAGIC):
        raise BackupCryptoError("not an encrypted backup made by this program")
    prefix = header[len(MAGIC) :]
    index = 0
    while True:
        size_bytes = src.read(4)
        if len(size_bytes) != 4:
            raise BackupCryptoError("the encrypted backup is incomplete (cut short)")
        size = int.from_bytes(size_bytes, "big")
        if size < TAG or size > CHUNK + TAG:
            raise BackupCryptoError("the encrypted backup is damaged")
        sealed = src.read(size)
        if len(sealed) != size:
            raise BackupCryptoError("the encrypted backup is incomplete (cut short)")
        last = src.peek(1)[:1] == b"" if hasattr(src, "peek") else _at_end(src)
        try:
            plain = aes.decrypt(_nonce(prefix, index, last), sealed, header)
        except InvalidTag as exc:
            if not last:
                # Maybe the real last chunk with data appended after it - refuse either way.
                raise BackupCryptoError("the encrypted backup was changed or the key is wrong") from exc
            raise BackupCryptoError(
                "the encrypted backup was changed, cut short, or the key is wrong"
            ) from exc
        dst.write(plain)
        if last:
            return
        index += 1


def _at_end(src: BinaryIO) -> bool:
    pos = src.tell()
    more = src.read(1)
    src.seek(pos)
    return more == b""


def encrypt_file(src: Path, dst: Path, key: bytes) -> None:
    with src.open("rb") as i, dst.open("wb") as o:
        encrypt_stream(i, o, key)


def decrypt_file(src: Path, dst: Path, key: bytes) -> None:
    try:
        with src.open("rb") as i, dst.open("wb") as o:
            decrypt_stream(i, o, key)
    except BackupCryptoError:
        dst.unlink(missing_ok=True)
        raise
