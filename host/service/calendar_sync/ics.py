"""A small iCalendar reader and writer. Enough for timed and all-day events, not a full calendar library."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any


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


def _when(value: str, params: str) -> tuple[str, str | None, bool]:
    """Return (start_utc, end_utc or None, all_day). DATE values stay as YYYY-MM-DD."""
    if "VALUE=DATE" in params and "DATE-TIME" not in params:
        day = value[:8]
        iso = f"{day[:4]}-{day[4:6]}-{day[6:8]}"
        return iso, None, True
    raw = value.replace("Z", "")
    if len(raw) >= 15:
        iso = f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}T{raw[9:11]}:{raw[11:13]}:{raw[13:15]}Z"
        return iso, None, False
    return value, None, False


def parse_events(text: str) -> list[dict[str, Any]]:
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
                start, _, all_day = _when(value.strip(), params.upper())
                current["start"] = start
                current["all_day"] = all_day
            elif name == "DTEND":
                end, _, _ = _when(value.strip(), params.upper())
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
