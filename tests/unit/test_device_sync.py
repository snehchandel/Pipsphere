"""PIP catches up with the app (ADR-057, docs/device_sync.md): the same day lists (synced events, meeting items to
decide), important tasks, done counts, reminder notes under the toast, Restart on the Paused screen (KEY 2x) and
"read my day" from the calendar page (BOOT hold)."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from service.alarms.nudges import NudgeScheduler
from service.calendar.agenda import calendar_sync
from service.config import Settings
from service.device.link import DeviceLink
from service.main import create_app
from service.protocol import BtnEvent, Frame, FrameType

TZ = ZoneInfo("America/Toronto")
KEY, BOOT = 0, 1
SHORT, DOUBLE, HOLD_START, HOLD_END, RESCUE = 1, 2, 3, 4, 5


def _task(tid: str, title: str, day: object, hhmm: str = "", priority: int = 0, status: str = "SCHEDULED") -> dict[str, Any]:
    return {"id": tid, "title": title, "target_date": str(day), "status": status, "start_hhmm": hhmm,
            "priority": priority, "steps": []}


def test_sync_lists_events_and_meeting_items_like_the_app() -> None:
    now = datetime(2026, 3, 10, 9, 0, tzinfo=TZ)
    today, tomorrow = now.date(), now.date() + timedelta(days=1)
    tasks = [_task("t1", "Book the venue", today, "11:00")]
    events = [{"id": "ev1", "title": "Design review", "start_utc": "2026-03-10T14:00:00Z",
               "end_utc": "2026-03-10T15:00:00Z", "provider": "google"},
              {"id": "ev2", "title": "Offsite", "start_utc": "2026-03-11", "all_day": True, "provider": "outlook"}]
    extra = {today.isoformat(): [{"id": "m1:0", "title": "Send the deck to Sam", "hhmm": "", "kind": 3,
                                  "done": False, "active": False}],
             tomorrow.isoformat(): [{"id": "m1:1", "title": "Check the budget", "hhmm": "09:30", "kind": 3,
                                     "done": False, "active": False}]}
    sync = calendar_sync(tasks, [], [], 0, TZ, 3, now=now, events=events, extra=extra)
    # timed first, then the rest, as on the app's lists (14:00 UTC = 10:00 in Toronto after the DST change)
    assert [(i["hhmm"], i["title"], i["kind"]) for i in sync["today"]] == [
        ("10:00", "Design review", 4), ("11:00", "Book the venue", 0), ("", "Send the deck to Sam", 3)]
    assert [(u["title"], u["kind"]) for u in sync["upcoming"]] == [("Check the budget", 3), ("Offsite", 4)]
    assert sync["tomorrow_count"] == 2
    # older callers (no events, no meeting items) still work
    assert [i["title"] for i in calendar_sync(tasks, [], [], 0, TZ, 3, now=now)["today"]] == ["Book the venue"]


def test_sync_marks_important_tasks_and_counts_the_whole_day() -> None:
    now = datetime(2026, 3, 10, 9, 0, tzinfo=TZ)
    day = now.date()
    tasks = [_task(f"t{i}", f"Task {i}", day, f"1{i}:00", priority=2 if i == 3 else 0,
                   status="COMPLETED" if i < 3 else "SCHEDULED") for i in range(10)]
    rem_due = datetime(2026, 3, 10, 20, 0, tzinfo=TZ).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    reminders = [{"id": "r1", "title": "Bring the cable", "due_utc": rem_due, "done": 1}]
    sync = calendar_sync(tasks, reminders, [], 0, TZ, 1, now=now)
    assert len(sync["today"]) == 8  # PIP's rows are capped...
    assert (sync["today_done"], sync["today_total"]) == (4, 11)  # ...the done meter counts the whole day
    imp = [i["title"] for i in sync["today"] if i.get("imp")]
    assert imp == ["Task 3"]
    assert all("imp" not in i for i in sync["today"] if i["title"] != "Task 3")  # only when set: keeps it small
    assert len(json.dumps(sync, separators=(",", ":")).encode()) < 4096  # one frame


def test_snapshot_carries_important_and_toast_detail(manager) -> None:  # type: ignore[no-untyped-def]
    today = datetime.now(manager.tz).date().isoformat()
    tid = manager.tasks.create_task("Pay the invoice", [{"title": "Open the bank site", "duration_min": 5,
                                                         "is_starter": True}], today, "America/Toronto", priority=1)
    manager.activate_task(tid)
    snap = manager.snapshot()
    assert snap["important"] is True and snap["toast_detail"] == ""
    manager.tasks.update_task(tid, priority=0)
    assert manager.snapshot()["important"] is False
    manager.set_ack("Reminder: Dentist", "Bring the   insurance card\nand the form")
    snap = manager.snapshot()
    assert snap["toast"] == "Reminder: Dentist"
    assert snap["toast_detail"] == "Bring the insurance card and the form"  # one line, spaces tidied
    manager.set_ack("Parked for later")
    assert manager.snapshot()["toast_detail"] == ""  # a new toast never inherits the old note
    manager.set_ack("x", "y" * 200)
    assert len(manager.snapshot()["toast_detail"]) == 60
    assert len(json.dumps(manager.snapshot(), separators=(",", ":")).encode()) <= 2048


def test_reminder_note_is_shown_and_read(manager) -> None:  # type: ignore[no-untyped-def]
    now = datetime(2026, 11, 25, 17, 0, tzinfo=UTC)
    rid = manager.tasks.add_reminder("Dentist", "2026-11-25T17:00:00Z", "America/Toronto")
    manager.tasks.update_reminder(rid, note="Bring the insurance card.")
    said = NudgeScheduler(manager).check(now + timedelta(seconds=5))
    assert said == ["Reminder: Dentist. Bring the insurance card."]
    snap = manager.snapshot()
    assert (snap["toast"], snap["toast_detail"]) == ("Reminder: Dentist", "Bring the insurance card.")


def _focus(manager, minutes: int = 10) -> str:  # type: ignore[no-untyped-def]
    today = datetime.now(manager.tz).date().isoformat()
    tid = manager.tasks.create_task("Write the intro", [{"title": "Draft two lines", "duration_min": minutes,
                                                         "is_starter": True}], today, "America/Toronto")
    manager.activate_task(tid)
    return tid


def test_key_double_on_paused_restarts_the_step(manager) -> None:  # type: ignore[no-untyped-def]
    _focus(manager, 10)
    manager.timer_start()
    manager._clock["t"] += 125  # two minutes in
    manager.timer_pause()
    assert manager.ui_state() == "PAUSED" and manager.timer.remaining_ms == 10 * 60_000 - 125_000
    assert manager.apply_button(KEY, DOUBLE) == "restart"
    assert manager.timer.remaining_ms == manager.timer.total_ms == 10 * 60_000
    assert manager.ui_state() == "IDLE_READY" and manager.page == "FOCUS"  # waits on the start screen, as on PIP
    step = manager.active_step()
    assert step and step["remaining_sec"] == 600
    # anywhere else KEY 2x still flips to the calendar
    assert manager.apply_button(KEY, DOUBLE) == "page_toggle" and manager.page == "AGENDA"
    assert manager.apply_button(KEY, DOUBLE) == "page_toggle" and manager.page == "FOCUS"
    manager.timer_start()
    assert manager.apply_button(KEY, DOUBLE) == "page_toggle"  # running: the calendar, as before


def test_offline_restart_reconciles(manager) -> None:  # type: ignore[no-untyped-def]
    _focus(manager, 10)
    manager.timer_start()
    manager._clock["t"] += 200
    manager.timer_pause()
    step = manager.active_step()
    assert step
    # PIP restarted the step while the PC was away: logged as a timer delta with the full time
    manager.apply_offline_events([{"kind": "TIMER_DELTA", "ref_id": step["id"], "remaining_ms": 600_000,
                                   "boot_id": 7, "seq": 1, "ts_epoch": 1}])
    assert manager.timer.remaining_ms == 600_000 and manager.ui_state() == "IDLE_READY"


def test_boot_hold_on_calendar_reads_the_day(manager) -> None:  # type: ignore[no-untyped-def]
    _focus(manager, 10)
    manager.timer_start()
    manager.page = "AGENDA"
    left = manager.timer.remaining_ms
    assert manager.apply_button(BOOT, RESCUE) == "read_day"
    assert manager.timer.remaining_ms >= left - 1000  # no split on the calendar page
    manager.page = "FOCUS"
    assert manager.apply_button(BOOT, RESCUE) == "split"  # the focus page keeps the rescue split


def test_link_runs_read_day_hook_once_per_event(manager) -> None:  # type: ignore[no-untyped-def]
    link = DeviceLink(manager, None, None, lambda k, p: None)  # type: ignore[arg-type]
    link.send = lambda ftype, payload=b"", ack=False: True  # type: ignore[method-assign]
    calls: list[int] = []
    link.on_read_day = lambda: calls.append(1)
    manager.page = "AGENDA"
    ev = Frame(FrameType.BTN_EVENT, 0, 5, BtnEvent(1, BOOT, RESCUE, 0, 1234).pack())
    link._dispatch(ev)
    link._dispatch(ev)  # a retransmit is ignored
    assert calls == [1]


def test_link_sends_events_and_meeting_items(manager) -> None:  # type: ignore[no-untyped-def]
    link = DeviceLink(manager, None, None, lambda k, p: None)  # type: ignore[arg-type]
    today = datetime.now(manager.tz).date()
    seen: list[tuple[object, int]] = []

    def sources(start, days):  # type: ignore[no-untyped-def]
        seen.append((start, days))
        return [], {today.isoformat(): [{"id": "m:0", "title": "Call the printer", "hhmm": "", "kind": 3,
                                         "done": False, "active": False}]}

    link.agenda_sources = sources
    payload = link.calendar_payload()
    assert [(i["title"], i["kind"]) for i in payload["today"]] == [("Call the printer", 3)]
    assert seen and seen[0][0] <= today and seen[0][1] >= 8  # covers today and the coming week

    def broken(start, days):  # type: ignore[no-untyped-def]
        raise RuntimeError("calendar account offline")

    link.agenda_sources = broken
    assert link.calendar_payload()["today"] == []  # the agenda still goes out


def test_services_wire_the_device_hooks(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        today = datetime.now(svcs.manager.tz).date()
        meeting = {"id": "mt1", "title": "Weekly sync", "archived": False, "summary": {"action_items": [
            {"task": "Send the notes", "due_date": today.isoformat(), "mine": True},
            {"task": "Someone else's", "due_date": today.isoformat(), "owner": "Sam"}]}}
        monkeypatch.setattr(svcs.meetings.repo, "all_with_summaries", lambda: [meeting])
        monkeypatch.setattr(svcs.calendar, "events_for", lambda start, days: [
            {"id": "ev1", "title": "Standup", "start_utc": today.isoformat(), "all_day": True, "provider": "google"}])
        titles = {(i["title"], i["kind"]) for i in svcs.link.calendar_payload()["today"]}
        assert titles == {("Send the notes", 3), ("Standup", 4)}  # other people's items stay off, as on the app
        started: list[str] = []
        stopped: list[int] = []
        monkeypatch.setattr(svcs.daily, "start_threadsafe", lambda source="voice": started.append(source))
        monkeypatch.setattr(svcs.daily, "stop", lambda: stopped.append(1))
        svcs.link.on_read_day()
        assert started == ["pip"] and stopped == []
        monkeypatch.setattr(type(svcs.daily), "running", property(lambda self: True))
        svcs.link.on_read_day()  # held again while it is being read: stop
        assert stopped == [1]
