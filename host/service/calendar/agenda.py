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


_WEEK = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


def task_on_day(t: dict[str, Any], day: date) -> tuple[bool, bool]:
    """Whether a task (once, or on its weekly days) falls on `day`, and whether that day is done."""
    if t.get("status") == "ARCHIVED":
        return False, False
    rule = str(t.get("rrule_days") or "").strip()
    if not rule:
        if t.get("target_date") != day.isoformat():
            return False, False
        return True, t.get("status") == "COMPLETED"
    try:
        start = date.fromisoformat(str(t.get("target_date") or ""))
    except ValueError:
        return False, False
    if day < start or _WEEK[day.weekday()] not in rule.split(","):
        return False, False
    return True, day.isoformat() in set(t.get("done_dates") or [])


def day_items(tasks: list[dict[str, Any]], reminders: list[dict[str, Any]], alarms: list[dict[str, Any]],
              day: date, tz: ZoneInfo, events: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for t in tasks:
        occurs, done = task_on_day(t, day)
        if occurs:
            steps = t.get("steps") or []
            minutes = t.get("block_min") or sum(s["duration_min"] for s in steps if s["status"] != "COMPLETED") or \
                sum(s["duration_min"] for s in steps) or 30
            items.append({"id": t["id"], "title": t["title"], "hhmm": t.get("start_hhmm") or "", "kind": 0,
                          "done": done, "active": t["status"] == "ACTIVE" and not done,
                          "duration_min": minutes, "recurring": bool(t.get("rrule_days")),
                          "priority": int(t.get("priority") or 0), "note": t.get("note") or ""})
    for r in reminders:
        d, hhmm = _local_day(r["due_utc"], tz)
        if d == day:
            items.append({"id": r["id"], "title": r["title"], "hhmm": hhmm, "kind": 1, "done": bool(r["done"]),
                          "active": False, "duration_min": 15, "note": r.get("note") or ""})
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
    for e in events or []:
        d, hhmm, minutes = _event_when(e, tz)
        if d == day:
            item = {"id": e["id"], "title": e["title"], "hhmm": hhmm, "kind": 4, "done": False,
                    "active": False, "duration_min": minutes, "external": not e.get("local"),
                    "source": e.get("provider") or ""}
            if e.get("local"):  # made in the app: editable here (calendar/events.py)
                item.update(location=e.get("location") or "", note=e.get("note") or "")
            items.append(item)
    # active first, then timed items by time, then the rest; done items sink
    return sorted(items, key=lambda i: (i["done"], not i["active"], i["hhmm"] or "99:99"))


def _as_utc(raw: str) -> datetime | None:
    text = raw.strip().replace("Z", "")
    if "." in text:
        text = text.split(".", 1)[0]
    for fmt, size in (("%Y-%m-%dT%H:%M:%S", 19), ("%Y-%m-%d %H:%M:%S", 19)):
        try:
            return datetime.strptime(text[:size], fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _event_when(e: dict[str, Any], tz: ZoneInfo) -> tuple[date, str, int]:
    raw = str(e.get("start_utc") or "")
    if e.get("all_day") or len(raw) == 10:
        try:
            return date.fromisoformat(raw[:10]), "", 30
        except ValueError:
            return date.min, "", 30
    start = _as_utc(raw)
    if start is None:
        return date.min, "", 30
    local = start.astimezone(tz)
    end = _as_utc(str(e.get("end_utc") or ""))
    minutes = max(15, int((end - start).total_seconds() // 60)) if end and end > start else 30
    return local.date(), local.strftime("%H:%M"), minutes


def upcoming_items(tasks: list[dict[str, Any]], reminders: list[dict[str, Any]], alarms: list[dict[str, Any]],
                   today: date, tz: ZoneInfo, days: int = 7, limit: int = 6,
                   events: list[dict[str, Any]] | None = None,
                   extra: dict[str, list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
    """Open items after today (the next week), soonest first, for the device board's "Coming up" list. `events`
    (synced calendars) and `extra` (meeting items by ISO date) join them as on the app's day lists."""
    out: list[dict[str, Any]] = []
    for k in range(1, days + 1):
        day = today + timedelta(days=k)
        for i in device_day(tasks, reminders, alarms, day, tz, events, extra):
            if i["done"]:
                continue
            out.append({"day": day.strftime("%a"), "hhmm": i["hhmm"], "title": i["title"][:39], "kind": i["kind"]})
            if len(out) >= limit:
                return out
    return out


def upcoming_feed(tasks: list[dict[str, Any]], reminders: list[dict[str, Any]], alarms: list[dict[str, Any]],
                  today: date, tz: ZoneInfo, days: int = 30, events: list[dict[str, Any]] | None = None,
                  ) -> list[dict[str, Any]]:
    """Day groups for the desktop Upcoming view (not the 6-line device board). Includes overdue open work."""
    days = max(1, min(days, 60))
    groups: list[dict[str, Any]] = []
    overdue: list[dict[str, Any]] = []
    for t in tasks:
        if t.get("status") in ("ARCHIVED", "COMPLETED") or t.get("rrule_days"):
            continue
        try:
            d = date.fromisoformat(str(t.get("target_date") or ""))
        except ValueError:
            continue
        if d < today:
            overdue.append({"id": t["id"], "title": t["title"], "hhmm": t.get("start_hhmm") or "", "kind": 0,
                            "done": False, "date": d.isoformat(), "priority": int(t.get("priority") or 0),
                            "note": t.get("note") or ""})
    for r in reminders:
        if r.get("done"):
            continue
        d, hhmm = _local_day(r["due_utc"], tz)
        if d < today:
            overdue.append({"id": r["id"], "title": r["title"], "hhmm": hhmm, "kind": 1, "done": False,
                            "date": d.isoformat(), "note": r.get("note") or ""})
    if overdue:
        overdue.sort(key=lambda i: (i["date"], i["hhmm"] or "99:99"))
        groups.append({"date": "", "label": "Overdue", "bucket": "overdue", "items": overdue})
    for k in range(days):
        day = today + timedelta(days=k)
        label = "Today" if k == 0 else "Tomorrow" if k == 1 else day.strftime("%A")
        groups.append({"date": day.isoformat(), "label": label, "bucket": upcoming_bucket(day, today),
                       "items": [i for i in day_items(tasks, reminders, alarms, day, tz, events) if not i["done"]]})
    return groups


def upcoming_bucket(day: date, today: date) -> str:
    """Which part of the Upcoming view a day belongs to: today, tomorrow, the rest of this week (to Sunday), later."""
    if day < today:
        return "overdue"
    if day == today:
        return "today"
    if day == today + timedelta(days=1):
        return "tomorrow"
    return "week" if day <= today + timedelta(days=6 - today.weekday()) else "later"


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


def device_day(tasks: list[dict[str, Any]], reminders: list[dict[str, Any]], alarms: list[dict[str, Any]],
               day: date, tz: ZoneInfo, events: list[dict[str, Any]] | None = None,
               extra: dict[str, list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
    """One day as every list in the app shows it (`/calendar`): tasks, reminders, alarms, synced events (kind 4)
    and the meeting items still to decide (kind 3), in day_items' order."""
    items = day_items(tasks, reminders, alarms, day, tz, events) + list((extra or {}).get(day.isoformat(), []))
    return sorted(items, key=lambda i: (bool(i.get("done")), not i.get("active"), i.get("hhmm") or "99:99"))


def calendar_sync(tasks: list[dict[str, Any]], reminders: list[dict[str, Any]], alarms: list[dict[str, Any]],
                  parked_count: int, tz: ZoneInfo, rev: int, day_end: str = "", day_start: str = "",
                  now: datetime | None = None, events: list[dict[str, Any]] | None = None,
                  extra: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    day_end, day_start = day_window(day_end, day_start)
    now = now or datetime.now(tz)
    today = logical_today(now, day_start)
    t_items = device_day(tasks, reminders, alarms, today, tz, events, extra)
    tomorrow = device_day(tasks, reminders, alarms, today + timedelta(days=1), tz, events, extra)
    doable = [i for i in t_items if i["kind"] in (0, 1)]  # the app's done ring: tasks and reminders
    return {
        "upcoming": upcoming_items(tasks, reminders, alarms, today, tz, events=events, extra=extra),
        "today_done": sum(1 for i in doable if i["done"]), "today_total": len(doable),
        # PIP hides today from day_end until day_start by its own clock ("" = never)
        "day_end": day_end, "day_start": day_start,
        "rev": rev,
        "date_label": now.strftime("%a, %b ") + str(now.day),  # the calendar date, even before the user's day starts
        "today": [{"id": str(i["id"])[:23], "title": i["title"][:39], "hhmm": i["hhmm"], "kind": i["kind"],
                   "done": bool(i["done"]), **({"imp": True} if int(i.get("priority") or 0) > 0 else {})}
                  for i in t_items[:8]],
        "tomorrow_count": len(tomorrow),
        "parked_count": parked_count,
        "upcoming_alarms": upcoming(alarms, tz),
    }
