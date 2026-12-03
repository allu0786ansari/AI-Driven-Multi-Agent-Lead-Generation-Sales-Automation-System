"""Salespeople's own WhatsApp links (Week 8, D-045).

Each salesperson has a code, e.g. K7MQ2X. Their link opens WhatsApp with a
ready-made first message that ends with "(Ref: K7MQ2X)". When a NEW customer's
first message carries a valid code, the lead belongs to that salesperson -
source "referral", locked for good. Existing customers are never re-attributed.
"""

from __future__ import annotations

import re
import secrets
from urllib.parse import quote

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: read out over the phone
CODE_LENGTH = 6
GREETING = "Hi! I'd like to know more about your products."

_REF = re.compile(r"\(?\s*\bref(?:erence)?\s*[:#\-]?\s*([A-Za-z0-9]{6})\b\s*\)?", re.IGNORECASE)


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def find_code(text: str | None) -> str | None:
    """The referral code in a customer's message, upper-cased, or None."""
    if not text:
        return None
    m = _REF.search(text)
    if m is None:
        return None
    code = m.group(1).upper()
    return code if all(c in ALPHABET for c in code) else None


def strip_code(text: str | None) -> str | None:
    """The message without "(Ref: …)", so the assistant answers what the customer actually asked."""
    if not text:
        return text
    cleaned = _REF.sub("", text).strip()
    return cleaned or text


def prefilled_message(code: str) -> str:
    return f"{GREETING} (Ref: {code})"


def whatsapp_link(display_number: str, code: str) -> str:
    """wa.me click-to-chat link. `display_number` is the business number in international format."""
    digits = "".join(c for c in display_number if c.isdigit())
    return f"https://wa.me/{digits}?text={quote(prefilled_message(code))}"
