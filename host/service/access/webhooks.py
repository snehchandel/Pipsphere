"""Webhooks (ADR-042): when a meeting changes, POST a small JSON event to the URLs connected apps registered.

Each request carries `X-PIP-Event`, `X-PIP-Delivery` and `X-PIP-Signature: sha256=<hex>` (HMAC-SHA256 of the body
with the webhook's secret), so the receiver can check it came from this PC. Three tries (0 s, 5 s, 30 s); the last
status is shown in Settings. Nothing about the meeting's content is sent - the app fetches it with its key."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import queue
import secrets
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from ..storage.db import Database, new_id, utcnow

log = logging.getLogger("pip.webhooks")
EVENTS = {
    "recording.started": "A recording began (on this computer, a phone or a PIP board)",
    "recording.stopped": "A recording ended and waits to be transcribed",
    "meeting.transcribed": "The transcript is ready",
    "meeting.summarized": "The summary is ready",
    "meeting.failed": "Transcription or summary failed",
    "meeting.deleted": "A meeting was deleted",
}
RETRY_S = (0.0, 5.0, 30.0)


def event_for(payload: dict[str, Any]) -> str | None:
    """meeting_updated payload (meetings/service.py) -> the webhook event, or None for progress ticks."""
    st, ss = payload.get("status"), payload.get("summary_status")
    if ss == "READY":
        return "meeting.summarized"
    if ss == "FAILED" or st == "FAILED":
        return "meeting.failed"
    if ss:
        return None
    if st == "RECORDING":
        return "recording.started"
    if st == "QUEUED":
        return "recording.stopped"
    if st == "READY" and payload.get("progress") == 1.0:
        return "meeting.transcribed"
    if st == "DELETED":
        return "meeting.deleted"
    return None


def check_url(url: str) -> str:
    u = urlsplit(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("the webhook URL must start with http:// or https://")
    try:
        ip = ipaddress.ip_address(u.hostname)
        if ip.is_multicast or ip.is_unspecified:
            raise ValueError("that address can't receive webhooks")
    except ValueError as e:
        if "can't" in str(e):
            raise
    return url.strip()


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class Webhooks:
    def __init__(self, db: Database, client: httpx.Client | None = None) -> None:
        self.db = db
        self.client = client
        self._q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()

    def list(self, app_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM webhooks" + (" WHERE app_id = ?" if app_id else "") + " ORDER BY created_at",
                             (app_id,) if app_id else ())
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        return {"id": r["id"], "app_id": r["app_id"], "url": r["url"], "events": r["events"].split(),
                "created_at": r["created_at"], "last_at": r["last_at"], "last_status": r["last_status"],
                "last_error": r["last_error"]}

    def add(self, url: str, events: list[str], app_id: str | None = None) -> dict[str, Any]:
        events = events or list(EVENTS)
        bad = [e for e in events if e not in EVENTS]
        if bad:
            raise ValueError(f"unknown event: {', '.join(bad)}")
        wid, secret = new_id("hook"), "whsec_" + secrets.token_urlsafe(24)
        with self.db.tx() as c:
            c.execute("INSERT INTO webhooks(id, app_id, url, events, secret, created_at) VALUES (?,?,?,?,?,?)",
                      (wid, app_id, check_url(url), " ".join(events), secret, utcnow()))
        return {**self._row(self.db.one("SELECT * FROM webhooks WHERE id = ?", (wid,))), "secret": secret}

    def remove(self, wid: str, app_id: str | None = None) -> bool:
        with self.db.tx() as c:
            sql, args = "DELETE FROM webhooks WHERE id = ?", (wid,)
            if app_id:
                sql, args = sql + " AND app_id = ?", (wid, app_id)
            return bool(c.execute(sql, args).rowcount)

    # ---- delivery -------------------------------------------------------------------------------------
    def on_meeting(self, payload: dict[str, Any]) -> None:
        ev = event_for(payload)
        if ev is None or not payload.get("id"):
            return
        self.emit(ev, {"meeting_id": payload["id"]})

    def emit(self, event: str, data: dict[str, Any]) -> None:
        if not self.db.one("SELECT 1 FROM webhooks LIMIT 1"):
            return
        self._q.put((event, data))
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name="pip-webhooks", daemon=True)
                self._worker.start()

    def wait_idle(self, timeout: float = 10.0) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end and self._q.unfinished_tasks:
            time.sleep(0.02)

    def _run(self) -> None:
        client = self.client or httpx.Client(timeout=10.0)
        while True:
            try:
                event, data = self._q.get(timeout=30)
            except queue.Empty:
                return
            try:
                for hook in self.db.query("SELECT * FROM webhooks"):
                    if event in hook["events"].split():
                        self._deliver(client, hook, event, data)
            except Exception:
                log.exception("webhook delivery failed")
            finally:
                self._q.task_done()

    def _deliver(self, client: httpx.Client, hook: Any, event: str, data: dict[str, Any]) -> None:
        delivery = new_id("dlv")
        body = json.dumps({"event": event, "delivery": delivery, "at": utcnow(), "data": data}).encode()
        headers = {"content-type": "application/json", "user-agent": "PIP-Webhooks/1", "x-pip-event": event,
                   "x-pip-delivery": delivery, "x-pip-signature": sign(hook["secret"], body)}
        status, err = None, None
        for wait in RETRY_S:
            time.sleep(wait)
            try:
                r = client.post(hook["url"], content=body, headers=headers)
                status, err = r.status_code, None if r.is_success else f"HTTP {r.status_code}"
                if r.is_success:
                    break
            except httpx.HTTPError as e:
                status, err = None, type(e).__name__
        with self.db.tx() as c:
            c.execute("UPDATE webhooks SET last_at = ?, last_status = ?, last_error = ? WHERE id = ?",
                      (utcnow(), status, err, hook["id"]))
