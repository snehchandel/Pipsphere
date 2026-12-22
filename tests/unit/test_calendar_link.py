"""Calendars by private link (ADR-077): repeats written out, the address kept secret, clear reasons when it fails."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from service.calendar_sync.ics import expand
from service.calendar_sync.link import CalendarLink, LinkError, clean_url
from service.calendar_sync.sync import CalendarSync

SECRET = "https://calendar.google.com/calendar/ical/pat%40example.com/private-0123abcd/basic.ics"
PARIS = ZoneInfo("Europe/Paris")
START, END = datetime(2026, 3, 16, tzinfo=UTC), datetime(2026, 4, 13, tzinfo=UTC)


def cal(*events: str, name: str = "School") -> str:
    body = "\r\n".join("BEGIN:VEVENT\r\n" + e.strip().replace("\n", "\r\n") + "\r\nEND:VEVENT" for e in events)
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:{name}\r\n{body}\r\nEND:VCALENDAR\r\n"


def starts(text: str, a: datetime = START, b: datetime = END) -> list[str]:
    return [e["start"] for e in expand(text, a, b, PARIS)]


def test_weekly_class_keeps_its_wall_clock_time_and_its_changes() -> None:
    text = cal(
        "UID:class\nSUMMARY:Biology\\, room 4\nDTSTART;TZID=Europe/Paris:20260105T090000\nDTEND;TZID=Europe/Paris:20260105T100000\n"
        "RRULE:FREQ=WEEKLY;BYDAY=MO\nEXDATE;TZID=Europe/Paris:20260323T090000\n"
        "BEGIN:VALARM\nSUMMARY:Alarm\nDURATION:PT5M\nEND:VALARM",
        "UID:class\nSUMMARY:Biology (moved)\nRECURRENCE-ID;TZID=Europe/Paris:20260330T090000\n"
        "DTSTART;TZID=Europe/Paris:20260331T140000\nDTEND;TZID=Europe/Paris:20260331T150000",
        "UID:class\nRECURRENCE-ID;TZID=Europe/Paris:20260406T090000\nDTSTART;TZID=Europe/Paris:20260406T090000\nSTATUS:CANCELLED")
    ev = expand(text, START, END, PARIS)
    # 16 March is winter time (08:00Z); 23 March is left out; the 30th moved to the 31st, summer time; 6 April cancelled
    assert [e["start"] for e in ev] == ["2026-03-16T08:00:00Z", "2026-03-31T12:00:00Z"]
    assert [e["title"] for e in ev] == ["Biology, room 4", "Biology (moved)"]
    assert ev[0]["end"] == "2026-03-16T09:00:00Z" and len({e["uid"] for e in ev}) == 2


def test_until_count_all_day_and_odd_rules() -> None:
    until = cal("UID:a\nDTSTART:20260316T090000Z\nRRULE:FREQ=DAILY;UNTIL=20260318T090000Z")
    assert len(starts(until)) == 3
    assert len(starts(cal("UID:a\nDTSTART;TZID=Europe/Paris:20260316T090000\nRRULE:FREQ=DAILY;UNTIL=20260318"))) == 3
    assert len(starts(cal("UID:b\nDTSTART:20260310T090000Z\nRRULE:FREQ=DAILY;COUNT=8"))) == 2  # 16 and 17 March
    ev = expand(cal("UID:c\nSUMMARY:Holiday\nDTSTART;VALUE=DATE:20200401\nDTEND;VALUE=DATE:20200402\nRRULE:FREQ=YEARLY"), START, END, PARIS)
    assert ev[0]["start"] == "2026-04-01" and ev[0]["end"] == "2026-04-02" and ev[0]["all_day"]
    # a rule nobody can read, or one that would never end, leaves the first occurrence
    assert len(starts(cal("UID:d\nDTSTART:20260316T090000Z\nRRULE:FREQ=WEEKLY;BYDAY=XX"))) == 1
    assert len(starts(cal("UID:e\nDTSTART:20260316T090000Z\nRRULE:FREQ=SECONDLY"))) == 1
    # Outlook's Windows zone names; an event with DURATION; one outside the window
    out = expand(cal("UID:f\nDTSTART;TZID=\"Eastern Standard Time\":20260316T090000\nDURATION:PT1H30M",
                     "UID:g\nDTSTART:20270316T090000Z"), START, END, PARIS)
    assert [(e["start"], e["end"]) for e in out] == [("2026-03-16T13:00:00Z", "2026-03-16T14:30:00Z")]


def test_addresses_people_paste() -> None:
    assert clean_url(" webcal://outlook.example.com/a/calendar.ics ") == "https://outlook.example.com/a/calendar.ics"
    for bad in ("hello there", "http://example.com/a.ics", "file:///c:/x.ics", "https://localhost/a.ics"):
        with pytest.raises(LinkError):
            clean_url(bad)
    with pytest.raises(LinkError, match="Secret address"):
        clean_url("https://calendar.google.com/calendar/u/0/r/settings")


class _Settings:
    pip_use_keyring = False

    def prefs(self) -> dict:  # type: ignore[type-arg]
        return {}


def test_connect_read_and_fail_without_showing_the_address(manager, caplog) -> None:  # type: ignore[no-untyped-def]
    caplog.set_level(logging.INFO)
    today = datetime.now(UTC).strftime("%Y%m%dT120000Z")
    answer = {"status": 200, "text": cal(f"UID:x\nSUMMARY:Parents evening\nDTSTART:{today}\nRRULE:FREQ=WEEKLY")}
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(int(answer["status"]), text=str(answer["text"]))

    sync = CalendarSync(manager.db, _Settings(), manager, link=CalendarLink(httpx.Client(transport=httpx.MockTransport(handler))))
    clock = {"t": 0.0}
    sync._clock = lambda: clock["t"]
    st = sync.connect_link(SECRET)
    acc = st["accounts"][0]
    assert acc["provider"] == "link" and acc["label"] == "School" and acc["export_enabled"] == 0 and not acc["last_error"]
    assert "private-0123abcd" not in str(st)
    assert len(manager.db.query("SELECT 1 FROM external_events")) > 5  # the repeats, each its own row
    with pytest.raises(LinkError, match="already connected"):
        sync.connect_link(SECRET)
    n = len(calls)
    sync.sync_all()                      # 90 s later: not read again yet
    assert len(calls) == n
    sync.sync_all(now=True)              # "Sync now" is
    assert len(calls) == n + 1
    sync.choose(acc["id"], [], True)     # hidden: its events go; writing to a link is never turned on
    assert not manager.db.query("SELECT 1 FROM external_events") and sync.status()["accounts"][0]["export_enabled"] == 0
    sync.choose(acc["id"], ["feed"], False)
    answer["status"] = 404
    clock["t"] = 10_000.0
    assert sync.sync_all()["errors"] == ["link"]
    assert "HTTP 404" in sync.status()["accounts"][0]["last_error"]
    answer.update(status=200, text="<html>Sign in</html>")
    with pytest.raises(LinkError, match="web page"):
        sync.connect_link(SECRET.replace("0123", "9999"))
    assert "private-" not in caplog.text and "private-" not in str(sync.status())
