"""The Upcoming view's feed: day groups with a bucket (today / tomorrow / this week / later), overdue work first with
its note and importance, meeting action items still to decide, tags, and the host's clock for the "next up" meter."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from service.calendar.agenda import upcoming_bucket, upcoming_feed
from service.config import Settings
from service.main import create_app


def _client(tmp_path: Path) -> TestClient:
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    return TestClient(create_app(s))


def test_buckets_end_this_week_on_sunday() -> None:
    mon = date(2026, 12, 7)
    assert upcoming_bucket(mon - timedelta(days=1), mon) == "overdue"
    assert upcoming_bucket(mon, mon) == "today"
    assert upcoming_bucket(mon + timedelta(days=1), mon) == "tomorrow"
    assert upcoming_bucket(date(2026, 12, 9), mon) == "week"  # Wednesday
    assert upcoming_bucket(date(2026, 12, 13), mon) == "week"  # Sunday
    assert upcoming_bucket(date(2026, 12, 14), mon) == "later"  # next Monday
    sat = date(2026, 12, 12)
    assert upcoming_bucket(date(2026, 12, 13), sat) == "tomorrow"
    assert upcoming_bucket(date(2026, 12, 14), sat) == "later"  # nothing left of "this week" after Sunday


def test_feed_groups_carry_buckets_and_overdue_items_keep_note_and_importance(manager) -> None:  # type: ignore[no-untyped-def]
    mon = date(2026, 12, 7)
    late = manager.tasks.create_task("Renew the bike lock", [{"title": "Order it", "duration_min": 10}],
                                     "2026-12-03", "America/Toronto", start_hhmm="09:00")
    early = manager.tasks.create_task("Post the parcel", [{"title": "Tape it", "duration_min": 10}],
                                      "2026-12-01", "America/Toronto")
    manager.tasks.update_task(late, note="The blue one", priority=2)
    feed = upcoming_feed(manager.tasks.list_tasks(), [], [], mon, manager.tz, days=10)
    assert feed[0]["bucket"] == "overdue" and [i["id"] for i in feed[0]["items"]] == [early, late]  # oldest first
    lock = feed[0]["items"][1]
    assert lock["note"] == "The blue one" and lock["priority"] == 2 and lock["date"] == "2026-12-03"
    assert [g["bucket"] for g in feed[1:]] == ["today", "tomorrow"] + ["week"] * 5 + ["later"] * 3


def test_upcoming_route_has_clock_tags_notes_and_meeting_items(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        tz = svcs.manager.tz
        today = datetime.now(tz).date()
        soon = (today + timedelta(days=2)).isoformat()
        r = c.post("/api/v1/tasks", json={"title": "Sketch the garden shed", "target_date": soon,
                                          "note": "Measure the corner first", "tags": ["Garden"]})
        assert r.status_code in (200, 201), r.text
        tid = r.json()["id"]
        rid = c.post("/api/v1/reminders", json={
            "title": "Call the plumber", "due_local": f"{(today + timedelta(days=1)).isoformat()}T10:00:00",
            "note": "Ask about Thursday"}).json()["id"]
        mid = svcs.meetings.repo.create("Garden club", datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        "America/Toronto", "", status="READY")
        svcs.meetings._save_summary(mid, {"title": "Garden club", "summary": "Seeds.", "decisions": [],
                                          "topics": [], "action_items": [
                                              {"task": "Order the seed packets", "owner": None, "due": "soon",
                                               "due_user": True, "due_date": soon}]}, "local/test")
        body = c.get("/api/v1/agenda/upcoming?days=14").json()
    assert re.fullmatch(r"\d\d:\d\d", body["now"]) and body["today"] == today.isoformat()
    assert all(g["bucket"] in ("overdue", "today", "tomorrow", "week", "later") for g in body["groups"])
    items = {i["id"]: i | {"day": g["date"]} for g in body["groups"] for i in g["items"]}
    assert items[tid]["note"] == "Measure the corner first" and [t["name"] for t in items[tid]["tags"]] == ["Garden"]
    assert items[rid]["note"] == "Ask about Thursday" and items[rid]["tags"] == []
    seeds = next(i for i in items.values() if i["kind"] == 3)
    assert seeds["title"] == "Order the seed packets" and seeds["meeting_id"] == mid and seeds["day"] == soon
