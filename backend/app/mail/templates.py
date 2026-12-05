"""The account emails, as plain text and simple HTML (Week 13, D-070).

Plain words, the business's name, one clear action. Codes are printed spaced ("482 913") so
they are easy to read and type; links come from DASHBOARD_URL in .env, never from the
request (OWASP: no Host-header injection). Values are HTML-escaped.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

FOOTER = "This is an automatic email from Lead desk. Replies to it are not read."


@dataclass(frozen=True)
class Email:
    purpose: str
    subject: str
    text: str
    html: str
    sensitive: bool  # contains a link or code that signs someone in: removed after sending


def spaced(code: str) -> str:
    return f"{code[:3]} {code[3:]}" if len(code) == 6 else code


def _html(
    title: str,
    paragraphs: list[str],
    *,
    button: tuple[str, str] | None = None,
    code: str = "",
    note: str = "",
) -> str:
    parts = [
        '<!doctype html><html><body style="margin:0;background:#f3f5f7;'
        'font-family:Arial,Helvetica,sans-serif;color:#17212b">',
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" '
        'style="padding:24px 12px">',
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;'
        'background:#ffffff;border-radius:8px;padding:28px">',
        f'<tr><td><h1 style="font-size:20px;margin:0 0 16px">{escape(title)}</h1>',
    ]
    for p in paragraphs:
        parts.append(f'<p style="font-size:15px;line-height:1.5;margin:0 0 14px">{p}</p>')
    if code:
        parts.append(
            '<p style="font-size:32px;letter-spacing:6px;font-weight:bold;font-family:Consolas,monospace;'
            f'margin:8px 0 18px">{escape(spaced(code))}</p>'
        )
    if button:
        label, url = button
        parts.append(
            f'<p style="margin:8px 0 18px"><a href="{escape(url, quote=True)}" style="background:#17212b;'
            f"color:#ffffff;text-decoration:none;padding:12px 18px;border-radius:6px;display:inline-block;"
            f'font-weight:bold">{escape(label)}</a></p>'
            f'<p style="font-size:13px;color:#5b6773;margin:0 0 14px">Or open this address: '
            f"{escape(url)}</p>"
        )
    if note:
        parts.append(f'<p style="font-size:14px;line-height:1.5;margin:0 0 14px">{escape(note)}</p>')
    parts.append(f'<p style="font-size:12px;color:#7b8794;margin:18px 0 0">{escape(FOOTER)}</p>')
    parts.append("</td></tr></table></td></tr></table></body></html>")
    return "".join(parts)


def invite(*, business: str, inviter: str, name: str, link: str, hours: int) -> Email:
    who = name or "there"
    subject = f"{inviter} invited you to Lead desk for {business}"
    text = (
        f"Hello {who},\n\n"
        f"{inviter} added you to Lead desk, where {business} answers its customers' messages.\n\n"
        f"Choose your password here (the link works once, for {hours} hours):\n{link}\n\n"
        "If you weren't expecting this, ignore this email: nothing happens without the link.\n\n"
        f"{FOOTER}\n"
    )
    html = _html(
        f"You're invited to {business}",
        [
            f"Hello {escape(who)},",
            f"{escape(inviter)} added you to Lead desk, where {escape(business)} answers its "
            "customers' messages.",
            f"Choose your password to start. The link works once, for {hours} hours.",
        ],
        button=("Choose my password", link),
    )
    return Email("invite", subject, text, html, sensitive=True)


def reset_code(*, business: str, name: str, code: str, minutes: int, link: str) -> Email:
    who = name or "there"
    subject = f"{spaced(code)} is your Lead desk code"
    text = (
        f"Hello {who},\n\n"
        f"Someone asked to reset the password of your Lead desk account at {business}.\n\n"
        f"Your code: {spaced(code)}\n\n"
        f"Enter it on the reset page within {minutes} minutes: {link}\n\n"
        "If this wasn't you, ignore this email. Your password stays the same, and nobody can use "
        "the code without access to your email.\n\n"
        f"{FOOTER}\n"
    )
    html = _html(
        "Your code to reset your password",
        [
            f"Hello {escape(who)},",
            f"Someone asked to reset the password of your Lead desk account at {escape(business)}. "
            f"Enter this code on the reset page within {minutes} minutes:",
        ],
        code=code,
        button=("Open the reset page", link),
        note="If this wasn't you, ignore this email. Your password stays the same.",
    )
    return Email("reset_code", subject, text, html, sensitive=True)


def email_change_code(*, business: str, name: str, code: str, minutes: int) -> Email:
    who = name or "there"
    subject = f"{spaced(code)} confirms your new Lead desk email"
    text = (
        f"Hello {who},\n\n"
        f"To use this address for your Lead desk account at {business}, enter this code on your "
        f"You page within {minutes} minutes:\n\n{spaced(code)}\n\n"
        "If you didn't ask for this, ignore this email.\n\n"
        f"{FOOTER}\n"
    )
    html = _html(
        "Confirm your new email",
        [
            f"Hello {escape(who)},",
            f"To use this address for your Lead desk account at {escape(business)}, enter this code "
            f"on your You page within {minutes} minutes:",
        ],
        code=code,
    )
    return Email("email_change_code", subject, text, html, sensitive=True)


def password_changed(*, business: str, name: str, how: str, when: str, link: str) -> Email:
    """`how`: "You changed it", "It was reset with a code sent to this address", ..."""
    who = name or "there"
    subject = "Your Lead desk password was changed"
    text = (
        f"Hello {who},\n\n"
        f"The password of your Lead desk account at {business} was changed on {when}. {how}.\n"
        "You were signed out on every other device.\n\n"
        "If this wasn't you, reset your password now and tell your admin:\n"
        f"{link}\n\n"
        f"{FOOTER}\n"
    )
    html = _html(
        "Your password was changed",
        [
            f"Hello {escape(who)},",
            f"The password of your Lead desk account at {escape(business)} was changed on {escape(when)}. "
            f"{escape(how)}. You were signed out on every other device.",
            "If this wasn't you, reset your password now and tell your admin.",
        ],
        button=("Reset my password", link),
    )
    return Email("password_changed", subject, text, html, sensitive=False)


def email_changed(*, business: str, name: str, old: str, new: str, when: str) -> Email:
    """Sent to the OLD address: the account now signs in with the new one."""
    who = name or "there"
    subject = "Your Lead desk email was changed"
    text = (
        f"Hello {who},\n\n"
        f"Your Lead desk account at {business} now uses {new} instead of {old} (changed on {when}).\n"
        "Codes and notices go to the new address from now on.\n\n"
        "If this wasn't you, tell your admin straight away.\n\n"
        f"{FOOTER}\n"
    )
    html = _html(
        "Your email was changed",
        [
            f"Hello {escape(who)},",
            f"Your Lead desk account at {escape(business)} now uses <b>{escape(new)}</b> instead of "
            f"{escape(old)} (changed on {escape(when)}). Codes and notices go to the new address "
            "from now on.",
            "If this wasn't you, tell your admin straight away.",
        ],
    )
    return Email("email_changed", subject, text, html, sensitive=False)


def verify_code(*, business: str, name: str, code: str, minutes: int) -> Email:
    who = name or "there"
    subject = f"{spaced(code)} confirms your Lead desk email"
    text = (
        f"Hello {who},\n\n"
        f"To confirm this address for your Lead desk account at {business}, enter this code on your "
        f"You page within {minutes} minutes:\n\n{spaced(code)}\n\n"
        "If you didn't ask for this, ignore this email.\n\n"
        f"{FOOTER}\n"
    )
    html = _html(
        "Confirm your email",
        [
            f"Hello {escape(who)},",
            f"To confirm this address for your Lead desk account at {escape(business)}, enter this code "
            f"on your You page within {minutes} minutes:",
        ],
        code=code,
    )
    return Email("verify_code", subject, text, html, sensitive=True)


def account_deleted(*, business: str, name: str, by_admin: bool, when: str) -> Email:
    """Week 14 (D-077): sent to the address the account used, just before it is anonymised."""
    who = name or "there"
    how = "Your admin deleted" if by_admin else "You deleted"
    subject = "Your Lead desk account was deleted"
    text = (
        f"Hello {who},\n\n"
        f"{how} your Lead desk account at {business} on {when}. You can no longer sign in, "
        "and your name, email and phone were removed from it.\n\n"
        "What you did in the dashboard (messages to customers, sales, the audit log) stays with "
        'the business as its record, shown as "Deleted user".\n\n'
        "If this wasn't expected, contact the business.\n\n"
        f"{FOOTER}\n"
    )
    html = _html(
        "Your account was deleted",
        [
            f"Hello {escape(who)},",
            f"{how} your Lead desk account at {escape(business)} on {escape(when)}. You can no longer "
            "sign in, and your name, email and phone were removed from it.",
            "What you did in the dashboard (messages to customers, sales, the audit log) stays with the "
            "business as its record, shown as “Deleted user”.",
            "If this wasn't expected, contact the business.",
        ],
    )
    return Email("account_deleted", subject, text, html, sensitive=False)
