"""A small iCalendar reader and writer: timed and all-day events, repeating ones (`expand`). Not a full library."""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import rrulestr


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
        try:  # Outlook writes Windows names ("Eastern Standard Time")
            from tzlocal.windows_tz import win_tz

            return ZoneInfo(win_tz[name])
        except (ImportError, KeyError, ZoneInfoNotFoundError, ValueError):
            pass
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

# ---- repeating events ------------------------------------------------------------------------------------------
MAX_EVENTS = 3000                              # per calendar and window
REPEATS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")  # anything faster is not a calendar event

Moment = datetime | date


def _text(value: str) -> str:
    out = re.sub(r"\\[nN]", " ", value)
    return re.sub(r"\\([,;\\])", r"\1", out).strip()


def calendar_name(text: str) -> str:
    m = re.search(r"^X-WR-CALNAME(?:;[^:\n]*)?:(.+)$", _unfold(text), re.M)
    return _text(m.group(1)) if m else ""


def _moment(value: str, params: str, local: tzinfo) -> Moment:
    """A date (all day) or an aware datetime in the zone it was written in - repeats follow that zone's clock."""
    raw = value.strip()
    if len(raw) == 8:
        return datetime.strptime(raw, "%Y%m%d").date()
    dt = datetime.strptime(raw.rstrip("Zz")[:15], "%Y%m%dT%H%M%S")
    return dt.replace(tzinfo=UTC if raw[-1] in "Zz" else _zone(params, local))


def _duration(value: str) -> timedelta:
    m = re.fullmatch(r"\+?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
    w, d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0, 0)
    return timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


def _key(m: Moment) -> str:
    return m.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(m, datetime) else m.isoformat()


def _vevents(text: str, local: tzinfo) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    inner = 0  # inside an alarm, whose SUMMARY and DURATION are not the event's
    for line in _unfold(text).splitlines():
        head, _, value = line.partition(":")
        if '"' in head and head.count('"') % 2:  # a quoted parameter with a colon in it
            m = re.match(r'((?:[^":]|"[^"]*")*):(.*)', line)
            head, value = (m.group(1), m.group(2)) if m else (head, value)
        name, _, params = head.partition(";")
        name = name.strip().upper()
        if name == "BEGIN" and value.strip().upper() == "VEVENT":
            cur, inner = {"exdates": set(), "rdates": []}, 0
        elif cur is None:
            continue
        elif name == "BEGIN":
            inner += 1
        elif name == "END" and inner:
            inner -= 1
        elif name == "END":
            if cur.get("uid") and cur.get("start") is not None:
                out.append(cur)
            cur = None
        elif not inner:
            try:
                if name == "UID":
                    cur["uid"] = value.strip()
                elif name == "SUMMARY":
                    cur["title"] = _text(value)
                elif name == "DTSTART":
                    cur["start"] = _moment(value, params, local)
                elif name == "DTEND":
                    cur["end"] = _moment(value, params, local)
                elif name == "DURATION":
                    cur["duration"] = _duration(value)
                elif name == "RRULE":
                    cur["rrule"] = value.strip()
                elif name == "EXDATE":
                    cur["exdates"] |= {_key(_moment(v, params, local)) for v in value.split(",") if v.strip()}
                elif name == "RDATE" and "PERIOD" not in params.upper():
                    cur["rdates"] += [_moment(v, params, local) for v in value.split(",") if v.strip()]
                elif name == "RECURRENCE-ID":
                    cur["replaces"] = _key(_moment(value, params, local))
                elif name == "STATUS":
                    cur["cancelled"] = value.strip().upper() == "CANCELLED"
            except (ValueError, OverflowError):
                continue  # one unreadable line never loses the calendar
    return out


def _length(ev: dict[str, Any]) -> timedelta:
    start, end = ev["start"], ev.get("end")
    if end is not None and isinstance(end, datetime) == isinstance(start, datetime):
        return max(end - start, timedelta(0))
    if ev.get("duration"):
        return ev["duration"]
    return timedelta(minutes=30) if isinstance(start, datetime) else timedelta(days=1)


def _repeats(ev: dict[str, Any], start: datetime, end: datetime) -> list[Moment]:
    """The event's own start times that can touch the window. A rule nobody can read leaves the first one."""
    first: Moment = ev["start"]
    parts = dict(p.split("=", 1) for p in str(ev.get("rrule") or "").upper().split(";") if "=" in p)
    if parts.get("FREQ") not in REPEATS:
        return [first, *ev["rdates"]]
    timed = isinstance(first, datetime)
    zone = first.tzinfo if isinstance(first, datetime) else None
    # the rule runs on the wall clock (9:00 stays 9:00 across a clock change), so UNTIL moves to it too
    if "UNTIL" in parts:
        until = _moment(parts["UNTIL"], "", zone or UTC)
        if isinstance(until, datetime):
            wall = until.astimezone(zone) if zone else until
            parts["UNTIL"] = wall.strftime("%Y%m%dT%H%M%S")
        else:
            parts["UNTIL"] = until.strftime("%Y%m%dT235959")
    wall0 = first.replace(tzinfo=None) if isinstance(first, datetime) else datetime(first.year, first.month, first.day)
    pad = _length(ev) + timedelta(days=1)
    lo, hi = start.astimezone(zone or UTC).replace(tzinfo=None) - pad, end.astimezone(zone or UTC).replace(tzinfo=None) + pad
    rule = rrulestr(";".join(f"{k}={v}" for k, v in parts.items()), dtstart=wall0)
    walls = rule.between(lo, hi, inc=True)
    if lo <= wall0 <= hi and wall0 not in walls:
        walls.append(wall0)  # DTSTART always counts (RFC 5545 3.8.5.3)
    return [w.replace(tzinfo=zone) if timed else w.date() for w in walls] + ev["rdates"]


def expand(text: str, start: datetime, end: datetime, local: tzinfo = UTC) -> list[dict[str, Any]]:
    """Every event of a calendar that touches [start, end), repeats written out one by one, moved and cancelled
    ones respected. Same shape as `parse_events`; each occurrence has a uid of its own."""
    events = _vevents(text, local)
    moved = {(e["uid"], e["replaces"]) for e in events if e.get("replaces")}
    out: list[dict[str, Any]] = []
    for ev in events:
        if ev.get("cancelled"):
            continue
        try:
            starts = [ev["start"]] if ev.get("replaces") else _repeats(ev, start, end)
        except (ValueError, TypeError, OverflowError):
            starts = [ev["start"]]
        length = _length(ev)
        many = bool(ev.get("rrule") or ev["rdates"] or ev.get("replaces"))
        for s in {_key(x): x for x in starts}.values():
            key = _key(s)
            if not ev.get("replaces") and (key in ev["exdates"] or (ev["uid"], key) in moved):
                continue
            timed = isinstance(s, datetime)
            e = s.astimezone(UTC) + length if isinstance(s, datetime) else s + length
            a = s if isinstance(s, datetime) else datetime(s.year, s.month, s.day, tzinfo=local)
            b = e if isinstance(e, datetime) else datetime(e.year, e.month, e.day, tzinfo=local)
            if a >= end or max(b, a + timedelta(seconds=1)) <= start:
                continue
            out.append({"uid": f"{ev['uid']}@{ev.get('replaces') or key}" if many else ev["uid"],
                        "title": ev.get("title") or "(untitled)", "start": key, "end": _key(e), "all_day": not timed})
    return sorted(out, key=lambda x: x["start"])[:MAX_EVENTS]
