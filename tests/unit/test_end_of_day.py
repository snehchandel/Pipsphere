"""End of day on PIP: from the user's end-of-day time until their next day starts, PIP shows only what's coming up.

PIP switches by its own clock (CALENDAR_SYNC carries day_end/day_start); the PC decides which date is "today", so
between midnight and the start of the user's day the new date's items still count as coming up."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from service.calendar.agenda import calendar_sync, day_window, logical_today

TZ = ZoneInfo("America/Toronto")


def _task(tid: str, title: str, day: object) -> dict[str, object]:
    return {"id": tid, "title": title, "target_date": str(day), "status": "SCHEDULED", "start_hhmm": "", "steps": []}


def test_day_window_needs_two_different_times() -> None:
    assert day_window("21:00", "06:00") == ("21:00", "06:00")
    assert day_window("02:00", "08:00") == ("02:00", "08:00")  # a night owl
    assert day_window("21:00", "21:00") == ("", "")
    assert day_window("", "06:00") == ("", "")
    assert day_window("9:00", "06:00") == ("", "")


def test_today_follows_the_users_day() -> None:
    late = datetime(2026, 3, 10, 1, 30, tzinfo=TZ)
    assert logical_today(late, "06:00") == late.date() - timedelta(days=1)  # still last night
    assert logical_today(late.replace(hour=6), "06:00") == late.date()  # the new day has begun
    assert logical_today(late, "") == late.date()  # off: midnight is the boundary


def test_sync_carries_the_window_and_the_users_today() -> None:
    now = datetime(2026, 3, 10, 1, 30, tzinfo=TZ)  # Tue 01:30, before a 06:00 start
    mon, tue, wed = now.date() - timedelta(days=1), now.date(), now.date() + timedelta(days=1)
    tasks = [_task("a", "Water the plants", mon), _task("b", "Book the venue", tue), _task("c", "Gym", wed)]
    off = calendar_sync(tasks, [], [], 0, TZ, 1, now=now)
    assert off["day_end"] == off["day_start"] == ""
    assert [i["title"] for i in off["today"]] == ["Book the venue"]
    on = calendar_sync(tasks, [], [], 0, TZ, 1, "21:00", "06:00", now=now)
    assert (on["day_end"], on["day_start"]) == ("21:00", "06:00")
    assert [i["title"] for i in on["today"]] == ["Water the plants"]  # PIP hides it: the day is over
    assert [u["title"] for u in on["upcoming"]] == ["Book the venue", "Gym"]  # Tuesday's items are coming up
    assert on["date_label"] == "Tue, Mar 10"  # the footer still shows the real date
    morning = calendar_sync(tasks, [], [], 0, TZ, 1, "21:00", "06:00", now=now.replace(hour=6, minute=1))
    assert [i["title"] for i in morning["today"]] == ["Book the venue"]
    assert [u["title"] for u in morning["upcoming"]] == ["Gym"]


def test_new_day_resends_the_calendar(manager) -> None:  # type: ignore[no-untyped-def]
    seen: list[str] = []
    manager.subscribe(lambda kind, payload: seen.append(kind))
    manager.tick()
    assert "day_changed" not in seen
    manager._day_key = manager._day_key - timedelta(days=1)  # as if the clock just passed the start of the day
    assert manager.tick() is True
    assert "day_changed" in seen


def test_day_api_saves_and_validates(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient
    from service.config import Settings
    from service.main import create_app
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        assert c.get("/api/v1/device/day").json() == {"enabled": False, "end": "21:00", "start": "06:00"}
        assert c.put("/api/v1/device/day", json={"enabled": True, "end": "21:00", "start": "21:00"}).status_code == 422
        assert c.put("/api/v1/device/day", json={"enabled": True, "end": "25:00", "start": "06:00"}).status_code == 422
        r = c.put("/api/v1/device/day", json={"enabled": True, "end": "22:30", "start": "07:00"})
        assert r.status_code == 200 and r.json() == {"enabled": True, "end": "22:30", "start": "07:00"}
        svc = c.app.state.services  # type: ignore[attr-defined]
        assert svc.manager.day_window == ("22:30", "07:00")
        c.put("/api/v1/device/day", json={"enabled": False, "end": "22:30", "start": "07:00"})
        assert svc.manager.day_window == ("", "")
        assert c.get("/api/v1/device/day").json()["end"] == "22:30"  # remembered for next time
