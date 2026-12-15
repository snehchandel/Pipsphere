"""Events made in the app (migration 024): the calendar's New event and a note's event block.

An event is a local day, a start time ("" = all day) and a length. The calendar lists them as kind 4 next to the
events synced from the phone (`CalendarSync.events_for` adds them, so PIP's own agenda and the Upcoming page get
them too), and the calendar export sends them to PIP's calendar on Google or iCloud, so they reach the phone."""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..storage.db import Database, new_id, utcnow

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
FIELDS = ("title", "date", "hhmm", "duration_min", "location", "note")


def _clean(fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if fields.get("title") is not None:
        out["title"] = " ".join(str(fields["title"]).split())[:200] or "Event"
    if fields.get("date") is not None:
        out["date"] = date.fromisoformat(str(fields["date"])[:10]).isoformat()
    if fields.get("hhmm") is not None:
        t = str(fields["hhmm"]).strip()
        if t and not HHMM.match(t):
            raise ValueError("time must be HH:MM")
        out["hhmm"] = t
    if fields.get("duration_min") is not None:
        out["duration_min"] = max(5, min(24 * 60, int(fields["duration_min"])))
    for k, cap in (("location", 200), ("note", 2000)):
        if fields.get(k) is not None:
            out[k] = str(fields[k]).strip()[:cap] or None
    return out


class EventStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, title: str, day: str, hhmm: str = "", duration_min: int = 60, location: str | None = None,
               note: str | None = None, source: str = "app", source_ref: str | None = None) -> dict[str, Any]:
        f = _clean({"title": title, "date": day, "hhmm": hhmm, "duration_min": duration_min, "location": location,
                    "note": note})
        eid = new_id("evt")
        now = utcnow()
        with self.db.tx() as c:
            c.execute("INSERT INTO local_events(id, title, date, hhmm, duration_min, location, note, source, source_ref, "
                      "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (eid, f["title"], f["date"], f["hhmm"], f["duration_min"], f.get("location"), f.get("note"),
                       source, source_ref, now, now))
        return self.get(eid) or {}

    def get(self, eid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM local_events WHERE id=?", (eid,))
        return dict(r) if r else None

    def update(self, eid: str, **fields: Any) -> dict[str, Any] | None:
        f = _clean({k: v for k, v in fields.items() if k in FIELDS})
        if self.get(eid) is None:
            return None
        if f:
            with self.db.tx() as c:
                c.execute(f"UPDATE local_events SET {', '.join(f'{k}=?' for k in f)}, updated_at=? WHERE id=?",
                          (*f.values(), utcnow(), eid))
        return self.get(eid)

    def delete(self, eid: str) -> bool:
        with self.db.tx() as c:
            return c.execute("DELETE FROM local_events WHERE id=?", (eid,)).rowcount == 1

    def between(self, first: str, last: str) -> list[dict[str, Any]]:
        """Events on the local days first..last (ISO dates, both included)."""
        return [dict(r) for r in self.db.query(
            "SELECT * FROM local_events WHERE date >= ? AND date <= ? ORDER BY date, hhmm", (first, last))]


def start_end(e: dict[str, Any], tz: ZoneInfo) -> tuple[datetime, datetime, bool]:
    """When an event starts and ends (aware datetimes in `tz`); all-day events cover the whole day."""
    d = date.fromisoformat(e["date"])
    if not e.get("hhmm"):
        start = datetime(d.year, d.month, d.day, tzinfo=tz)
        return start, start + timedelta(days=1), True
    hh, mm = (int(x) for x in e["hhmm"].split(":"))
    start = datetime(d.year, d.month, d.day, hh, mm, tzinfo=tz)
    return start, start + timedelta(minutes=int(e.get("duration_min") or 60)), False


def as_synced(e: dict[str, Any], tz: ZoneInfo) -> dict[str, Any]:
    """An app event in the shape of a synced one (external_events row), so every day list reads both alike."""
    start, end, all_day = start_end(e, tz)
    z = "%Y-%m-%dT%H:%M:%SZ"
    return {"id": e["id"], "title": e["title"], "provider": "pip", "all_day": int(all_day),
            "start_utc": e["date"] if all_day else start.astimezone(UTC).strftime(z),
            "end_utc": None if all_day else end.astimezone(UTC).strftime(z),
            "location": e.get("location") or "", "note": e.get("note") or "", "local": True}
