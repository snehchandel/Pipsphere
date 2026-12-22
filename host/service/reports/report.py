"""Error reports people can look at and share (ADR-056).

"Send error report" (Settings, the error banner) builds a report from what PIP already keeps - logs/errors.log, the
event_log table, the board's diagnostics, the end of logs/pip.log - plus versions, scrubs it (scrub.py), and shows the
user every file exactly as it would be sent. Nothing leaves the PC by itself: "Save and open a GitHub issue" writes
the zip into <data>/reports and opens a prefilled issue in the browser, where the user attaches the zip and presses
Submit (the repository is public, so the issue is too). "Send to the developer" (ADR-078, only when a feedback address
is set) posts the same files to the developer's private Google Sheet: no account, not public. An idea carries no logs at all.
Crash reporting (prefs `crash_reports`, off by default)
only keeps a list of problems on this PC until the user reviews and sends a report.
"""
from __future__ import annotations

import io
import json
import logging
import platform
import secrets as pysecrets
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from ..version import app_version
from ..webclient import ssl_context
from .scrub import Scrubber

log = logging.getLogger("pip.reports")
ERROR_LINES = 300
LOG_LINES = 400
EVENTS = 200
QUEUE_MAX = 200
ISSUE_BODY_MAX = 5500  # GitHub refuses very long new-issue links


@dataclass
class Report:
    id: str
    created: float
    files: dict[str, str] = field(default_factory=dict)
    summary: dict[str, Any] = field(default_factory=dict)
    kind: str = "bug"

    def zip_bytes(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, text in self.files.items():
                z.writestr(name, text)
        return buf.getvalue()

    def file_name(self) -> str:
        prefix = "PIP-idea-" if self.kind == "idea" else "PIP-error-report-"
        return prefix + time.strftime("%Y%m%d-%H%M%S", time.localtime(self.created)) + ".zip"

    def preview(self) -> dict[str, Any]:
        return {"id": self.id, "file_name": self.file_name(), "size": len(self.zip_bytes()),
                "kind": self.kind,
                "files": [{"name": n, "text": t, "bytes": len(t.encode("utf-8"))} for n, t in self.files.items()]}


def tail(path: Path, n: int, rotated: int = 1) -> list[str]:
    """The last n lines of a log, reaching into path.1 (RotatingFileHandler) when the current file is short."""
    out: list[str] = []
    for p in [path] + [path.with_name(f"{path.name}.{i}") for i in range(1, rotated + 1)]:
        if len(out) >= n or not p.is_file():
            continue
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        out = lines[-(n - len(out)):] + out
    return out[-n:]


README = """Pipsphere error report
================
Made by Pipsphere {version} on {created}. The person who sent it saw every file below before sending.

Removed before it was saved: keys and tokens, passwords, e-mail addresses, IP and MAC addresses, Wi-Fi network
names, folders with the user's name, the PC's name, people's names, and the user's own words (titles and text of
tasks, notes, reminders, alarms and meetings, transcripts, summaries, voice commands). Quoted text in log lines is
replaced by <text>.

Files:
  summary.json  versions (app, firmware, operating system) and what Pipsphere runs with
  errors.txt    recent errors and warnings (logs/errors.log)
  events.txt    Pipsphere's recent event log
  device.json   the PIP board's diagnostics, if one is connected
  pip.log       the end of Pipsphere's main log (if included)
  problems.json problems noted by crash reporting (if turned on)
  note.txt      what the user wrote (if anything)
"""


def build_report(scrub: Scrubber, *, logs_dir: Path, versions: dict[str, Any], facts: dict[str, Any],
                 device: dict[str, Any] | None, events: list[dict[str, Any]], problems: list[dict[str, Any]],
                 note: str = "", include_logs: bool = True, now: float | None = None) -> Report:
    now = time.time() if now is None else now
    r = Report(id=pysecrets.token_hex(8), created=now)
    created = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
    errors = tail(logs_dir / "errors.log", ERROR_LINES, rotated=2)
    ev_lines = [f"{e.get('ts_utc', '')} {e.get('level', '')} {e.get('category', '')}: {e.get('message', '')}"
                for e in events[:EVENTS]]
    cats: dict[str, int] = {}
    for e in events[:EVENTS]:
        if str(e.get("level")) in ("ERROR", "WARNING"):
            cats[str(e.get("category"))] = cats.get(str(e.get("category")), 0) + 1
    r.summary = {"versions": scrub.value(versions), "app": scrub.value(facts), "recent_problems_by_category": cats,
                 "created": created}
    r.files["README.txt"] = README.format(version=versions.get("app", "?"), created=created)
    r.files["summary.json"] = json.dumps(r.summary, indent=2, ensure_ascii=False)
    r.files["errors.txt"] = scrub.lines("\n".join(errors)) or "(no errors logged)"
    r.files["events.txt"] = scrub.lines("\n".join(ev_lines)) or "(no events)"
    r.files["device.json"] = scrub.json(device) if device else "null"
    if include_logs:
        r.files["pip.log"] = scrub.lines("\n".join(tail(logs_dir / "pip.log", LOG_LINES, rotated=1))) or "(empty)"
    if problems:
        r.files["problems.json"] = scrub.json(problems[-QUEUE_MAX:])
    if note.strip():
        r.files["note.txt"] = scrub.text(note.strip()[:4000])
    return r


def build_idea(scrub: Scrubber, *, versions: dict[str, Any], note: str, now: float | None = None) -> Report:
    """An idea: the user's words and the versions, nothing else."""
    now = time.time() if now is None else now
    r = Report(id=pysecrets.token_hex(8), created=now, kind="idea")
    r.summary = {"versions": scrub.value(versions), "created": time.strftime("%Y-%m-%d %H:%M", time.localtime(now))}
    r.files["note.txt"] = scrub.text(note.strip()[:4000])
    r.files["summary.json"] = json.dumps(r.summary, indent=2, ensure_ascii=False)
    return r


class SendFailed(Exception):
    """The report did not reach the developer; the text is for the user."""


def can_send(url: str) -> bool:
    """HTTPS only (a report never travels readable); plain HTTP just to this PC, for tests."""
    u = httpx.URL(url) if url else None
    return bool(u and (u.scheme == "https" or (u.scheme == "http" and u.host in ("127.0.0.1", "localhost"))))


def send_report(url: str, report: Report, contact: str = "") -> None:
    if not can_send(url):
        raise SendFailed("Sending isn't set up in this version. Save the report instead.")
    body = {"id": report.id, "kind": report.kind, "contact": contact.strip(), "files": report.files}
    try:
        # Google Apps Script runs the script, then redirects to the page that holds its answer
        with httpx.Client(timeout=45.0, verify=ssl_context(), follow_redirects=True) as c:
            reply = c.post(url, json=body)
    except httpx.HTTPError as e:
        log.info("report not sent: %s", type(e).__name__)
        raise SendFailed("Could not reach the feedback service. Check your internet connection and try again, "
                         "or save the report.") from None
    try:
        got = reply.json()
    except ValueError:  # an error page
        got = None
    if reply.status_code == 200 and isinstance(got, dict) and got.get("ok") is True:
        return
    why = got.get("message") if isinstance(got, dict) else None
    log.info("report not sent: status %d, %s", reply.status_code, "busy" if why == "busy" else "refused")
    if why == "busy":
        raise SendFailed("Too many reports are coming in right now. Try again later, or save the report.")
    raise SendFailed("The feedback service could not take the report. Try again later, or save it.")


def issue_url(base: str, report: Report) -> str:
    """A new GitHub issue, filled in: what happened, versions, the problem categories. The zip is attached by hand."""
    v = report.summary.get("versions", {})
    if report.kind == "idea":
        idea = report.files["note.txt"].strip()
        title = "Idea: " + (idea.splitlines() or ["Pipsphere"])[0][:80]
        body = f"{idea}\n\nApp {v.get('app', '?')} · {v.get('os', '?')}"
        return base + "?" + urlencode({"title": title, "body": body[:ISSUE_BODY_MAX], "labels": "enhancement"})
    note_txt = report.files.get("note.txt", "").strip() or "(please describe what you were doing)"
    cats = report.summary.get("recent_problems_by_category") or {}
    lines = [ln for ln in report.files.get("errors.txt", "").splitlines() if " ERROR " in ln][-6:]
    body = "\n".join([
        "**What happened**", note_txt[:1500], "",
        "**Versions**",
        f"App {v.get('app', '?')} · firmware {v.get('firmware_device') or 'no board'} · {v.get('os', '?')}", "",
        "**Recent problems**: " + (", ".join(f"{k} x{n}" for k, n in cats.items()) or "none in the event log"),
        "", "```", *[ln[:300] for ln in lines], "```", "",
        f"_Error report attached: {report.file_name()} (made by Pipsphere; personal data removed, checked before sending)._",
    ])[:ISSUE_BODY_MAX]
    first = (report.files.get("note.txt", "").strip().splitlines() or [""])[0][:80]  # the scrubbed note
    return base + "?" + urlencode({"title": "Pipsphere: " + (first or "error report"), "body": body, "labels": "bug"})


class Problems:
    """Crash reporting, opt-in: a list of problems on this PC (category + short title + time) waiting for the user to
    review and send. Nothing is sent from here."""

    def __init__(self, path: Path, enabled: Callable[[], bool]) -> None:
        self.path = path
        self.enabled = enabled
        self._lock = threading.Lock()

    def note(self, category: str, title: str) -> None:
        if not self.enabled():
            return
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                items = self.items()[-(QUEUE_MAX - 1):]
                items.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "category": str(category)[:40],
                              "title": str(title)[:160]})
                self.path.write_text(json.dumps(items), encoding="utf-8")
            except OSError:
                pass

    def items(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


def versions(firmware_device: str | None, firmware_bundled: str | None, packaged: bool) -> dict[str, Any]:
    return {"app": app_version(), "packaged": packaged, "firmware_device": firmware_device,
            "firmware_bundled": firmware_bundled, "os": f"{platform.system()} {platform.release()} ({platform.version()})",
            "machine": platform.machine(), "python": sys.version.split()[0]}


class ErrorReports:
    """Pending reports (built, shown, not yet saved) and the saved zips in <data>/reports."""

    def __init__(self, data_dir: Path, issues_base: str, problems: Problems) -> None:
        self.dir = data_dir / "reports"
        self.issues_base = issues_base
        self.problems = problems
        self.pending: dict[str, Report] = {}
        self.notes: dict[str, str] = {}

    def keep(self, report: Report, note: str) -> Report:
        self.pending[report.id] = report
        self.notes[report.id] = note
        for old in list(self.pending)[:-3]:  # a few at most
            self.pending.pop(old, None)
            self.notes.pop(old, None)
        return report

    def save(self, rid: str) -> dict[str, Any]:
        r = self.pending.get(rid)
        if r is None:
            raise KeyError(rid)
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / r.file_name()
        path.write_bytes(r.zip_bytes())
        if "problems.json" in r.files:
            self.problems.clear()  # they are in this report now
        log.info("error report saved (%d files)", len(r.files))
        return {"path": str(path), "file_name": r.file_name(), "issue_url": issue_url(self.issues_base, r)}

    def send(self, rid: str, url: str, contact: str) -> Report:
        """Raises KeyError (not here any more) or SendFailed; the report stays so the user can try again or save it."""
        r = self.pending.get(rid)
        if r is None:
            raise KeyError(rid)
        send_report(url, r, contact)
        self.pending.pop(rid, None)
        self.notes.pop(rid, None)
        if "problems.json" in r.files:
            self.problems.clear()
        return r

    def path_of(self, name: str) -> Path | None:
        p = (self.dir / name).resolve()
        return p if p.parent == self.dir.resolve() and p.is_file() and p.suffix == ".zip" else None
