"""Access keys never reach the log files (AGENTS.md rule 2): a phone's /ws/record?key=... URL was logged by uvicorn."""
from __future__ import annotations

import logging

from service.logsafe import RedactSecrets, protect, redact

FAKE = "pip_Ab3dEf6hIj9kLm2nOp5qRs8tUv"  # a made-up key, shaped like a real one


def test_redact_patterns() -> None:
    assert FAKE not in redact(f'"WebSocket /ws/record?key={FAKE}" [accepted]')
    assert "key=<secret>" in redact(f"/ws/record?key={FAKE}&x=1") and "&x=1" in redact(f"/ws/record?key={FAKE}&x=1")
    assert redact(f"Authorization: Bearer {FAKE}") == "Authorization: Bearer <secret>"
    assert redact("GET /api/v1/meetings?limit=5 HTTP/1.1") == "GET /api/v1/meetings?limit=5 HTTP/1.1"  # untouched


def test_filter_rewrites_uvicorn_style_records(caplog) -> None:
    log = logging.getLogger("test.logsafe.uvicorn")
    h = protect(logging.Handler())
    seen: list[str] = []
    h.emit = lambda r: seen.append(r.getMessage())  # type: ignore[method-assign]
    log.addHandler(h)
    try:
        # uvicorn formats lazily: the key sits in the args, not in the format string
        log.warning('%s - "WebSocket %s" %s', "100.64.0.9:5000", f"/ws/record?key={FAKE}", "[accepted]")
    finally:
        log.removeHandler(h)
    assert seen and FAKE not in seen[0] and "key=<secret>" in seen[0]
    assert sum(isinstance(f, RedactSecrets) for f in protect(h).filters) == 1  # protect() twice adds it once
