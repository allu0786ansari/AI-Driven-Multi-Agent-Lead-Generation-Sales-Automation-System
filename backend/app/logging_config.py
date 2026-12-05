"""Structured JSON logging with a per-request / per-event trace ID and PII masking.

Every log line carries `trace_id`, so one lead's journey can be followed across
the webhook, the worker and the agents. Phone numbers and email addresses are
masked before anything is written (spec Section 11).
"""

from __future__ import annotations

import contextvars
import copy
import json
import logging
import re
import sys
import uuid
from datetime import UTC, datetime

trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("trace_id", default="-")

_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
# Phone numbers / WhatsApp IDs: 10-15 digits, optional leading +, optional single
# spaces between digit groups ("+91 98765 43210"). Must stand alone, so digits inside
# hex IDs, UUIDs and timestamps ("2026-10-14 14:04:19") are left untouched.
_PHONE_RE = re.compile(r"(?<![\w+])\+?\d(?: ?\d){9,14}(?!\w)")


def mask_pii(text: str) -> str:
    """Mask emails and phone-like digit runs, keeping the last 2 digits for debugging."""
    text = _EMAIL_RE.sub(r"\1***@\2", text)

    def _mask_phone(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return f"***{digits[-2:]}"

    return _PHONE_RE.sub(_mask_phone, text)


def new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


class JsonFormatter(logging.Formatter):
    """One JSON object per line; extra fields passed via `extra={...}` are included."""

    _RESERVED = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "trace_id": trace_id_var.get(),
            "msg": mask_pii(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key not in self._RESERVED and not key.startswith("_"):
                payload[key] = mask_pii(value) if isinstance(value, str) else value
        if record.exc_info:
            payload["exc"] = mask_pii(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=False)


class PlainFormatter(logging.Formatter):
    """Human-readable lines. Only the message is masked, never the timestamp or trace ID."""

    def format(self, record: logging.LogRecord) -> str:
        record = copy.copy(record)
        record.msg = mask_pii(record.getMessage())
        record.args = None
        record.trace_id = trace_id_var.get()
        if record.exc_info:
            record.exc_text = mask_pii(self.formatException(record.exc_info))
        return super().format(record)


def utf8_output() -> None:
    """Make stdout and stderr UTF-8, so log lines with emoji or Indian scripts are never lost.

    On Windows, output that goes to a file or a pipe (not a console window) uses the old
    code page (cp1252), which has no "🔥" or "मिक्सर": logging then prints "--- Logging
    error ---" and drops the line. Characters that still cannot be written are escaped.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "").replace("_", "")
        if encoding != "utf8" and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
            except (ValueError, OSError):  # already written to in a way that can't change; leave it
                pass


def configure_logging(level: str = "INFO", json_output: bool = True, log_file: str = "") -> None:
    """Log to stdout; also to `log_file` (rotated at 10 MB, 5 kept - Week 11) when given.

    ERROR records are also kept in memory for the System page (app/ops/errors.py).
    """
    from logging.handlers import RotatingFileHandler
    from pathlib import Path

    from app.ops.errors import RECENT_ERRORS
    from app.ops.tracking import TrackingHandler

    utf8_output()

    formatter: logging.Formatter = (
        JsonFormatter()
        if json_output
        else PlainFormatter("%(asctime)s %(levelname)s [%(trace_id)s] %(name)s: %(message)s")
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    handlers: list[logging.Handler] = [handler, RECENT_ERRORS, TrackingHandler()]  # Week 14
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        to_file = RotatingFileHandler(log_file, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
        to_file.setFormatter(JsonFormatter())  # one JSON object per line, whatever the console shows
        handlers.append(to_file)
    root = logging.getLogger()
    for old in root.handlers:
        if isinstance(old, RotatingFileHandler):
            old.close()
    root.handlers[:] = handlers
    root.setLevel(level.upper())
    # Uvicorn's access log would print raw query strings; keep it but quieter.
    logging.getLogger("uvicorn.access").setLevel("WARNING")
