"""Google Calendar via OAuth (PKCE) and the JSON API. The desktop client id is the user's, never shipped."""
from __future__ import annotations

import hashlib
import secrets
from base64 import urlsafe_b64encode
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

import httpx

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"
SCOPE = "https://www.googleapis.com/auth/calendar"
OWN_NAMES = ("Pipsphere", "PIP")  # the calendar the app writes to; "PIP" before 1.5


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def auth_url(client_id: str, redirect: str, state: str, challenge: str) -> str:
    return AUTH + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent",
    })


class GoogleCalendar:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(timeout=30)

    def exchange(self, client_id: str, code: str, redirect: str, verifier: str,
                 client_secret: str = "") -> dict[str, Any]:
        data = {"client_id": client_id, "code": code, "redirect_uri": redirect,
                "grant_type": "authorization_code", "code_verifier": verifier}
        if client_secret:
            data["client_secret"] = client_secret
        r = self.client.post(TOKEN, data=data)
        r.raise_for_status()
        return r.json()

    def refresh(self, client_id: str, refresh_token: str, client_secret: str = "") -> dict[str, Any]:
        data = {"client_id": client_id, "refresh_token": refresh_token, "grant_type": "refresh_token"}
        if client_secret:
            data["client_secret"] = client_secret
        r = self.client.post(TOKEN, data=data)
        r.raise_for_status()
        body = r.json()
        body.setdefault("refresh_token", refresh_token)
        return body

    def _get(self, access: str, path: str, **params: Any) -> dict[str, Any]:
        r = self.client.get(API + path, headers={"Authorization": f"Bearer {access}"}, params=params or None)
        r.raise_for_status()
        return r.json()

    def calendars(self, access: str) -> list[dict[str, str]]:
        body = self._get(access, "/users/me/calendarList")
        return [{"id": c["id"], "name": c.get("summary") or c["id"], "primary": bool(c.get("primary"))}
                for c in body.get("items") or []]

    def events(self, access: str, calendar_id: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        body = self._get(access, f"/calendars/{quote(calendar_id, safe='')}/events",
                         timeMin=start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         timeMax=end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         singleEvents="true", maxResults="250")
        out = []
        for ev in body.get("items") or []:
            if ev.get("status") == "cancelled":
                continue
            start_v = ev.get("start") or {}
            end_v = ev.get("end") or {}
            all_day = "date" in start_v and "dateTime" not in start_v
            out.append({
                "uid": ev["id"], "title": ev.get("summary") or "(untitled)",
                "start": start_v.get("date") if all_day else _to_z(start_v.get("dateTime") or ""),
                "end": end_v.get("date") if all_day else _to_z(end_v.get("dateTime") or ""),
                "all_day": all_day, "etag": ev.get("etag") or "",
            })
        return out

    def ensure_pip(self, access: str) -> str:
        for cal in self.calendars(access):
            if cal["name"] in OWN_NAMES:
                return cal["id"]
        r = self.client.post(API + "/calendars", headers={"Authorization": f"Bearer {access}"},
                             json={"summary": OWN_NAMES[0], "description": "Tasks and reminders from Pipsphere"})
        r.raise_for_status()
        return str(r.json()["id"])

    def upsert(self, access: str, calendar_id: str, remote_id: str | None, title: str,
               start: datetime, end: datetime) -> str:
        body = {"summary": title,
                "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}
        headers = {"Authorization": f"Bearer {access}"}
        cal = quote(calendar_id, safe="")
        if remote_id:
            r = self.client.put(f"{API}/calendars/{cal}/events/{quote(remote_id, safe='')}", headers=headers, json=body)
        else:
            r = self.client.post(f"{API}/calendars/{cal}/events", headers=headers, json=body)
        r.raise_for_status()
        return str(r.json()["id"])

    def delete(self, access: str, calendar_id: str, remote_id: str) -> None:
        r = self.client.delete(
            f"{API}/calendars/{quote(calendar_id, safe='')}/events/{quote(remote_id, safe='')}",
                               headers={"Authorization": f"Bearer {access}"})
        if r.status_code not in (200, 204, 404, 410):
            r.raise_for_status()


def _to_z(value: str) -> str:
    if not value:
        return ""
    if value.endswith("Z"):
        return value[:19] + "Z" if len(value) > 20 else value
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return value
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def window(now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or datetime.now(UTC)
    return now - timedelta(days=14), now + timedelta(days=60)
