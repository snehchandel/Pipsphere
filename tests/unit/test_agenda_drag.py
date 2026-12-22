"""Today page drag and drop: items move between Today and Tomorrow and onto Parked tangents."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.planner.schema import PlannerOutputV1

TZ = ZoneInfo("America/Toronto")


def _client(tmp_path: Path) -> TestClient:
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    return TestClient(create_app(s))


def _plan(title: str) -> PlannerOutputV1:
    return PlannerOutputV1.model_validate({"intent": "CREATE_TASK", "active_task": {"title": title, "steps": [
        {"title": "Open the grade book", "duration_min": 2, "is_starter": True},
        {"title": "Pull the reading scores", "duration_min": 10}, {"title": "Email them to Priya", "duration_min": 5}]}})


def test_drag_items_between_today_tomorrow_and_parked(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        m = c.app.state.services.manager  # type: ignore[attr-defined]
        today = datetime.now(TZ).date()
        tomorrow = (today + timedelta(days=1)).isoformat()
        tid = m.commit_plan(_plan("Send reading scores to Priya"), "naep")["task_id"]
        m.complete_step()  # the starter is done, 1 step in progress
        m.start_next_step()
        # the task in progress -> Tomorrow: set down (not active), steps kept
        assert c.post("/api/v1/agenda/move", json={"kind": "task", "id": tid, "date": tomorrow}).status_code == 200
        st = c.get("/api/v1/state").json()
        assert st["active_task"] is None and st["timer"]["state"] == "STOPPED"
        t = m.tasks.get_task(tid)
        assert t["target_date"] == tomorrow and t["status"] == "SCHEDULED" and t["steps"][0]["status"] == "COMPLETED"
        # a reminder keeps its time of day on the new date
        due = datetime.combine(today, datetime.min.time(), tzinfo=TZ).replace(hour=15, minute=30)
        rid = m.tasks.add_reminder("Call the dentist", due.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), TZ.key)
        assert c.post("/api/v1/agenda/move", json={"kind": "reminder", "id": rid, "date": tomorrow}).status_code == 200
        r = m.tasks.reminders()[0]
        moved = datetime.strptime(r["due_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(TZ)
        assert (moved.date().isoformat(), moved.strftime("%H:%M")) == (tomorrow, "15:30")
        # a one-time alarm too; a weekly one can't move to a single day
        a = c.post("/api/v1/alarms", json={"title": "Gym", "local_hhmm": "06:00", "fire_date": tomorrow}).json()
        assert c.post("/api/v1/agenda/move", json={"kind": "alarm", "id": a["id"], "date": today.isoformat()}).status_code == 200
        assert m.alarms.get(a["id"])["fire_utc"].startswith(today.isoformat())
        w = c.post("/api/v1/alarms", json={"title": "Weekday", "local_hhmm": "07:00", "schedule_kind": "RECURRING",
                                           "rrule_days": "MO,TU"}).json()
        assert c.post("/api/v1/agenda/move", json={"kind": "alarm", "id": w["id"], "date": tomorrow}).status_code == 409
        # onto Parked tangents: the task keeps its steps (Resume), a reminder becomes a note
        assert c.post("/api/v1/agenda/park", json={"kind": "task", "id": tid}).status_code == 200
        assert c.post("/api/v1/agenda/park", json={"kind": "reminder", "id": rid}).status_code == 200
        parked = {p["title"]: p for p in c.get("/api/v1/state").json()["parked"]}
        assert parked["Send reading scores to Priya"]["task_id"] == tid and "Call the dentist" in parked
        assert m.tasks.reminders() == []
        # ...and back onto Today: the parked task resumes with its steps
        r = c.post(f"/api/v1/parked/{parked['Send reading scores to Priya']['id']}/promote").json()
        assert r == {"task_id": tid, "resumed": True, "title": "Send reading scores to Priya"}
        assert m.ack is not None and m.ack["text"].startswith("Back in today")  # PIP's toast says it
        assert m.tasks.get_task(tid)["target_date"] == today.isoformat()
        assert c.post("/api/v1/agenda/move", json={"kind": "task", "id": "nope", "date": tomorrow}).status_code == 404


def test_reminder_becomes_a_focus_task_and_breaks_into_steps_on_request(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        s = c.app.state.services  # type: ignore[attr-defined]
        m = s.manager
        due = datetime.now(TZ).replace(hour=23, minute=0, second=0, microsecond=0)
        rid = m.tasks.add_reminder("Send reading scores to Priya", due.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                   TZ.key, "From meeting 'Weekly sync': Send reading scores to Priya")
        r = c.post(f"/api/v1/reminders/{rid}/task", json={"focus": True}).json()
        tid = r["task_id"]
        st = c.get("/api/v1/state").json()
        assert st["active_task"]["id"] == tid and len(st["active_task"]["steps"]) == 1  # one step, no AI yet
        assert m.tasks.reminders(include_done=True) == []  # listed once: as the task
        assert m.tasks.get_task(tid)["if_then_cue"].startswith("From meeting")
        # the same reminder again (e.g. a second copy) reuses the open task instead of doubling it
        rid2 = m.tasks.add_reminder("Send reading scores to Priya", due.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), TZ.key)
        assert c.post(f"/api/v1/reminders/{rid2}/task", json={}).json() == {
            "task_id": tid, "title": "Send reading scores to Priya", "reused": True}
        assert len(m.tasks.list_tasks()) == 1
        # the user picks the step's length on the Focus page: the timer follows
        sid = st["active_step_id"]
        assert c.patch(f"/api/v1/steps/{sid}/time", json={"duration_min": 40}).status_code == 200
        st = c.get("/api/v1/state").json()
        assert st["timer"]["total_ms"] == st["timer"]["remaining_ms"] == 40 * 60_000
        assert st["active_task"]["steps"][0]["duration_min"] == 40 and not st["active_task"]["steps"][0]["is_starter"]
        assert c.patch(f"/api/v1/steps/{sid}/time", json={"duration_min": 0}).status_code == 422
        # Break into steps: Kimi's steps replace the open one, the first new step is in focus
        seen: list[str] = []

        def plan(text: str):  # type: ignore[no-untyped-def]
            seen.append(text)
            return _plan("Send reading scores to Priya").active_task

        s.plan_task = plan
        m.timer_start()
        assert c.post(f"/api/v1/tasks/{tid}/breakdown").status_code == 409  # not while its timer runs
        m.timer_pause()
        b = c.post(f"/api/v1/tasks/{tid}/breakdown").json()
        assert b["steps"] == 3 and "From meeting 'Weekly sync'" in seen[0] and "about 40 minutes" in seen[0]
        assert b["minutes"] == 40  # Kimi's 2 + 10 + 5 minutes stretched to the 40 the user set, starter kept at 2
        st = c.get("/api/v1/state").json()
        steps = st["active_task"]["steps"]
        assert [x["duration_min"] for x in steps] == [2, 25, 13]  # 38 * 10/15 = 25.3, the rest to the last
        assert steps[0]["title"] == "Open the grade book" and st["active_step_id"] == steps[0]["id"]
        # a finished step stays when it is broken down again
        m.complete_step()
        c.post(f"/api/v1/tasks/{tid}/breakdown")
        titles = [x["title"] for x in m.tasks.get_task(tid)["steps"]]
        assert len(titles) == 4 and titles[0] == "Open the grade book" and "Already done: Open the grade book" in seen[1]
        assert c.post("/api/v1/tasks/nope/breakdown").status_code == 404


def test_steps_are_added_renamed_and_removed_by_hand(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        m = c.app.state.services.manager  # type: ignore[attr-defined]
        tid = m.commit_plan(_plan("Send reading scores to Priya"), "naep")["task_id"]
        st = c.post(f"/api/v1/tasks/{tid}/steps", json={"title": "Proofread the email", "duration_min": 7}).json()
        steps = st["active_task"]["steps"]
        assert len(steps) == 4 and (steps[-1]["title"], steps[-1]["duration_min"]) == ("Proofread the email", 7)
        st = c.patch(f"/api/v1/steps/{steps[-1]['id']}/title", json={"title": "Proofread it once"}).json()
        assert st["active_task"]["steps"][-1]["title"] == "Proofread it once"
        assert c.patch(f"/api/v1/steps/{steps[-1]['id']}/title", json={"title": ""}).status_code == 422
        # the task's own name
        assert c.patch(f"/api/v1/tasks/{tid}", json={"title": "reading scores for Priya"}).status_code == 200
        assert c.get("/api/v1/state").json()["active_task"]["title"] == "reading scores for Priya"
        # removing the step on the timer moves the timer to the next open step
        first, second = steps[0]["id"], steps[1]["id"]
        assert st["active_step_id"] == first
        st = c.delete(f"/api/v1/steps/{first}").json()
        assert st["active_step_id"] == second and st["timer"]["total_ms"] == 10 * 60_000
        assert [x["position"] for x in m.tasks.steps(tid)] == [0, 1, 2]
        for x in m.tasks.steps(tid)[1:]:
            assert c.delete(f"/api/v1/steps/{x['id']}").status_code == 200
        assert c.delete(f"/api/v1/steps/{second}").status_code == 409  # a task keeps one step
        assert c.delete("/api/v1/steps/nope").status_code == 404
        # every step done: a step added by hand opens the task again
        m.complete_step()
        assert m.tasks.get_task(tid)["status"] == "COMPLETED"
        c.post(f"/api/v1/tasks/{tid}/steps", json={"title": "Send a follow-up"})
        assert m.tasks.get_task(tid)["status"] == "SCHEDULED"


def test_new_task_while_another_runs_says_where_it_went(manager) -> None:  # type: ignore[no-untyped-def]
    manager.commit_plan(_plan("Send reading scores to Priya"), "a")
    first = manager.active_task()["id"]
    p = _plan("Ask Priya about the room key")
    p.active_task.short_title = "Room key question"  # type: ignore[union-attr]
    manager.commit_plan(p, "b")
    assert manager.active_task()["id"] == first  # the one in progress stays
    assert manager.snapshot()["toast"] == "Added to today: Room key question"
