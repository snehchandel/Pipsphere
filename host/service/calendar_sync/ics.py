"""A small iCalendar reader and writer. Enough for timed and all-day events, not a full calendar library."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _unfold(text: str) -> str:
    return text.replace("\r\n ", "").replace("\n ", "").replace("\r\n\t", "").replace("\n\t", "")


def _stamp(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def vevent(uid: str, title: str, start: datetime, end: datetime, all_day: bool = False) -> str:
    safe = title.replace("\\", "\\\\").replace("\n", " ").replace(",", "\\,")[:200]
    if all_day:
        ds, de = start.strftime("%Y%m%d"), end.strftime("%Y%m%d")
        when = f"DTSTART;VALUE=DATE:{ds}\nDTEND;VALUE=DATE:{de}\n"
    else:
        when = f"DTSTART:{_stamp(start)}\nDTEND:{_stamp(end)}\n"
    return (f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//PIP//EN\nBEGIN:VEVENT\nUID:{uid}\n"
            f"DTSTAMP:{_stamp(datetime.now(UTC))}\n{when}SUMMARY:{safe}\nEND:VEVENT\nEND:VCALENDAR\n"
            ).replace("\n", "\r\n")  # RFC 5545: lines end in CRLF


def _zone(params: str, local: tzinfo) -> tzinfo:
    """The time zone a DATE-TIME is written in: its TZID (an IANA name, as iCloud and Google write), else the
    user's own zone. A TZID nobody knows (a made-up VTIMEZONE name) also falls back to the user's zone."""
    m = re.search(r"TZID=\"?([^;:\"]+)", params, re.I)
    if m:
        name = m.group(1).strip().lstrip("/")
        for cand in (name, name.split("/", 1)[-1] if name.count("/") > 1 else name):
            try:
                return ZoneInfo(cand)
            except (ZoneInfoNotFoundError, ValueError):
                continue
    return local


def _when(value: str, params: str, local: tzinfo = UTC) -> tuple[str, str | None, bool]:
    """Return (start_utc, end_utc or None, all_day). DATE values stay as YYYY-MM-DD. A time ending in Z is UTC; one
    with a TZID is in that zone; one with neither ("floating") is the user's own local time (RFC 5545 3.3.5).
    Before this, every time was read as UTC, so a 5:30 PM event showed at 5:30 PM UTC."""
    if "VALUE=DATE" in params.upper() and "DATE-TIME" not in params.upper():
        day = value[:8]
        iso = f"{day[:4]}-{day[4:6]}-{day[6:8]}"
        return iso, None, True
    raw = value.strip()
    utc = raw.upper().endswith("Z")
    raw = raw.rstrip("Zz")
    if len(raw) >= 15:
        try:
            dt = datetime.strptime(raw[:15], "%Y%m%dT%H%M%S")
        except ValueError:
            return value, None, False
        dt = dt.replace(tzinfo=UTC) if utc else dt.replace(tzinfo=_zone(params, local))
        return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), None, False
    return value, None, False


def parse_events(text: str, local: tzinfo = UTC) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in _unfold(text).splitlines():
        line = line.strip()
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            if current.get("uid") and current.get("start"):
                events.append(current)
            current = None
        elif current is not None and ":" in line:
            left, _, value = line.partition(":")
            name, _, params = left.partition(";")
            name = name.upper()
            if name == "UID":
                current["uid"] = value.strip()
            elif name == "SUMMARY":
                current["title"] = value.replace("\\,", ",").replace("\\n", " ").strip() or "(untitled)"
            elif name == "DTSTART":
                start, _, all_day = _when(value.strip(), params, local)
                current["start"] = start
                current["all_day"] = all_day
            elif name == "DTEND":
                end, _, _ = _when(value.strip(), params, local)
                current["end"] = end
    for ev in events:
        if not ev.get("end") and ev.get("start") and not ev.get("all_day"):
            try:
                start = datetime.strptime(ev["start"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
                ev["end"] = (start + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                ev["end"] = None
        elif ev.get("all_day") and not ev.get("end"):
            ev["end"] = ev["start"]
    return events
