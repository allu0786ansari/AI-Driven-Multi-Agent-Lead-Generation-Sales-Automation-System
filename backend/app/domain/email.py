"""Email addresses: one rule for the whole system (Week 13, D-070).

The only real proof that an address works is a message that arrives, so accounts confirm
theirs by a link or a code (invitations, password reset, change of email). This module
catches what can be caught before sending:

- the shape: one "@", a local part of 1-64 characters (letters, digits and . ! # $ % & ' * + /
  = ? ^ _ ` { | } ~ -, no dot at either end or two in a row), a domain of 1-253 characters
  with at least two labels, each 1-63 letters, digits or hyphens (not at either end), and
  an alphabetic top-level part; whole address at most 254 characters (RFC 5321);
- international domains ("दुकान.भारत") are accepted and checked in their ASCII form (IDNA);
- quoted local parts and IP-address domains are refused: real customers and staff never
  use them, and many mail servers refuse them too.

`normalize_email` gives the form stored and compared: trimmed, Unicode NFC, lower case.
`suggest` offers a correction for common typing slips ("gmial.com" -> "gmail.com").
"""

from __future__ import annotations

import re
import unicodedata
from typing import Annotated

from pydantic import AfterValidator

MAX_ADDRESS = 254
MAX_LOCAL = 64
MAX_DOMAIN = 253
MAX_LABEL = 63

_LOCAL = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TLD = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")

# Domains people mean when they mistype (kept short: a hint, never a block).
COMMON_DOMAINS = (
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.in",
    "yahoo.in",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "msn.com",
    "icloud.com",
    "me.com",
    "rediffmail.com",
    "protonmail.com",
    "proton.me",
    "zoho.com",
    "zohomail.in",
    "aol.com",
)


class EmailProblem(ValueError):
    """The address can't be right; the message says why, in plain words."""


def normalize_email(raw: str) -> str:
    """The form stored and compared: trimmed, NFC, lower case. Doesn't check the shape."""
    return unicodedata.normalize("NFC", raw.strip()).lower()


def ascii_domain(domain: str) -> str:
    """The domain as mail servers see it ("दुकान.भारत" -> "xn--...")."""
    try:
        return domain.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise EmailProblem("The part after @ is not a valid domain name") from exc


def validate_email(raw: str) -> str:
    """Return the normalized address, or raise EmailProblem saying what is wrong."""
    email = normalize_email(raw)
    if not email:
        raise EmailProblem("Enter an email address")
    if any(ch.isspace() for ch in email):
        raise EmailProblem("An email address has no spaces")
    if email.count("@") != 1:
        raise EmailProblem("An email address has exactly one @, like name@shop.in")
    local, domain = email.split("@")
    if not local:
        raise EmailProblem("Something is missing before the @")
    if not domain:
        raise EmailProblem("Something is missing after the @, like gmail.com")
    if len(local) > MAX_LOCAL:
        raise EmailProblem(f"The part before @ can have at most {MAX_LOCAL} characters")
    if not _LOCAL.match(local):
        raise EmailProblem(
            "The part before @ can have letters, digits and . _ - + (no dot at the start or end, "
            "and not two dots in a row)"
        )
    if domain.startswith("[") or re.fullmatch(r"[0-9.]+", domain):
        raise EmailProblem("Use a domain name after the @, not an IP address")
    asc = ascii_domain(domain)
    labels = asc.split(".")
    if len(asc) > MAX_DOMAIN or len(labels) < 2 or not all(_LABEL.match(lb) for lb in labels):
        raise EmailProblem("The part after @ should look like gmail.com or shop.co.in")
    if not _TLD.match(labels[-1]):
        raise EmailProblem("The part after @ should end like .com, .in or .co.in")
    if len(local) + 1 + len(asc) > MAX_ADDRESS:
        raise EmailProblem(f"An email address can have at most {MAX_ADDRESS} characters")
    return email


def _distance(a: str, b: str) -> int:
    """Damerau-Levenshtein (optimal string alignment): typing slips, including swapped letters."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[len(a)][len(b)]


def suggest(raw: str) -> str | None:
    """'meena@gmial.com' -> 'meena@gmail.com'; None when nothing close is common or it is exact."""
    email = normalize_email(raw)
    if email.count("@") != 1:
        return None
    local, domain = email.split("@")
    if not local or not domain or domain in COMMON_DOMAINS:
        return None
    best = min(COMMON_DOMAINS, key=lambda d: _distance(domain, d))
    limit = 1 if len(domain) <= 6 else 2
    return f"{local}@{best}" if _distance(domain, best) <= limit else None


def _pydantic(value: str) -> str:
    try:
        return validate_email(value)
    except EmailProblem as exc:
        raise ValueError(str(exc)) from exc


# Use in request models: `email: EmailAddress` checks and normalizes in one place.
EmailAddress = Annotated[str, AfterValidator(_pydantic)]
