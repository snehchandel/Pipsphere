"""Review rituals (review/): focus progress without streaks, the end-of-day shutdown, the weekly review and the
"stuck?" moves (2-minute starter, park a distraction, when-and-where cue), plus the routes over the API."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from service.access.apps import required_scope
from service.config import Settings
from service.main import create_app
from service.review import rituals, unstick
from service.review.stats import focus_stats, kind_words

TZ = ZoneInfo("America/Toronto")
NOW = datetime(2026, 11, 26, 17, 30, tzinfo=TZ)  # Thursday evening
TODAY = NOW.date()
SHAME = ("streak", "missed", "broke", "failed", "behind", "should have", "lost")


def _utc(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _finish(manager, sid: str, when: datetime) -> None:  # type: ignore[no-untyped-def]
    with manager.db.tx() as c:
        c.execute("UPDATE steps SET status='COMPLETED', completed_at=? WHERE id=?", (_utc(when), sid))


def test_kind_words_never_shame() -> None:
    for days in range(8):
        for today in (0, 3):
            words = kind_words(days, today).lower()
            assert words and not any(s in words for s in SHAME), words
    assert "4 of the last 7 days" in kind_words(4, 0)
    assert "2-minute" in kind_words(0, 0)  # a quiet week offers a way back in, not a verdict


def test_focus_stats_counts_days_and_finished_tasks(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.tasks.create_task("Write the newsletter", [{"title": "Outline", "duration_min": 10},
                                                             {"title": "Draft", "duration_min": 25}],
                                    TODAY.isoformat(), "America/Toronto")
    other = manager.tasks.create_task("Tidy the shelf", [{"title": "Books", "duration_min": 5}],
                                      TODAY.isoformat(), "America/Toronto")
    a, b = (s["id"] for s in manager.tasks.steps(tid))
    _finish(manager, a, NOW - timedelta(days=3, hours=1))
    _finish(manager, b, NOW - timedelta(minutes=5))
    manager.tasks.update_task(tid, status="COMPLETED")
    _finish(manager, manager.tasks.steps(other)[0]["id"], NOW - timedelta(days=10))  # outside this week
    # a step finished at 23:30 local is that local day even though it is already tomorrow in UTC
    late = manager.tasks.create_task("Late one", [{"title": "Night step", "duration_min": 3}],
                                     TODAY.isoformat(), "America/Toronto")
    _finish(manager, manager.tasks.steps(late)[0]["id"], datetime(2026, 11, 24, 23, 30, tzinfo=TZ))

    st = focus_stats(manager.db, TZ, TODAY, 14)
    assert len(st["days"]) == 14 and st["days"][-1]["date"] == TODAY.isoformat()
    assert st["today"] == {"date": TODAY.isoformat(), "steps": 1, "minutes": 25}
    by_day = {d["date"]: d for d in st["days"]}
    assert by_day["2026-11-24"]["steps"] == 1  # local day, not the UTC one
    assert by_day[(TODAY - timedelta(days=10)).isoformat()]["steps"] == 1
    assert st["week"] == {"steps": 3, "minutes": 38, "active_days": 3, "tasks_done": 1}
    assert [t["title"] for t in st["finished"]] == ["Write the newsletter"]
    assert st["best_day"]["steps"] == 1
    assert "3 of the last 7 days" in st["words"]


def test_shutdown_carries_over_and_sets_tomorrows_first_thing(manager) -> None:  # type: ignore[no-untyped-def]
    today, tomorrow = TODAY.isoformat(), (TODAY + timedelta(days=1)).isoformat()
    done = manager.tasks.create_task("Send the invoice", [{"title": "Send", "duration_min": 5}], today, "America/Toronto")
    manager.tasks.update_task(done, status="COMPLETED")
    open_t = manager.tasks.create_task("Fix the bike light", [{"title": "Find the battery", "duration_min": 5}],
                                       today, "America/Toronto", start_hhmm="15:00")
    late = manager.tasks.create_task("Return the library book", [{"title": "Bag it", "duration_min": 2}],
                                     (TODAY - timedelta(days=2)).isoformat(), "America/Toronto")
    weekly = manager.tasks.create_task("Water the plants", [{"title": "Water", "duration_min": 5}],
                                       (TODAY - timedelta(days=7)).isoformat(), "America/Toronto")
    manager.tasks.update_task(weekly, rrule_days="MO,TU,WE,TH,FR,SA,SU")
    rid = manager.tasks.add_reminder("Call the garage", _utc(NOW.replace(hour=16, minute=0)), "America/Toronto")
    repo = rituals.RitualRepo(manager.db)

    f = rituals.shutdown_facts(manager, repo, [], now=NOW)
    assert f["date"] == today and f["tomorrow"] == tomorrow
    assert [i["title"] for i in f["done"]] == ["Send the invoice"]
    titles = [i["title"] for i in f["open"]]
    assert titles[0] == "Return the library book" and f["open"][0]["overdue"]  # overdue first
    assert {"Fix the bike light", "Call the garage", "Water the plants"} <= set(titles)
    assert f["record"] is None and f["previous"] is None

    out = rituals.close_day(manager, repo, left_off="Halfway through the battery hunt", carry_over=True,
                            first_title="Write the intro", first_hhmm="09:00", first_where="my desk", now=NOW)
    assert set(out["moved"]) == {"Fix the bike light", "Return the library book", "Call the garage"}
    assert manager.tasks.get_task(open_t)["target_date"] == tomorrow
    assert manager.tasks.get_task(late)["target_date"] == tomorrow
    assert manager.tasks.get_task(weekly)["target_date"] != tomorrow  # repeating tasks come back by themselves
    r = next(x for x in manager.tasks.reminders() if x["id"] == rid)
    assert datetime.strptime(r["due_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(TZ) == \
        NOW.replace(hour=16, minute=0) + timedelta(days=1)
    first = manager.tasks.get_task(out["first"]["id"])
    assert first["target_date"] == tomorrow and first["start_hhmm"] == "09:00"
    assert first["if_then_cue"] == "When it's 09:00 at my desk, I'll start: Write the intro"
    assert manager.ack["text"] == "Shutdown complete"

    again = rituals.shutdown_facts(manager, repo, [], now=NOW)
    assert again["record"]["left_off"] == "Halfway through the battery hunt"
    assert any(i["title"] == "Write the intro" for i in again["tomorrow_items"])
    nxt = rituals.shutdown_facts(manager, repo, [], now=NOW + timedelta(days=1))
    assert nxt["previous"]["first"]["title"] == "Write the intro" and nxt["record"] is None


def test_shutdown_can_pick_an_existing_task_and_pauses_the_timer(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.tasks.create_task("Plan the garden", [{"title": "Measure", "duration_min": 10}],
                                    TODAY.isoformat(), "America/Toronto")
    manager.activate_task(tid)
    manager.timer_start()
    out = rituals.close_day(manager, rituals.RitualRepo(manager.db), first_task_id=tid, now=NOW)
    t = manager.tasks.get_task(tid)
    assert t["target_date"] == (TODAY + timedelta(days=1)).isoformat() and t["start_hhmm"] is None
    assert t["if_then_cue"] == "First thing, I'll start: Plan the garden"
    assert out["first"]["new"] is False and manager.timer.state != "RUNNING"


def test_weekly_review_facts_and_intentions(manager) -> None:  # type: ignore[no-untyped-def]
    repo = rituals.RitualRepo(manager.db)
    manager.tasks.park("Learn to juggle", "Learn to juggle someday")
    manager.tasks.create_task("Book the dentist", [{"title": "Call", "duration_min": 5}],
                              (TODAY + timedelta(days=2)).isoformat(), "America/Toronto", start_hhmm="10:00")
    actions = [{"meeting_id": "m1", "meeting": "Planning", "index": 0, "task": "Send the slides", "mine": True,
                "owner": "Robin", "status": "new"},
               {"meeting_id": "m1", "meeting": "Planning", "index": 1, "task": "Book a room", "mine": False,
                "owner": "Sam", "status": "new"},
               {"meeting_id": "m1", "meeting": "Planning", "index": 2, "task": "Order cake", "mine": True,
                "owner": "Robin", "status": "task"}]
    f = rituals.weekly_facts(manager, repo, actions, now=NOW)
    assert f["week_start"] == "2026-11-23"  # Monday
    assert [p["title"] for p in f["parked"]] == ["Learn to juggle"] and not f["parked"][0]["has_steps"]
    assert f["meeting_items_total"] == 1 and f["meeting_items"][0]["task"] == "Send the slides"
    assert len(f["upcoming"]) == 7
    assert f["upcoming"][1]["items"][0]["title"] == "Book the dentist"
    assert f["stats"]["week"]["steps"] == 0 and f["record"] is None

    rec = rituals.save_week(manager, repo, ["Finish the draft", " ", "Walk daily", "Call home", "Fourth"],
                            "A calm week", now=NOW)
    assert rec["intentions"] == ["Finish the draft", "Walk daily", "Call home"]  # blanks dropped, three at most
    nxt = rituals.weekly_facts(manager, repo, [], now=NOW + timedelta(days=7))
    assert nxt["last_week"]["intentions"][0] == "Finish the draft" and nxt["record"] is None


def test_two_minute_starter_takes_the_timer_and_keeps_the_step(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.tasks.create_task("Write the report", [{"title": "Draft the summary", "duration_min": 10},
                                                         {"title": "Check numbers", "duration_min": 5}],
                                    TODAY.isoformat(), "America/Toronto")
    manager.activate_task(tid)
    manager.timer_start()
    manager._clock["t"] += 30
    first = manager.active_step()["id"]
    new = unstick.add_starter(manager)
    assert new is not None and new["title"] == "Just start: Draft the summary" and new["is_starter"] == 1
    assert manager.active_step()["id"] == new["id"] and manager.timer.state == "RUNNING"
    assert manager.timer.remaining_ms == 120_000
    steps = manager.tasks.steps(tid)
    assert [s["id"] for s in steps][:2] == [new["id"], first]  # the starter in front, the real step right after
    kept = manager.tasks.get_step(first)
    assert kept["status"] == "PENDING" and kept["remaining_sec"] == 570  # its time left, nothing lost
    # a step that is not in focus gets a starter too, without touching the timer
    other = steps[2]["id"]
    s2 = unstick.add_starter(manager, other, run=False)
    assert s2 is not None and manager.active_step()["id"] == new["id"]
    assert unstick.add_starter(manager, "step_missing") is None


def test_capture_and_cue(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.tasks.create_task("Read the chapter", [{"title": "Open the book", "duration_min": 2}],
                                    TODAY.isoformat(), "America/Toronto")
    pid = unstick.capture(manager, "  look up   flights to Lisbon ")
    assert manager.tasks.get_parked(pid)["title"] == "look up flights to Lisbon"
    assert unstick.set_cue(manager, tid, "When I sit down after lunch, I'll open the book")
    assert manager.tasks.get_task(tid)["if_then_cue"].startswith("When I sit down")
    assert not unstick.set_cue(manager, "task_missing", "x")


def test_review_routes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_prefs_path=str(tmp_path / "prefs.json"))
    with TestClient(create_app(s)) as c:
        api = "/api/v1/review"
        st = c.get(f"{api}/stats").json()
        assert len(st["days"]) == 14 and st["week"]["steps"] == 0
        assert c.post(f"{api}/unstick/starter").status_code == 409  # nothing in focus
        today = st["today"]["date"]
        t = c.post("/api/v1/tasks", json={"title": "Sort the receipts", "target_date": today,
                                          "steps": [{"title": "Open the folder", "duration_min": 5}]}).json()
        c.post(f"/api/v1/tasks/{t['id']}/activate")
        r = c.post(f"{api}/unstick/starter", json={"run": False})
        assert r.status_code == 200 and r.json()["step"]["duration_min"] == 2
        assert c.post(f"{api}/unstick/capture", json={"text": "buy stamps"}).status_code == 200
        assert c.post(f"{api}/unstick/capture", json={"text": "   "}).status_code == 422
        assert c.post(f"{api}/unstick/cue", json={"task_id": t["id"], "cue": "After coffee, at the desk"}).json()["ok"]
        f = c.get(f"{api}/shutdown").json()
        assert any(i["title"] == "Sort the receipts" for i in f["open"])
        out = c.post(f"{api}/shutdown", json={"left_off": "Receipts half sorted", "first_title": "Scan receipts",
                                              "first_hhmm": "09:30"}).json()
        assert out["first"]["hhmm"] == "09:30" and out["record"]["left_off"] == "Receipts half sorted"
        assert c.post(f"{api}/shutdown", json={"first_hhmm": "9:30"}).status_code == 422
        w = c.get(f"{api}/weekly").json()
        assert [p["title"] for p in w["parked"]] == ["buy stamps"]
        assert c.post(f"{api}/weekly", json={"intentions": ["Ship the draft"], "note": ""}).json()["intentions"] == \
            ["Ship the draft"]
        h = c.get(f"{api}/history").json()
        assert len(h["shutdown"]) == 1 and len(h["weekly"]) == 1
    # reflections stay private: connected apps' keys can't read them
    assert required_scope("GET", "/api/v1/review/stats") is None
    assert required_scope("POST", "/api/v1/review/shutdown") is None
