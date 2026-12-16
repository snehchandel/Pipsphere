"""Keep access keys out of the log files (rule 2 in AGENTS.md).

A phone streams to `/ws/record?key=pip_...` (browsers can't put a header on a WebSocket), and uvicorn logs that
path, so the key landed in pip.log. This filter rewrites every record before a handler writes it: connected-app keys
(`pip_...`), `key=`/`token=` query values and `Bearer ...` values become `<secret>`."""

from __future__ import annotations

import logging
import re

PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 <secret>"),
    (re.compile(r"(?i)([?&](?:key|token|api_key|access_token)=)[^&\s\"']+"), r"\1<secret>"),
    (re.compile(r"\bpip_[A-Za-z0-9_-]{12,}"), "<secret>"),
]


def redact(text: str) -> str:
    for pat, rep in PATTERNS:
        text = pat.sub(rep, text)
    return text


class RedactSecrets(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # a broken format string: leave it to the handler to report
            return True
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, None
        return True


def protect(handler: logging.Handler) -> logging.Handler:
    """Attach the filter to a handler (once). Handler filters also see records propagated from other loggers."""
    if not any(isinstance(f, RedactSecrets) for f in handler.filters):
        handler.addFilter(RedactSecrets())
    return handler


def protect_root() -> None:
    for h in logging.getLogger().handlers:
        protect(h)
