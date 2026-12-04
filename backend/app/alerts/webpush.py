"""Web Push to the team's phones and computers (Week 12, D-066).

Standards, implemented with the `cryptography` package and PyJWT (no extra library):
  - RFC 8291 message encryption (aes128gcm, RFC 8188): only the browser that
    subscribed can read the alert; the push service (Google, Mozilla, Apple,
    Microsoft) only carries it.
  - RFC 8292 VAPID: the server signs each request with its own key, so a push
    service accepts it only from this server.

The VAPID key pair is made once and kept in the database (system_status), so it
is in every backup: after a restore, phones keep receiving alerts.
"""

from __future__ import annotations

import base64
import json
import os
import struct
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy.orm import Session

from app.config import get_settings
from app.ops import status

RECORD_SIZE = 4096
TEST_TRANSPORT: httpx.BaseTransport | None = None  # tests: answers instead of real push services
MAX_PAYLOAD = 3000
VAPID_KEY = "web_push_vapid"

# Push services browsers use. A subscription pointing anywhere else is refused, so the
# server can't be made to send requests to arbitrary addresses.
PUSH_HOSTS = (
    "fcm.googleapis.com",  # Chrome, Edge (Android), Samsung Internet, Brave, Opera
    "android.googleapis.com",
    "push.services.mozilla.com",  # Firefox (updates.push.services.mozilla.com)
    "push.apple.com",  # Safari on iPhone / Mac (web.push.apple.com)
    "notify.windows.com",  # Edge on Windows (*.notify.windows.com)
)


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def allowed_endpoint(endpoint: str) -> bool:
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in PUSH_HOSTS)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def _raw_public(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def encrypt(
    p256dh: str,
    auth: str,
    payload: bytes,
    *,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """The request body for one push message (RFC 8291 section 3, aes128gcm, one record)."""
    ua_public_raw = unb64u(p256dh)
    ua_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public_raw)
    auth_secret = unb64u(auth)
    if len(auth_secret) != 16:
        raise ValueError("the subscription's auth secret must be 16 bytes")
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    as_public_raw = _raw_public(sender.public_key())
    salt = salt or os.urandom(16)

    shared = sender.exchange(ec.ECDH(), ua_public)
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public_raw + as_public_raw, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("push payload too large")
    record = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)  # \x02: the last (only) record
    header = salt + struct.pack("!L", RECORD_SIZE) + bytes([len(as_public_raw)]) + as_public_raw
    return header + record


@dataclass(frozen=True)
class VapidKeys:
    private_pem: str

    @classmethod
    def generate(cls) -> VapidKeys:
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ).decode()
        return cls(pem)

    @property
    def private_key(self) -> ec.EllipticCurvePrivateKey:
        key = serialization.load_pem_private_key(self.private_pem.encode(), password=None)
        assert isinstance(key, ec.EllipticCurvePrivateKey)
        return key

    @property
    def public_key_b64(self) -> str:
        """What the browser needs to subscribe (applicationServerKey)."""
        return b64u(_raw_public(self.private_key.public_key()))

    def headers(self, endpoint: str, subject: str, now: float | None = None) -> dict[str, str]:
        parts = urlsplit(endpoint)
        claims = {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": int((now or time.time()) + 12 * 3600),
            "sub": subject,
        }
        token = jwt.encode(claims, self.private_key, algorithm="ES256")
        return {"Authorization": f"vapid t={token}, k={self.public_key_b64}"}


def vapid_keys(session: Session) -> VapidKeys:
    """This server's key pair, made on first use and kept in the database (and so in backups)."""
    saved = status.read(session, VAPID_KEY)
    if saved.get("private_pem"):
        return VapidKeys(saved["private_pem"])
    keys = VapidKeys.generate()
    status.write(session, VAPID_KEY, private_pem=keys.private_pem)
    return keys


def subject() -> str:
    """Who push services should contact about this sender (RFC 8292): an email or https address."""
    s = get_settings()
    if s.web_push_subject:
        return s.web_push_subject
    if s.alert_email_from:
        return f"mailto:{s.alert_email_from}"
    if s.dashboard_url.startswith("https://"):
        return s.dashboard_url
    return "mailto:alerts@lead-desk.invalid"


@dataclass(frozen=True)
class PushResult:
    ok: bool
    gone: bool  # the device unsubscribed: forget it
    detail: str


def send(
    keys: VapidKeys,
    endpoint: str,
    p256dh: str,
    auth: str,
    message: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> PushResult:
    if not allowed_endpoint(endpoint):
        return PushResult(False, True, "not a known push service")
    body = encrypt(p256dh, auth, json.dumps(message, ensure_ascii=False).encode())
    headers = {
        "TTL": str(24 * 3600),  # a phone that is off gets it when it comes back, within a day
        "Urgency": "high",
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        **keys.headers(endpoint, subject()),
    }
    try:
        with httpx.Client(timeout=15, transport=transport or TEST_TRANSPORT) as client:
            resp = client.post(endpoint, content=body, headers=headers)
    except httpx.HTTPError as exc:
        return PushResult(False, False, f"push service not reachable: {exc}"[:200])
    if resp.status_code in (200, 201, 202):
        return PushResult(True, False, "sent")
    if resp.status_code in (404, 410):
        return PushResult(False, True, "the device is no longer subscribed")
    return PushResult(False, False, f"push service answered {resp.status_code}: {resp.text[:150]}")
