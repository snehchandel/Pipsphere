"""Connected apps and phones (ADR-042): access keys with permissions, one-time pairing codes, and the table that
says which permission each API path needs.

Requests from this PC without a key work as before (the desktop app). A request from another machine (the home
network listener, a tunnel such as Tailscale) always needs a key, and only the paths below are open to keys at all:
settings, device, firmware and the apps list itself stay on this PC."""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from ..storage.db import Database, new_id, utcnow

SCOPES: dict[str, str] = {
    "meetings:read": "Read meetings: list, transcripts, summaries, action items, search and questions",
    "meetings:write": "Add and change meetings: upload recordings, rename, speakers, re-transcribe, summaries",
    "record": "Start, pause and stop recordings (stream audio from the app)",
    "tasks": "Read and change tasks, the calendar, reminders, alarms, notes and tags",
    "notes:read": "Read notes: the list of pages and each page's text (no changes)",
    "events": "Live updates (the event WebSocket)",
}
PHONE_SCOPES = ["meetings:read", "meetings:write", "record", "notes:read"]
IMPLIED = {"notes:read": "tasks"}  # a key that may change notes may also read them
KEY_PREFIX = "pip_"
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I
PAIR_TTL_S = 600
PAIR_MAX_FAILS = 10  # wrong pairing codes per 10 minutes before pairing locks for the rest of that window

# (method regex, path regex, scope). First match wins. Paths not listed are closed to keys.
RULES: list[tuple[str, str, str]] = [
    ("GET", r"/api/v1/health", ""),
    ("GET", r"/api/v1/me", ""),
    ("GET|POST|DELETE", r"/api/v1/me/webhooks(/[^/]+)?", ""),
    ("GET", r"/api/v1/meetings/templates(/.*)?", "meetings:read"),
    ("POST", r"/api/v1/meetings/(search|ask)", "meetings:read"),
    ("GET", r"/api/v1/meetings(/.*)?", "meetings:read"),
    ("GET", r"/api/v1/voices", "meetings:read"),
    ("POST|PATCH|PUT|DELETE", r"/api/v1/meetings(/.*)?", "meetings:write"),
    ("GET|POST", r"/api/v1/recording(/.*)?", "record"),
    ("POST", r"/api/v1/notes/import", "record"),  # a phone sends a voice note; reading/editing notes stays "tasks"
    ("GET", r"/api/v1/notes/record", "record"),   # and sees whether it is still being made
    ("GET", r"/api/v1/notes(/(?!settings$|mentions$|items$)[A-Za-z0-9_-]+)?", "notes:read"),  # the list and one page (the phone's Recent notes)
    ("GET", r"/api/v1/(state|calendar|reminders|alarms|parked)(/.*)?", "tasks"),
    ("GET|POST|PATCH|PUT|DELETE", r"/api/v1/(tasks|steps|timer|calendar|events|reminders|alarms|parked)(/.*)?", "tasks"),
    ("GET|POST|PATCH|PUT|DELETE", r"/api/v1/(notes|tags|agenda)(/.*)?", "tasks"),
    ("GET", r"/ws/events", "events"),
    ("GET", r"/ws/record", "record"),
    ("GET|POST", r"/mcp/?", ""),  # each MCP tool checks its own permission
]
_RULES = [(re.compile(f"^(?:{m})$"), re.compile(f"^{p}$"), s) for m, p, s in RULES]


def required_scope(method: str, path: str) -> str | None:
    """The permission a key needs for this call: "" = any valid key, None = closed to keys."""
    for m, p, s in _RULES:
        if m.match(method) and p.match(path):
            return s
    return None


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


@dataclass
class AppKey:
    id: str
    name: str
    kind: str
    scopes: list[str]

    def allows(self, scope: str) -> bool:
        return not scope or scope in self.scopes or IMPLIED.get(scope) in self.scopes


class AppKeys:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._fails: list[float] = []
        self._lock = threading.Lock()
        self._touched: dict[str, float] = {}

    # ---- keys -----------------------------------------------------------------------------------------
    def create(self, name: str, scopes: list[str], kind: str = "app") -> tuple[dict[str, Any], str]:
        bad = [s for s in scopes if s not in SCOPES]
        if bad or not scopes:
            raise ValueError(f"unknown permission: {', '.join(bad)}" if bad else "pick at least one permission")
        key = KEY_PREFIX + secrets.token_urlsafe(30)
        kid = new_id("app")
        with self.db.tx() as c:
            c.execute("INSERT INTO api_keys(id, name, kind, key_hash, prefix, scopes, created_at) VALUES (?,?,?,?,?,?,?)",
                      (kid, name.strip()[:60] or "App", kind, _hash(key), key[:8], " ".join(sorted(set(scopes))), utcnow()))
        self.db.log("INFO", "apps", f"connected {kind} added: {name}", {"id": kid, "scopes": scopes})
        return self.get(kid) or {}, key

    def get(self, kid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM api_keys WHERE id = ?", (kid,))
        return self._row(r) if r else None

    def list(self) -> list[dict[str, Any]]:
        return [self._row(r) for r in self.db.query("SELECT * FROM api_keys WHERE revoked_at IS NULL ORDER BY created_at")]

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        return {"id": r["id"], "name": r["name"], "kind": r["kind"], "prefix": r["prefix"],
                "scopes": r["scopes"].split(), "created_at": r["created_at"], "last_used_at": r["last_used_at"],
                "last_ip": r["last_ip"]}

    def revoke(self, kid: str) -> bool:
        with self.db.tx() as c:
            n = c.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL", (utcnow(), kid)).rowcount
            c.execute("DELETE FROM webhooks WHERE app_id = ?", (kid,))
        if n:
            self.db.log("INFO", "apps", "connected app removed", {"id": kid})
        return bool(n)

    def update_scopes(self, kid: str, scopes: list[str]) -> dict[str, Any] | None:
        if not scopes or any(s not in SCOPES for s in scopes):
            raise ValueError("unknown permission")
        with self.db.tx() as c:
            c.execute("UPDATE api_keys SET scopes = ? WHERE id = ? AND revoked_at IS NULL", (" ".join(sorted(set(scopes))), kid))
        return self.get(kid)

    def verify(self, key: str, ip: str = "") -> AppKey | None:
        if not key.startswith(KEY_PREFIX):
            return None
        r = self.db.one("SELECT * FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL", (_hash(key),))
        if r is None:
            return None
        now = time.monotonic()
        if now - self._touched.get(r["id"], -1e9) > 30:  # last use, at most every 30 s (no write per request)
            self._touched[r["id"]] = now
            with self.db.tx() as c:
                c.execute("UPDATE api_keys SET last_used_at = ?, last_ip = ? WHERE id = ?", (utcnow(), ip[:64], r["id"]))
        return AppKey(r["id"], r["name"], r["kind"], r["scopes"].split())

    # ---- pairing ----------------------------------------------------------------------------------------
    def pair_code(self, name: str, kind: str = "phone", scopes: list[str] | None = None) -> dict[str, Any]:
        """A one-time code (10 min) that an app or phone swaps for its own key: no key ever has to be typed."""
        scopes = scopes or PHONE_SCOPES
        if any(s not in SCOPES for s in scopes):
            raise ValueError("unknown permission")
        code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
        expires = datetime.now(UTC) + timedelta(seconds=PAIR_TTL_S)
        with self.db.tx() as c:
            c.execute("DELETE FROM pair_codes WHERE expires_at < ?", (utcnow(),))
            c.execute("INSERT INTO pair_codes(code_hash, name, kind, scopes, expires_at) VALUES (?,?,?,?,?)",
                      (_hash(code), name.strip()[:60] or "Phone", kind, " ".join(scopes),
                       expires.isoformat(timespec="seconds").replace("+00:00", "Z")))
        return {"code": f"{code[:4]}-{code[4:]}", "expires_in": PAIR_TTL_S, "scopes": scopes}

    def redeem(self, code: str, name: str = "") -> tuple[dict[str, Any], str] | None:
        norm = re.sub(r"[^A-Z0-9]", "", code.upper())
        with self._lock:
            now = time.monotonic()
            self._fails = [t for t in self._fails if now - t < PAIR_TTL_S]
            if len(self._fails) >= PAIR_MAX_FAILS:
                raise PermissionError("too many wrong codes - make a new one in PIP and try again in 10 minutes")
            with self.db.tx() as c:
                r = c.execute("SELECT * FROM pair_codes WHERE code_hash = ? AND expires_at >= ?",
                              (_hash(norm), utcnow())).fetchone()
                if r is not None:
                    c.execute("DELETE FROM pair_codes WHERE code_hash = ?", (r[0],))
            if r is None:
                self._fails.append(now)
                return None
        return self.create(name.strip() or r[1], r[3].split(), kind=r[2])
