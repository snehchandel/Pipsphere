"""Builds the device CALENDAR_SYNC payload and the desktop Today/Tomorrow/calendar views."""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..alarms.schedule import upcoming


def _local_day(utc_iso: str, tz: ZoneInfo) -> tuple[date, str]:
    dt = datetime.strptime(utc_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(tz)
    return dt.date(), dt.strftime("%H:%M")


def day_items(tasks: list[dict[str, Any]], reminders: list[dict[str, Any]], alarms: list[dict[str, Any]],
              day: date, tz: ZoneInfo) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for t in tasks:
        if t["target_date"] == day.isoformat() and t["status"] != "ARCHIVED":
            steps = t.get("steps") or []
            minutes = t.get("block_min") or sum(s["duration_min"] for s in steps if s["status"] != "COMPLETED") or \
                sum(s["duration_min"] for s in steps) or 30
            items.append({"id": t["id"], "title": t["title"], "hhmm": t.get("start_hhmm") or "", "kind": 0,
                          "done": t["status"] == "COMPLETED", "active": t["status"] == "ACTIVE",
                          "duration_min": minutes})
    for r in reminders:
        d, hhmm = _local_day(r["due_utc"], tz)
        if d == day:
            items.append({"id": r["id"], "title": r["title"], "hhmm": hhmm, "kind": 1, "done": bool(r["done"]),
                          "active": False, "duration_min": 15})
    weekday = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"][day.weekday()]
    for a in alarms:
        if not a.get("enabled"):
            continue
        if a.get("schedule_kind") == "ONCE" and a.get("fire_utc"):
            d, hhmm = _local_day(a["fire_utc"], tz)
            if d != day:
                continue
        elif a.get("schedule_kind") == "RECURRING" and weekday in (a.get("rrule_days") or "").split(","):
            hhmm = a["local_hhmm"]
        else:
            continue
        items.append({"id": a["id"], "title": a["title"], "hhmm": hhmm, "kind": 2, "done": False,
                      "active": False, "duration_min": 10, "recurring": a.get("schedule_kind") == "RECURRING"})
    # active first, then timed items by time, then the rest; done items sink
    return sorted(items, key=lambda i: (i["done"], not i["active"], i["hhmm"] or "99:99"))


def upcoming_items(tasks: list[dict[str, Any]], reminders: list[dict[str, Any]], alarms: list[dict[str, Any]],
                   today: date, tz: ZoneInfo, days: int = 7, limit: int = 6) -> list[dict[str, Any]]:
    """Open items after today (the next week), soonest first, for the device board's "Coming up" list."""
    out: list[dict[str, Any]] = []
    for k in range(1, days + 1):
        day = today + timedelta(days=k)
        for i in day_items(tasks, reminders, alarms, day, tz):
            if i["done"]:
                continue
            out.append({"day": day.strftime("%a"), "hhmm": i["hhmm"], "title": i["title"][:39], "kind": i["kind"]})
            if len(out) >= limit:
                return out
    return out


HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def day_window(day_end: str, day_start: str) -> tuple[str, str]:
    """The user's day as ("HH:MM" end, "HH:MM" start), or ("", "") when off or not a usable window."""
    if HHMM_RE.match(day_end or "") and HHMM_RE.match(day_start or "") and day_end != day_start:
        return day_end, day_start
    return "", ""


def logical_today(now: datetime, day_start: str = "") -> date:
    """The user's "today": before their day starts (e.g. 01:30 with a 06:00 start) it is still yesterday, so the
    new date's items stay in "coming up" until the day begins."""
    if day_start and HHMM_RE.match(day_start) and now.strftime("%H:%M") < day_start:
        return now.date() - timedelta(days=1)
    return now.date()


def calendar_sync(tasks: list[dict[str, Any]], reminders: list[dict[str, Any]], alarms: list[dict[str, Any]],
                  parked_count: int, tz: ZoneInfo, rev: int, day_end: str = "", day_start: str = "",
                  now: datetime | None = None) -> dict[str, Any]:
    day_end, day_start = day_window(day_end, day_start)
    now = now or datetime.now(tz)
    today = logical_today(now, day_start)
    t_items = day_items(tasks, reminders, alarms, today, tz)
    tomorrow = day_items(tasks, reminders, alarms, today + timedelta(days=1), tz)
    return {
        "upcoming": upcoming_items(tasks, reminders, alarms, today, tz),
        # PIP hides today from day_end until day_start by its own clock ("" = never)
        "day_end": day_end, "day_start": day_start,
        "rev": rev,
        "date_label": now.strftime("%a, %b ") + str(now.day),  # the calendar date, even before the user's day starts
        "today": [{"id": i["id"][:23], "title": i["title"][:39], "hhmm": i["hhmm"], "kind": i["kind"],
                   "done": i["done"]} for i in t_items[:8]],
        "tomorrow_count": len(tomorrow),
        "parked_count": parked_count,
        "upcoming_alarms": upcoming(alarms, tz),
    }
