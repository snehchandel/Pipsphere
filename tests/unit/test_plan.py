"""The Plan tab (review/plan.py, ADR-072): one backlog of everything without a day (overdue, parked, recent meeting
items, accepted ones), the added-vs-finished counts, and putting any row on a day. Fictional people and tasks."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from service.access.apps import required_scope
from service.config import Settings
from service.main import create_app
from service.review import plan

TZ = ZoneInfo("America/Toronto")
NOW = datetime(2026, 11, 26, 17, 30, tzinfo=TZ)  # Thursday; the week began Monday 23rd
TODAY = NOW.date()


def _utc(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeMeetings:
    """The two meetings' action items as MeetingService.action_items() gives them, and what convert/reopen do."""

    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items
        self.converted: list[tuple[str, list[dict[str, Any]]]] = []
        self.moved: dict[str, tuple[str, str]] = {}

    def action_items(self) -> list[dict[str, Any]]:
        return self.items

    def convert_actions(self, mid: str, picks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.converted.append((mid, picks))
        return [{"index": picks[0]["index"], "as": "task", "id": "task_new"}]

    def reopen_orphans(self, moved: dict[str, tuple[str, str]] | None = None) -> int:
        self.moved.update(moved or {})
        return 0


def _setup(manager) -> tuple[FakeMeetings, dict[str, str]]:  # type: ignore[no-untyped-def]
    t = manager.tasks
    late = t.create_task("Fix the gate latch", [{"title": "Look", "duration_min": 5}],
                         (TODAY - timedelta(days=3)).isoformat(), "America/Toronto", source="voice", priority=1)
    planned = t.create_task("Plant the bulbs", [{"title": "Dig", "duration_min": 10}],
                            (TODAY + timedelta(days=1)).isoformat(), "America/Toronto", source="manual")
    from_meet = t.create_task("Send the venue list", [{"title": "Send", "duration_min": 5}],
                              (TODAY + timedelta(days=2)).isoformat(), "America/Toronto", source="meeting",
                              source_ref="meet_a")
    rem = t.add_reminder("Return the ladder", _utc(NOW - timedelta(days=2)), "America/Toronto")
    pid = t.park("Look up train times", "Look up train times to the coast")
    monday = datetime(2026, 11, 23, 10, 0, tzinfo=TZ)
    old = datetime(2026, 11, 2, 10, 0, tzinfo=TZ)
    items = [
        {"meeting_id": "meet_a", "meeting": "Fair planning", "index": 0, "task": "Send the venue list", "owner": "Me",
         "mine": True, "status": "task", "ref_id": from_meet, "started_at": _utc(monday)},
        {"meeting_id": "meet_a", "meeting": "Fair planning", "index": 1, "task": "Book the tents", "owner": "Iris",
         "mine": False, "status": "new", "started_at": _utc(monday)},
        {"meeting_id": "meet_a", "meeting": "Fair planning", "index": 2, "task": "Print the flyers", "owner": None,
         "mine": False, "status": "new", "started_at": _utc(monday), "due_date": "2026-11-27"},
        {"meeting_id": "meet_a", "meeting": "Fair planning", "index": 3, "task": "Call the band", "owner": "Me",
         "mine": True, "status": "dismissed", "started_at": _utc(monday)},
        {"meeting_id": "meet_old", "meeting": "Old sync", "index": 0, "task": "Archive the photos", "owner": "Me",
         "mine": True, "status": "new", "started_at": _utc(old)},
    ]
    return FakeMeetings(items), {"late": late, "planned": planned, "from_meet": from_meet, "rem": rem, "parked": pid}


def test_backlog_gathers_overdue_parked_and_this_weeks_meeting_items(manager) -> None:  # type: ignore[no-untyped-def]
    meets, ids = _setup(manager)
    b = plan.backlog(manager, meets, "week", now=NOW)
    by = {x["key"]: x for x in b["items"]}
    assert b["week_start"] == "2026-11-23" and b["next_week"] == "2026-11-30"
    late = by[f"task:{ids['late']}"]
    assert late["state"] == "overdue" and late["important"] and late["source"]["label"] == "Voice"
    assert by[f"reminder:{ids['rem']}"]["state"] == "overdue"
    assert by[f"parked:{ids['parked']}"]["state"] == "parked"
    assert f"task:{ids['planned']}" not in by  # planned and not from a meeting: on the week board, not the backlog
    acc = by[f"task:{ids['from_meet']}"]  # made from this week's meeting: shown as the task, accepted
    assert acc["accepted"] and acc["state"] == "planned" and acc["source"]["meeting_id"] == "meet_a"
    assert by["action:meet_a:1"]["state"] == "to_decide" and not by["action:meet_a:1"]["mine"]  # someone else's
    assert by["action:meet_a:2"]["mine"]  # nobody's counts as the user's
    assert by["action:meet_a:3"]["state"] == "not_for_me"
    assert "action:meet_old:0" not in by  # an older meeting: only with a wider scope
    assert "action:meet_old:0" in {x["key"] for x in plan.backlog(manager, meets, "all", now=NOW)["items"]}
    assert b["counts"]["accepted"] == 1 and b["counts"]["others"] == 1
    assert by["action:meet_a:1"]["created"] == "2026-11-23" and by["action:meet_a:1"]["age_days"] == 3


def test_schedule_puts_each_kind_on_a_day(manager) -> None:  # type: ignore[no-untyped-def]
    meets, ids = _setup(manager)
    fri = TODAY + timedelta(days=1)
    plan.schedule(manager, meets, f"task:{ids['late']}", fri, "10:30")
    t = manager.tasks.get_task(ids["late"])
    assert t["target_date"] == fri.isoformat() and t["start_hhmm"] == "10:30"
    plan.schedule(manager, meets, f"reminder:{ids['rem']}", fri, None)  # keeps its time of day
    r = next(x for x in manager.tasks.reminders() if x["id"] == ids["rem"])
    assert datetime.strptime(r["due_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(TZ).date() == fri
    out = plan.schedule(manager, meets, f"parked:{ids['parked']}", fri, None)  # no AI: the step templates
    assert manager.tasks.get_task(out["id"])["target_date"] == fri.isoformat()
    assert manager.tasks.get_parked(ids["parked"])["status"] == "PROMOTED"
    assert meets.moved[ids["parked"]] == ("task", out["id"])
    plan.schedule(manager, meets, "action:meet_a:1", date(2026, 11, 30), "09:00")
    assert meets.converted == [("meet_a", [{"index": 1, "as": "task", "date": "2026-11-30", "time": "09:00"}])]
    b = plan.backlog(manager, meets, "week", now=NOW)
    assert f"task:{ids['late']}" not in {x["key"] for x in b["items"]}  # planned now: off the backlog


def test_burn_counts_what_came_in_and_what_got_done(manager) -> None:  # type: ignore[no-untyped-def]
    meets, ids = _setup(manager)
    manager.tasks.update_task(ids["planned"], status="COMPLETED")
    manager.tasks.update_reminder(ids["rem"], done=True)
    st = plan.burn(manager, meets, 14, now=datetime.now(TZ))
    today = st["days"][-1]
    # created today: 2 tasks (the meeting's task is counted with its meeting) + the reminder + the parked note
    assert today["added"] >= 4 and today["finished"] == 2
    assert st["week"]["finished"] >= 2 and st["open"] >= 1
    manager.tasks.update_task(ids["planned"], status="SCHEDULED")  # reopened: no longer finished
    assert plan.burn(manager, meets, 14)["days"][-1]["finished"] == 1


def test_plan_routes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    app = create_app(Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                              pip_prefs_path=str(tmp_path / "prefs.json")))
    with TestClient(app) as c:
        m = app.state.services.manager
        tid = m.tasks.create_task("Wash the car", [{"title": "Soap", "duration_min": 10}],
                                  (datetime.now(TZ).date() - timedelta(days=2)).isoformat(), "America/Toronto")
        b = c.get("/api/v1/plan/backlog").json()
        assert any(x["key"] == f"task:{tid}" and x["state"] == "overdue" for x in b["items"])
        day = (datetime.now(m.tz).date() + timedelta(days=1)).isoformat()
        assert c.post("/api/v1/plan/schedule", json={"key": f"task:{tid}", "date": day, "time": "08:15"}).status_code == 200
        assert m.tasks.get_task(tid)["start_hhmm"] == "08:15"
        assert c.post("/api/v1/plan/schedule", json={"key": "task:nope", "date": day}).status_code == 404
        assert c.post("/api/v1/plan/schedule", json={"key": f"task:{tid}", "date": day, "time": "25:00"}).status_code == 422
        assert len(c.get("/api/v1/plan/burn").json()["days"]) == 14
    assert required_scope("GET", "/api/v1/plan/backlog") is None  # closed to connected apps' keys
