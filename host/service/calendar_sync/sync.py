"""Connect calendars, pull the selected ones, and write timed items to a calendar of the app's own.

A private link (`link.py`, read only) is the simple way for Google, Outlook and others; a Google sign-in with the
user's own OAuth client and iCloud work both ways."""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

import httpx

from ..calendar.agenda import task_on_day
from ..calendar.events import EventStore, as_synced, start_end
from ..config import KEYRING_SERVICE
from ..storage.db import Database, new_id, utcnow
from .google import GoogleCalendar, auth_url, pkce, window
from .icloud import ICloudCalendar
from .link import CalendarLink, LinkError, clean_url

log = logging.getLogger("pip.calendar_sync")
LINK_EVERY_S = 600.0  # a private link hands out the whole calendar each time: every 10 minutes is plenty
RETRY_S = 90.0      # a failing account waits 90 s, then twice as long after each further failure...
RETRY_MAX_S = 3600  # ...up to an hour; a refused sign-in waits the hour at once (the password won't fix itself)


def describe(exc: Exception, stage: str) -> tuple[str, bool]:
    """A short reason for Settings and the log (never the request, which carries the password), and whether the
    service refused the sign-in."""
    if isinstance(exc, LinkError):
        return str(exc), False
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 401:
            return f"sign-in refused (HTTP 401) while {stage} - connect the calendar again", True
        if code == 403:
            return f"not allowed (HTTP 403) while {stage}", False
        return f"HTTP {code} while {stage}", False
    if isinstance(exc, httpx.HTTPError):
        return f"no connection while {stage} ({type(exc).__name__})", False
    return f"{type(exc).__name__} while {stage}", False


class CalendarSync:
    def __init__(self, db: Database, settings: Any, manager: Any,
                 google: GoogleCalendar | None = None, icloud: ICloudCalendar | None = None,
                 link: CalendarLink | None = None) -> None:
        self.db = db
        self.settings = settings
        self.manager = manager
        self.events = EventStore(db)  # events made in the app
        self.google = google or GoogleCalendar()
        self.icloud = icloud or ICloudCalendar()
        self.link = link or CalendarLink()
        self._link_read: dict[str, float] = {}  # account id -> when its link was last read
        self._secrets: dict[str, str] = {}
        self._pending: dict[str, Any] | None = None
        self._importing = False
        self._export_timer: threading.Timer | None = None
        self._retry: dict[str, tuple[int, float]] = {}  # account id -> (failures in a row, monotonic time to retry)
        self._clock = time.monotonic
        self._sync_lock = threading.Lock()  # the 90 s pass and the export after a change never overlap

    # ---- secrets (keyring, or memory when tests disable it) ---------------------------------
    def _put_secret(self, ref: str, value: str) -> None:
        if self.settings.pip_use_keyring:
            import keyring
            keyring.set_password(KEYRING_SERVICE, ref, value)
        else:
            self._secrets[ref] = value

    def _get_secret(self, ref: str) -> str:
        if self.settings.pip_use_keyring:
            import keyring
            return keyring.get_password(KEYRING_SERVICE, ref) or ""
        return self._secrets.get(ref, "")

    def _drop_secret(self, ref: str) -> None:
        self._secrets.pop(ref, None)
        if self.settings.pip_use_keyring:
            import keyring
            try:
                keyring.delete_password(KEYRING_SERVICE, ref)
            except keyring.errors.PasswordDeleteError:
                pass

    # ---- accounts ----------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        accounts = []
        for a in self.db.query("SELECT * FROM calendar_accounts ORDER BY created_at"):
            row = dict(a)
            row.pop("secret_ref", None)
            row["calendars"] = [dict(s) for s in self.db.query(
                "SELECT remote_id, name, selected FROM calendar_sources WHERE account_id=?", (a["id"],))]
            accounts.append(row)
        pending = None
        if self._pending:
            pending = {"status": self._pending.get("status"), "error": self._pending.get("error") or ""}
        return {"accounts": accounts, "google_client_id": str(self.settings.prefs().get("google_oauth_client_id") or ""),
                "pending": pending}

    def _save_sources(self, account_id: str, calendars: list[dict[str, Any]]) -> None:
        with self.db.tx() as c:
            for cal in calendars:
                c.execute("INSERT OR IGNORE INTO calendar_sources(account_id, remote_id, name, selected) VALUES (?,?,?,?)",
                          (account_id, cal["id"], cal["name"][:80], 1 if cal.get("primary", True) else 0))

    def choose(self, account_id: str, selected: list[str], export_enabled: bool) -> dict[str, Any]:
        with self.db.tx() as c:
            c.execute("UPDATE calendar_sources SET selected=0 WHERE account_id=?", (account_id,))
            for remote in selected:
                c.execute("UPDATE calendar_sources SET selected=1 WHERE account_id=? AND remote_id=?", (account_id, remote))
            c.execute("UPDATE calendar_accounts SET export_enabled=? WHERE id=? AND provider<>'link'",
                      (int(export_enabled), account_id))
            c.execute("DELETE FROM external_events WHERE account_id=? AND calendar_id NOT IN (SELECT remote_id FROM "
                      "calendar_sources WHERE account_id=? AND selected=1)", (account_id, account_id))
        self._link_read.pop(account_id, None)  # turned on again: read at the next pass
        return self.status()

    def disconnect(self, account_id: str) -> bool:
        row = self.db.one("SELECT secret_ref FROM calendar_accounts WHERE id=?", (account_id,))
        if row is None:
            return False
        self._drop_secret(row["secret_ref"])
        with self.db.tx() as c:
            c.execute("DELETE FROM external_events WHERE account_id=?", (account_id,))
            c.execute("DELETE FROM exported_items WHERE account_id=?", (account_id,))
            c.execute("DELETE FROM calendar_accounts WHERE id=?", (account_id,))
        return True

    # ---- Google connect (browser, loopback) -------------------------------------------------
    def start_google(self, client_id: str, client_secret: str = "") -> dict[str, str]:
        client_id = client_id.strip()
        if not client_id:
            raise ValueError("Paste the desktop OAuth client id from Google Cloud first.")
        self.settings.save_prefs(google_oauth_client_id=client_id)
        verifier, challenge = pkce()
        state = secrets.token_urlsafe(16)
        holder: dict[str, HTTPServer] = {}

        sync = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                qs = parse_qs(urlparse(self.path).query)
                code = (qs.get("code") or [""])[0]
                got = (qs.get("state") or [""])[0]
                try:
                    if not sync._pending or got != sync._pending.get("state") or not code:
                        raise RuntimeError("Google did not return a usable code.")
                    sync._finish_google(code)
                    sync._pending["status"] = "ok"
                    sync._pending["error"] = ""
                except Exception as exc:  # shown in the wizard, never the token
                    log.warning("google connect failed: %s", type(exc).__name__)
                    if sync._pending is not None:
                        sync._pending["status"] = "error"
                        sync._pending["error"] = "Google sign-in did not finish. Try again."
                body = b"<p>You can close this window and return to Pipsphere.</p>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt: str, *args: Any) -> None:
                return

        server = HTTPServer(("127.0.0.1", 0), Handler)
        holder["server"] = server
        port = server.server_address[1]
        redirect = f"http://127.0.0.1:{port}/"
        self._pending = {"state": state, "verifier": verifier, "redirect": redirect, "client_id": client_id,
                         "client_secret": client_secret.strip(), "status": "waiting", "error": ""}
        threading.Thread(target=server.handle_request, name="pip-google-oauth", daemon=True).start()
        return {"auth_url": auth_url(client_id, redirect, state, challenge)}

    def _finish_google(self, code: str) -> None:
        pending = self._pending or {}
        tokens = self.google.exchange(pending["client_id"], code, pending["redirect"], pending["verifier"],
                                      pending.get("client_secret") or "")
        refresh = str(tokens.get("refresh_token") or "")
        if not refresh:
            raise RuntimeError("no refresh token")
        access = str(tokens.get("access_token") or "")
        secret = json.dumps({"refresh_token": refresh, "client_id": pending["client_id"],
                             "client_secret": pending.get("client_secret") or ""})
        self._store_account("google", "Google", secret, self.google.calendars(access))

    def connect_icloud(self, email: str, app_password: str) -> dict[str, Any]:
        email, app_password = email.strip(), app_password.strip().replace(" ", "")
        if "@" not in email or len(app_password) < 8:
            raise ValueError("Use your Apple ID email and an app-specific password.")
        calendars = self.icloud.discover(email, app_password)
        if not calendars:
            raise RuntimeError("No calendars were found on this iCloud account.")
        secret = json.dumps({"email": email, "app_password": app_password})
        same = self.db.one("SELECT id, secret_ref FROM calendar_accounts WHERE provider='icloud' AND label=?", (email,))
        if same is not None:  # connecting the same Apple ID again renews it instead of adding a second copy
            self._put_secret(same["secret_ref"], secret)
            self._save_sources(same["id"], calendars)
            self._retry.pop(same["id"], None)
            return self.status()
        self._store_account("icloud", email, secret, calendars)
        return self.status()

    def connect_link(self, url: str) -> dict[str, Any]:
        """Add a calendar by its private address: read once to check it, then every few minutes."""
        url = clean_url(url)
        for a in self.db.query("SELECT id, secret_ref FROM calendar_accounts WHERE provider='link'"):
            if self._get_secret(a["secret_ref"]) == url:
                raise LinkError("This calendar is already connected.")
        try:
            name = self.link.name(url)
        except httpx.HTTPStatusError as e:
            raise LinkError(f"The calendar's server refused that address (HTTP {e.response.status_code}). Copy it again from "
                            "the calendar's settings.") from None
        except httpx.HTTPError as e:
            raise LinkError(f"Couldn't reach that address ({type(e).__name__}). Check your connection and try again.") from None
        aid = self._store_account("link", name, url, [{"id": "feed", "name": name}])
        self.sync_all(export=False)
        return {**self.status(), "added": aid}

    def _store_account(self, provider: str, label: str, secret: str, calendars: list[dict[str, Any]]) -> str:
        aid = new_id("cal")
        ref = f"CAL_{aid}"
        self._put_secret(ref, secret)
        with self.db.tx() as c:
            c.execute("INSERT INTO calendar_accounts(id, provider, label, secret_ref, export_enabled, created_at) "
                      "VALUES (?,?,?,?,?,?)", (aid, provider, label[:80], ref, int(provider != "link"), utcnow()))
        self._save_sources(aid, calendars)
        return aid

    # ---- sync --------------------------------------------------------------------------------
    def events_for(self, start_iso: str, days: int) -> list[dict[str, Any]]:
        end = (datetime.strptime(start_iso, "%Y-%m-%d") + timedelta(days=days + 1)).strftime("%Y-%m-%d")
        rows = self.db.query(
            "SELECT e.*, a.provider FROM external_events e JOIN calendar_accounts a ON a.id = e.account_id "
            "WHERE substr(e.start_utc, 1, 10) < ? AND substr(e.start_utc, 1, 10) >= ?",
            (end, (datetime.strptime(start_iso, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")))
        # the same calendar reached through two connected accounts lists each event once
        seen: set[tuple[str, str, str]] = set()
        out = []
        for r in rows:
            key = (r["remote_uid"], r["start_utc"], r["title"])
            if key not in seen:
                seen.add(key)
                out.append(dict(r))
        # events made in the app (calendar/events.py) join them, in the same shape
        last = (datetime.strptime(start_iso, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")
        out += [as_synced(e, self._tz()) for e in self.events.between(start_iso, last)]
        return out

    def _tz(self) -> ZoneInfo:
        tz = getattr(self.manager, "tz", None)
        return tz if isinstance(tz, ZoneInfo) else ZoneInfo("UTC")

    def sync_all(self, export: bool = True, pull: bool = True, now: bool = False) -> dict[str, Any]:
        """`now`: the user asked, so links are read even if they were a minute ago."""
        with self._sync_lock:
            if now:
                self._link_read.clear()
            return self._sync_all(export, pull)

    def _sync_all(self, export: bool, pull: bool) -> dict[str, Any]:
        imported = exported = 0
        errors: list[str] = []
        for account in self.db.query("SELECT * FROM calendar_accounts"):
            fails, retry_at = self._retry.get(account["id"], (0, 0.0))
            if fails and self._clock() < retry_at:
                continue  # still waiting after a failure: no request at all
            if account["provider"] == "link":
                read = self._link_read.get(account["id"])
                if not pull or (read is not None and self._clock() < read + LINK_EVERY_S):
                    continue
            stage = "reading events"
            try:
                if pull:
                    imported += self._pull(dict(account))
                stage = "writing Pipsphere's calendar"
                if export and account["export_enabled"]:
                    exported += self._push(dict(account))
                with self.db.tx() as c:
                    c.execute("UPDATE calendar_accounts SET last_sync_at=?, last_error=NULL WHERE id=?",
                              (utcnow(), account["id"]))
                self._retry.pop(account["id"], None)
            except Exception as exc:
                reason, refused = describe(exc, stage)
                wait = RETRY_MAX_S if refused else min(RETRY_MAX_S, RETRY_S * 2 ** fails)
                self._retry[account["id"]] = (fails + 1, self._clock() + wait)
                log.warning("calendar sync %s failed: %s; next try in %d min", account["provider"], reason,
                            round(wait / 60))
                errors.append(account["provider"])
                with self.db.tx() as c:
                    c.execute("UPDATE calendar_accounts SET last_error=? WHERE id=?", (reason[:200], account["id"]))
        if imported and self.manager is not None:
            self._importing = True
            try:
                self.manager.changed()
            finally:
                self._importing = False
        return {"imported": imported, "exported": exported, "errors": errors}

    def _access_google(self, account: dict[str, Any]) -> str:
        secret = json.loads(self._get_secret(account["secret_ref"]) or "{}")
        tokens = self.google.refresh(secret["client_id"], secret["refresh_token"], secret.get("client_secret") or "")
        return str(tokens["access_token"])

    def _icloud_secret(self, account: dict[str, Any]) -> tuple[str, str]:
        secret = json.loads(self._get_secret(account["secret_ref"]) or "{}")
        return secret["email"], secret["app_password"]

    def _pull(self, account: dict[str, Any]) -> int:
        selected = [dict(r) for r in self.db.query(
            "SELECT remote_id, name FROM calendar_sources WHERE account_id=? AND selected=1", (account["id"],))]
        export_id = account.get("export_calendar_id") or ""
        start, end = window()
        count = 0
        batches: list[tuple[str, list[dict[str, Any]]]] = []
        if account["provider"] == "google":
            access = self._access_google(account)
            for cal in selected:
                if cal["remote_id"] == export_id:
                    continue
                batches.append((cal["remote_id"], self.google.events(access, cal["remote_id"], start, end)))
        elif account["provider"] == "link":
            url = self._get_secret(account["secret_ref"])
            batches += [(cal["remote_id"], self.link.events(url, start, end, self._tz())) for cal in selected]
            self._link_read[account["id"]] = self._clock()
        else:
            email, password = self._icloud_secret(account)
            for cal in selected:
                if cal["remote_id"] == export_id:
                    continue
                batches.append((cal["remote_id"], self.icloud.events(email, password, cal["remote_id"], start, end, self._tz())))
        for remote_id, events in batches:
            self._replace(account["id"], remote_id, events)
            count += len(events)
        return count

    def _replace(self, account_id: str, calendar_id: str, events: list[dict[str, Any]]) -> None:
        now = utcnow()
        with self.db.tx() as c:
            c.execute("DELETE FROM external_events WHERE account_id=? AND calendar_id=?", (account_id, calendar_id))
            for ev in events:
                if not ev.get("start"):
                    continue
                c.execute("INSERT INTO external_events(id, account_id, calendar_id, remote_uid, title, start_utc, "
                          "end_utc, all_day, etag, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (new_id("evt"), account_id, calendar_id, str(ev.get("uid") or ev.get("href") or new_id("uid")),
                           str(ev.get("title") or "(untitled)")[:200], ev["start"], ev.get("end"),
                           int(bool(ev.get("all_day"))), ev.get("etag") or "", now))

    def _push(self, account: dict[str, Any]) -> int:
        items = self._local_items()
        access = ""
        email, password = "", ""
        if account["provider"] == "google":
            access = self._access_google(account)
            cal_id = account.get("export_calendar_id") or self.google.ensure_pip(access)
        else:
            email, password = self._icloud_secret(account)
            home = ""
            sources = list(self.db.query("SELECT remote_id FROM calendar_sources WHERE account_id=? LIMIT 1", (account["id"],)))
            if sources:
                home = sources[0]["remote_id"].rsplit("/", 2)[0] + "/"
            cal_id = account.get("export_calendar_id") or self.icloud.ensure_pip(email, password, home or "https://caldav.icloud.com/")
        if cal_id != account.get("export_calendar_id"):
            with self.db.tx() as c:
                c.execute("UPDATE calendar_accounts SET export_calendar_id=? WHERE id=?", (cal_id, account["id"]))
        existing = {(r["local_kind"], r["local_id"]): dict(r) for r in self.db.query(
            "SELECT * FROM exported_items WHERE account_id=?", (account["id"],))}
        sent = 0
        seen: set[tuple[str, str]] = set()
        for item in items:
            key = (item["kind"], item["id"])
            seen.add(key)
            prev = existing.get(key)
            if prev and prev["fingerprint"] == item["fingerprint"]:
                continue
            remote = prev["remote_id"] if prev else None
            if account["provider"] == "google":
                remote = self.google.upsert(access, cal_id, remote, item["title"], item["start"], item["end"])
            else:
                url = remote or cal_id.rstrip("/") + f"/{item['id']}.ics"
                self.icloud.put(email, password, url, item["id"], item["title"], item["start"], item["end"])
                remote = url
            with self.db.tx() as c:
                c.execute("INSERT INTO exported_items(account_id, local_kind, local_id, remote_id, fingerprint) "
                          "VALUES (?,?,?,?,?) ON CONFLICT(account_id, local_kind, local_id) DO UPDATE SET "
                          "remote_id=excluded.remote_id, fingerprint=excluded.fingerprint",
                          (account["id"], item["kind"], item["id"], remote, item["fingerprint"]))
            sent += 1
        for key, prev in existing.items():
            if key in seen:
                continue
            try:
                if account["provider"] == "google":
                    self.google.delete(access, cal_id, prev["remote_id"])
                else:
                    self.icloud.client.delete(prev["remote_id"], auth=(email, password))
            except httpx.HTTPError:
                pass
            with self.db.tx() as c:
                c.execute("DELETE FROM exported_items WHERE account_id=? AND local_kind=? AND local_id=?",
                          (account["id"], key[0], key[1]))
        return sent

    def _local_items(self) -> list[dict[str, Any]]:
        if self.manager is None:
            return []
        tz: ZoneInfo = self.manager.tz
        today = datetime.now(tz).date()
        out: list[dict[str, Any]] = []
        for t in self.manager.tasks.list_tasks(include_done=False):
            if not t.get("start_hhmm"):
                continue
            days = [today + timedelta(days=k) for k in range(14)] if t.get("rrule_days") else [today]
            if not t.get("rrule_days"):
                try:
                    days = [datetime.strptime(t["target_date"], "%Y-%m-%d").date()]
                except ValueError:
                    continue
            for day in days:
                occurs, done = task_on_day(t, day)
                if not occurs or done:
                    continue
                hh, mm = (int(x) for x in str(t["start_hhmm"]).split(":"))
                start = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
                minutes = int(t.get("block_min") or 30)
                end = start + timedelta(minutes=minutes)
                local_id = f"{t['id']}@{day.isoformat()}" if t.get("rrule_days") else t["id"]
                out.append({"kind": "task", "id": local_id, "title": t["title"], "start": start, "end": end,
                            "fingerprint": f"{t['title']}|{start.isoformat()}|{minutes}"})
        for e in self.events.between(today.isoformat(), (today + timedelta(days=60)).isoformat()):
            start, end, all_day = start_end(e, tz)
            out.append({"kind": "event", "id": e["id"], "title": e["title"], "start": start, "end": end,
                        "fingerprint": f"{e['title']}|{start.isoformat()}|{end.isoformat()}|{int(all_day)}"})
        for r in self.manager.tasks.reminders():
            if r.get("done"):
                continue
            start = datetime.strptime(r["due_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(tz)
            end = start + timedelta(minutes=15)
            out.append({"kind": "reminder", "id": r["id"], "title": r["title"], "start": start, "end": end,
                        "fingerprint": f"{r['title']}|{start.isoformat()}"})
        return out

    def on_change(self, kind: str, _payload: dict[str, Any]) -> None:
        if self._importing or kind == "timer_tick":
            return
        if not self.db.one("SELECT 1 FROM calendar_accounts WHERE export_enabled=1"):
            return
        if self._export_timer:
            self._export_timer.cancel()
        self._export_timer = threading.Timer(2.0, lambda: self.sync_all(export=True, pull=False))
        self._export_timer.daemon = True
        self._export_timer.start()
