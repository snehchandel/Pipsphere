#!/usr/bin/env python3
"""Feedback receiver (ADR-078): takes the bug reports and ideas people send from Pipsphere, without a GitHub account.

Standard library only, one file to copy to a server. It listens on 127.0.0.1; put an HTTPS front end before it (for
example `tailscale funnel`) - it speaks plain HTTP and must never face the internet itself. It can only take reports
in: nothing it has stored can be read over the network.

  feedback_server.py serve [--port 18425] [--dir DIR]
  feedback_server.py list  [--dir DIR]          newest first
  feedback_server.py show <id> [--dir DIR]      one report, every file

A report is one JSON file in DIR. Sender addresses are used for the rate limit in memory and never written down.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

log = logging.getLogger("pip-feedback")
PATH = "/v1/feedback"
MAX_BODY = 1024 * 1024       # the app's biggest report is far smaller
PER_SENDER, SENDER_S = 5, 3600.0
PER_DAY = 200                # from everybody together
MAX_STORED = 2000            # then new ones are refused until old ones are removed
MAX_SENDERS = 4096
MAX_BUSY = 16                # requests handled at once
READ_S = 15.0
KINDS = ("bug", "idea")
ID = re.compile(r"[0-9a-f]{16}")
FILE_NAME = re.compile(r"[A-Za-z0-9_-]{1,40}\.(txt|json|log)")


def clean(v: Any) -> dict[str, Any]:
    """The report as it is stored: known fields with bounded sizes. ValueError when it is not one."""
    if not isinstance(v, dict) or v.get("kind") not in KINDS:
        raise ValueError("kind")
    rid = v.get("id")
    if not isinstance(rid, str) or not ID.fullmatch(rid):
        raise ValueError("id")
    contact, files = v.get("contact", ""), v.get("files")
    if not isinstance(contact, str) or len(contact) > 200:
        raise ValueError("contact")
    if not isinstance(files, dict) or not 1 <= len(files) <= 12:
        raise ValueError("files")
    for name, text in files.items():
        if not FILE_NAME.fullmatch(name) or not isinstance(text, str):
            raise ValueError("files")
    return {"id": rid, "kind": v["kind"], "contact": contact, "files": files}


class Store:
    def __init__(self, folder: Path) -> None:
        self.dir = folder
        self.lock = threading.Lock()
        self.senders: dict[str, deque[float]] = {}
        self.day: deque[float] = deque()

    def allowed(self, sender: str, now: float) -> bool:
        with self.lock:
            while self.day and now - self.day[0] > 86400:
                self.day.popleft()
            q = self.senders.pop(sender, deque())
            while q and now - q[0] > SENDER_S:
                q.popleft()
            ok = len(q) < PER_SENDER and len(self.day) < PER_DAY
            if ok:
                q.append(now)
                self.day.append(now)
            if len(self.senders) >= MAX_SENDERS:
                self.senders.pop(next(iter(self.senders)))
            self.senders[sender] = q
            return ok

    def path(self, rid: str) -> Path:
        return self.dir / f"{rid}.json"

    def save(self, report: dict[str, Any], now: float) -> bool:
        """False: the store is full. The same report sent twice is kept once."""
        with self.lock:
            if self.path(report["id"]).exists():
                return True
            if len(list(self.dir.glob("*.json"))) >= MAX_STORED:
                return False
            tmp = self.path(report["id"]).with_suffix(".tmp")
            tmp.write_text(json.dumps({**report, "received": time.strftime("%Y-%m-%d %H:%M", time.localtime(now))}),
                           encoding="utf-8")
            os.replace(tmp, self.path(report["id"]))
            return True

    def all(self) -> list[dict[str, Any]]:
        files = sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        return [json.loads(p.read_text(encoding="utf-8")) for p in files]


class Handler(BaseHTTPRequestHandler):
    store: Store
    busy: threading.BoundedSemaphore
    timeout = READ_S
    server_version = "pip-feedback"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:  # no addresses in the log
        pass

    def reply(self, status: int, message: str) -> None:
        body = json.dumps({"ok": status < 300, "message": message}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_GET(self) -> None:
        if self.path == "/health":
            self.reply(200, "ready")
        else:
            self.reply(404, "not found")

    def do_POST(self) -> None:
        if not self.busy.acquire(blocking=False):
            return self.reply(503, "busy, try again")
        try:
            self.take()
        finally:
            self.busy.release()

    def take(self) -> None:
        if self.path != PATH:
            return self.reply(404, "not found")
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal():
            return self.reply(411, "length required")
        if int(length) > MAX_BODY:
            return self.reply(413, "too large")
        # the front end on this machine names the sender in the last entry; anyone else is who they connect as
        forwarded = self.headers.get("X-Forwarded-For", "") if self.client_address[0] == "127.0.0.1" else ""
        sender = forwarded.split(",")[-1].strip()[:64] or self.client_address[0]
        now = time.time()
        if not self.store.allowed(sender, now):
            log.warning("refused: too many reports")
            return self.reply(429, "too many reports, try again later")
        try:
            report = clean(json.loads(self.rfile.read(int(length))))
        except (ValueError, RecursionError):
            log.warning("refused: not a report")
            return self.reply(400, "not a report")
        if not self.store.save(report, now):
            log.error("refused: the store is full (%d reports)", MAX_STORED)
            return self.reply(507, "full")
        log.info("received %s %s", report["kind"], report["id"])
        self.reply(201, "received")


def make_server(folder: Path, host: str = "127.0.0.1", port: int = 18425) -> ThreadingHTTPServer:
    folder.mkdir(parents=True, exist_ok=True)
    handler = type("BoundHandler", (Handler,), {"store": Store(folder), "busy": threading.BoundedSemaphore(MAX_BUSY)})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def printable(text: str) -> str:
    """Strangers wrote this: no control characters reach the terminal."""
    return "".join(c if c in "\n\t" or c.isprintable() else "?" for c in text)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Receives bug reports and ideas sent from Pipsphere.")
    p.add_argument("command", choices=("serve", "list", "show"))
    p.add_argument("id", nargs="?", default="")
    p.add_argument("--dir", type=Path, default=Path(os.environ.get("STATE_DIRECTORY") or "/var/lib/pip-feedback"))
    p.add_argument("--port", type=int, default=18425)
    a = p.parse_args(argv)
    if a.command == "serve":
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
        log.info("listening on 127.0.0.1:%d", a.port)
        make_server(a.dir, port=a.port).serve_forever()
        return 0
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    reports = Store(a.dir).all()
    if a.command == "list":
        for r in reports:
            note = " ".join(r["files"].get("note.txt", "").split())[:90]
            print(printable(f"{r['received']}  {r['id']}  {r['kind']:4}  {note}"))
        print(f"{len(reports)} report{'' if len(reports) == 1 else 's'}")
        return 0
    found = next((r for r in reports if r["id"] == a.id), None)
    if found is None:
        print("no such report", file=sys.stderr)
        return 1
    print(printable(f"{found['kind']} {found['id']} received {found['received']}\nreply to: {found['contact'] or '-'}"))
    for name, text in found["files"].items():
        print(printable(f"\n===== {name} =====\n{text}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
