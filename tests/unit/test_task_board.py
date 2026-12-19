"""The Tasks page's data: a task's own name is the bucket its steps sit in (the first real step takes over the
placeholder's time), Restart, board columns, folders holding notes + tasks + reminders, links between a task and a
note, what is related to a task, and tasks from meeting summaries carrying the summary's topics as tags."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.meetings.actions import tags_for_item
from service.tags import TagRepo

TZ = ZoneInfo("America/Toronto")


def _client(tmp_path: Path) -> TestClient:
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    return TestClient(create_app(s))


def _due(hour: int = 23) -> str:
    return datetime.now(TZ).replace(hour=hour, minute=0, second=0, microsecond=0).astimezone(UTC).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def test_first_real_step_takes_the_task_names_place_and_time(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        m = c.app.state.services.manager  # type: ignore[attr-defined]
        rid = m.tasks.add_reminder("Plan the garden party", _due(), TZ.key)
        tid = c.post(f"/api/v1/reminders/{rid}/task", json={"focus": True}).json()["task_id"]
        st = c.get("/api/v1/state").json()
        ph = st["active_task"]["steps"][0]
        assert ph["title"] == "Plan the garden party" and ph["duration_min"] == 25
        m.timer.load(15 * 60_000, 25 * 60_000, "PAUSED")  # 10 minutes already spent on it
        st = c.post(f"/api/v1/tasks/{tid}/steps", json={"title": "List the guests", "duration_min": 20}).json()
        steps = st["active_task"]["steps"]
        assert [x["title"] for x in steps] == ["List the guests"]  # the name is the bucket now, not a step
        assert st["active_step_id"] == steps[0]["id"]
        assert (st["timer"]["total_ms"], st["timer"]["remaining_ms"]) == (20 * 60_000, 10 * 60_000)
        # a second step is simply added after it
        st = c.post(f"/api/v1/tasks/{tid}/steps", json={"title": "Book the tables", "duration_min": 5}).json()
        assert [x["title"] for x in st["active_task"]["steps"]] == ["List the guests", "Book the tables"]
        # Restart: the step on the timer gets its full time again, paused
        m.timer_start()
        assert c.post("/api/v1/timer/reset").status_code == 200
        t = c.get("/api/v1/state").json()["timer"]
        assert (t["state"], t["remaining_ms"], t["total_ms"]) == ("PAUSED", 20 * 60_000, 20 * 60_000)
        assert m.tasks.get_step(steps[0]["id"])["remaining_sec"] == 20 * 60


def test_old_tasks_lose_the_placeholder_beside_real_steps(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        m = c.app.state.services.manager  # type: ignore[attr-defined]
        day = datetime.now(TZ).date().isoformat()
        tid = m.tasks.create_task("Fix the bike", [{"title": "Fix the bike", "duration_min": 25},
                                                   {"title": "Pump the tyres", "duration_min": 5}], day, TZ.key)
        assert m.drop_placeholder_steps() == 1
        assert [x["title"] for x in m.tasks.steps(tid)] == ["Pump the tyres"]
        assert m.drop_placeholder_steps() == 0


def test_board_columns_folders_links_and_related(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        s = c.app.state.services  # type: ignore[attr-defined]
        day = datetime.now(TZ).date().isoformat()
        f = c.post("/api/v1/folders", json={"name": "Garden"}).json()
        t = c.post("/api/v1/tasks", json={
            "title": "Plant the tulips", "target_date": day, "note": "Bulbs are in the shed.", "priority": 2,
            "folder_id": f["id"], "tags": ["garden", "spring"], "board": "doing",
            "steps": [{"title": "Dig the bed", "duration_min": 15}]}).json()
        assert (t["source"], t["board"], t["folder_id"], t["note"], t["priority"]) == (
            "manual", "doing", f["id"], "Bulbs are in the shed.", 2)
        assert sorted(x["name"] for x in t["tags"]) == ["garden", "spring"]
        listed = {x["id"]: x for x in c.get("/api/v1/tasks").json()}
        assert len(listed[t["id"]]["tags"]) == 2
        # the board column moves and clears; a bad column is refused
        assert c.patch(f"/api/v1/tasks/{t['id']}", json={"board": "todo"}).status_code == 200
        assert s.manager.tasks.get_task(t["id"])["board"] == "todo"
        c.patch(f"/api/v1/tasks/{t['id']}", json={"board": ""})
        assert s.manager.tasks.get_task(t["id"])["board"] is None
        assert c.patch(f"/api/v1/tasks/{t['id']}", json={"board": "later"}).status_code == 422
        # a reminder joins the folder; a note in it too
        rid = s.manager.tasks.add_reminder("Buy compost", _due(), TZ.key)
        assert c.patch(f"/api/v1/reminders/{rid}", json={"folder_id": f["id"]}).status_code == 200
        note = c.post("/api/v1/notes", json={"title": "Bed layout", "folder_id": f["id"]}).json()
        folders = c.get("/api/v1/folders").json()["folders"]
        assert folders[0]["counts"] == {"notes": 1, "tasks": 1, "reminders": 1, "meetings": 0}
        page = c.get(f"/api/v1/folders/{f['id']}").json()
        assert ([n["id"] for n in page["notes"]], [x["id"] for x in page["tasks"]], [r["id"] for r in page["reminders"]]) \
            == ([note["id"]], [t["id"]], [rid])
        assert page["tasks"][0]["tags"]
        # links and related: the linked note first, then a note sharing a tag, and a task sharing one
        other = c.post("/api/v1/notes", json={"title": "Spring ideas"}).json()
        TagRepo(s.db).set_item("note", other["id"], ["spring"])
        t2 = c.post("/api/v1/tasks", json={"title": "Order seeds", "target_date": day, "tags": ["spring"],
                                           "steps": [{"title": "Pick the seeds", "duration_min": 10}]}).json()
        assert c.post("/api/v1/links", json={"a_kind": "task", "a_id": t["id"], "b_kind": "note",
                                             "b_id": note["id"]}).status_code == 200
        rel = c.get(f"/api/v1/tasks/{t['id']}/related").json()
        assert [(n["title"], n["linked"]) for n in rel["notes"]] == [("Bed layout", True), ("Spring ideas", False)]
        assert [x["id"] for x in rel["tasks"]] == [t2["id"]] and rel["meeting"] is None
        assert c.request("DELETE", "/api/v1/links", json={"a_kind": "note", "a_id": note["id"], "b_kind": "task",
                                                          "b_id": t["id"]}).json() == {"unlinked": True}
        assert [n["title"] for n in c.get(f"/api/v1/tasks/{t['id']}/related").json()["notes"]] == ["Spring ideas"]
        # deleting a task forgets its links; deleting the folder keeps what was in it
        s.library.link("task", t2["id"], "note", other["id"])
        c.delete(f"/api/v1/tasks/{t2['id']}")
        assert s.library.linked("note", other["id"]) == []
        assert c.delete(f"/api/v1/folders/{f['id']}").status_code == 200
        assert s.manager.tasks.get_task(t["id"])["folder_id"] is None and c.get("/api/v1/folders").json()["folders"] == []
        assert c.get("/api/v1/folders/nope").status_code == 404 and c.get("/api/v1/tasks/nope/related").status_code == 404


def test_a_note_made_into_a_task_keeps_its_folder_tags_and_link(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        s = c.app.state.services  # type: ignore[attr-defined]
        f = c.post("/api/v1/folders", json={"name": "Home"}).json()
        note = c.post("/api/v1/notes", json={"title": "Kitchen", "folder_id": f["id"]}).json()
        TagRepo(s.db).set_item("note", note["id"], ["kitchen"])
        made = c.post(f"/api/v1/notes/{note['id']}/promote", json={"as_kind": "task", "title": "Fix the tap"}).json()
        task = s.manager.tasks.get_task(made["id"])
        assert (task["source"], task["source_ref"], task["folder_id"]) == ("note", note["id"], f["id"])
        assert [x["name"] for x in TagRepo(s.db).for_items("task", [made["id"]])[made["id"]]] == ["kitchen"]
        assert c.get(f"/api/v1/tasks/{made['id']}/related").json()["notes"][0]["id"] == note["id"]


def test_meeting_topics_become_the_tags_of_its_action_items() -> None:
    topics = ["Q3 budget", "Client room booking", "Hiring"]
    assert tags_for_item("Send the Q3 budget to finance", topics) == ["Q3 budget"]
    assert tags_for_item("Book the client room for March", topics) == ["Client room booking"]
    assert tags_for_item("Water the plants", topics) == ["Q3 budget"]  # nothing shared: the meeting's main topic
    assert tags_for_item("Anything", []) == []


def test_reminder_keeps_a_note_and_tags_shown_on_the_calendar(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _client(tmp_path) as c:
        TagRepo(c.app.state.services.db).set_item("task", "x", ["Garden"])  # type: ignore[attr-defined]
        local = datetime.now(TZ).replace(hour=22, minute=0, second=0, microsecond=0).replace(tzinfo=None)
        r = c.post("/api/v1/reminders", json={"title": "Buy seeds", "due_local": local.isoformat(),
                                              "note": "Tomato and basil", "tags": ["Garden", "Shopping"]})
        assert r.status_code == 200, r.text
        rid = r.json()["id"]
        day = local.date().isoformat()
        item = next(i for d in c.get(f"/api/v1/calendar?start={day}&days=1").json() for i in d["items"]
                    if i["id"] == rid)
        assert item["note"] == "Tomato and basil"
        assert sorted(t["name"] for t in item["tags"]) == ["Garden", "Shopping"]
        # editing: the note changes, "" clears it
        assert c.patch(f"/api/v1/reminders/{rid}", json={"note": "Only basil"}).status_code == 200
        assert c.app.state.services.manager.tasks.reminders()[0]["note"] == "Only basil"  # type: ignore[attr-defined]
        c.patch(f"/api/v1/reminders/{rid}", json={"note": ""})
        assert c.app.state.services.manager.tasks.reminders()[0]["note"] is None  # type: ignore[attr-defined]
