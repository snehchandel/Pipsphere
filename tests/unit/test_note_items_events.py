"""Tables, pictures and item blocks in notes (tasks, subtasks, reminders, events made from a note), and events made in
the app: stored, listed on the calendar beside synced ones, editable, sent to the phone calendar's export."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.notes import markdown as md

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _same(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> bool:
    strip = lambda x: {k: v for k, v in x.items() if k != "id"}
    return [strip(x) for x in a] == [strip(x) for x in b]


def test_tables_images_and_items_round_trip() -> None:
    src = ("- [ ] Write release notes <!--pip:task/task_1-->\n"
           "  - [x] Draft <!--pip:step/step_2-->\n"
           "- Kickoff call <!--pip:event/evt_3-->\n"
           "- [ ] Call the vet <!--pip:reminder-->\n\n"
           "| Area | Owner |\n| --- | --- |\n| Pricing \\| page | Ann |\n|   | Me |\n\n"
           "![A sketch](/api/v1/notes/images/img_0123456789abcdef.png)\n")
    blocks = md.from_markdown(src)
    assert [b["kind"] for b in blocks] == ["task", "subtask", "event", "reminder", "table", "image"]
    assert blocks[0]["ref"] == "task_1" and blocks[1]["checked"] and blocks[1]["indent"] == 1
    assert "ref" not in blocks[3]  # not made yet
    assert blocks[4]["rows"] == [["Area", "Owner"], ["Pricing | page", "Ann"], ["", "Me"]]
    assert md.to_markdown(blocks) == src
    assert _same(md.from_markdown(md.to_markdown(blocks)), blocks)
    text = md.plain_text(src)
    assert "pip:" not in text and "Pricing | page" in text and "A sketch" in text and "](" not in text
    # a paragraph that starts like a table or a picture stays a paragraph
    odd = [md.block("paragraph", "| not a table"), md.block("paragraph", "![not](a picture)")]
    assert _same(md.from_markdown(md.to_markdown(odd)), odd)
    # an image only links to PIP's own pictures or the web
    assert "src" not in md.clean_block({"kind": "image", "src": "file:///c:/secret.png"})


def test_old_task_rows_still_become_to_dos() -> None:
    assert md.LEGACY["task"] == "todo"  # only the one-time upgrade of the first notes maps them (store.py)
    assert md.clean_block({"kind": "task", "body": "x"})["kind"] == "task"


def _app(tmp_path: Any) -> TestClient:
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    return TestClient(create_app(s))


def test_items_made_from_a_note(tmp_path) -> None:  # type: ignore[no-untyped-def]
    today = date.today().isoformat()
    with _app(tmp_path) as c:
        note = c.post("/api/v1/notes", json={"title": "Launch"}).json()
        base = f"/api/v1/notes/{note['id']}/items"
        task = c.post(base, json={"kind": "task", "title": "Write release notes", "date": today, "time": "13:00"}).json()
        assert task["title"] == "Write release notes" and task["hhmm"] == "13:00" and not task["done"]
        sub = c.post(base, json={"kind": "subtask", "title": "Draft", "parent": task["id"]}).json()
        assert sub["task_id"] == task["id"]
        steps = c.get(f"/api/v1/notes/items?refs=task:{task['id']}").json()["items"][f"task:{task['id']}"]["steps"]
        assert [s["title"] for s in steps] == ["Draft"]  # the first subtask replaces the task-name placeholder
        assert c.post(base, json={"kind": "subtask", "title": "x", "parent": "task_nope"}).status_code == 404
        rem = c.post(base, json={"kind": "reminder", "title": "Call the vet", "date": today, "time": "09:30"}).json()
        ev = c.post(base, json={"kind": "event", "title": "Kickoff call", "date": today, "time": "14:00",
                                "minutes": 45}).json()
        assert ev["minutes"] == 45
        # edits from the note change the real items
        assert c.patch(f"/api/v1/notes/items/subtask/{sub['id']}", json={"done": True}).json()["done"]
        assert not c.patch(f"/api/v1/notes/items/subtask/{sub['id']}", json={"done": False}).json()["done"]
        assert c.patch(f"/api/v1/notes/items/task/{task['id']}", json={"done": True}).json()["done"]
        assert c.patch(f"/api/v1/notes/items/reminder/{rem['id']}", json={"time": "10:15"}).json()["hhmm"] == "10:15"
        assert c.patch(f"/api/v1/notes/items/event/{ev['id']}", json={"title": "Kickoff"}).json()["title"] == "Kickoff"
        day = c.get(f"/api/v1/calendar?start={today}&days=1").json()[0]["items"]
        kinds = {i["title"]: i["kind"] for i in day}
        assert kinds == {"Write release notes": 0, "Call the vet": 1, "Kickoff": 4}
        event = next(i for i in day if i["kind"] == 4)
        assert event["external"] is False and event["source"] == "pip" and event["duration_min"] == 45
        # a deleted item reads as gone; the block stays in the note
        c.delete(f"/api/v1/tasks/{task['id']}")
        refs = f"task:{task['id']},event:{ev['id']},bogus:1"
        items = c.get(f"/api/v1/notes/items?refs={refs}").json()["items"]
        assert items[f"task:{task['id']}"]["gone"] and not items[f"event:{ev['id']}"].get("gone") and len(items) == 2


def test_events_made_in_the_app(tmp_path) -> None:  # type: ignore[no-untyped-def]
    day = (date.today() + timedelta(days=2)).isoformat()
    with _app(tmp_path) as c:
        e = c.post("/api/v1/events", json={"title": "Dentist", "date": day, "time": "16:00", "minutes": 30,
                                            "location": "Main St", "tags": ["health"]}).json()
        assert e["title"] == "Dentist" and e["tags"][0]["name"] == "health"
        allday = c.post("/api/v1/events", json={"title": "Dad's birthday", "date": day}).json()
        items = c.get(f"/api/v1/calendar?start={day}&days=1").json()[0]["items"]
        mine = {i["title"]: i for i in items}
        assert mine["Dentist"]["hhmm"] == "16:00" and mine["Dentist"]["location"] == "Main St"
        assert mine["Dad's birthday"]["hhmm"] == ""
        assert c.patch(f"/api/v1/events/{e['id']}", json={"time": "17:30", "minutes": 60}).json()["hhmm"] == "17:30"
        assert c.patch(f"/api/v1/events/{e['id']}", json={"time": "25:00"}).status_code == 422
        # the export to the phone carries them
        local = c.app.state.services.calendar._local_items()
        assert {(x["kind"], x["title"]) for x in local} >= {("event", "Dentist"), ("event", "Dad's birthday")}
        assert c.delete(f"/api/v1/events/{allday['id']}").json()["deleted"]
        assert c.get(f"/api/v1/events/{allday['id']}").status_code == 404
        # promote from a note makes a real event now
        note = c.post("/api/v1/notes", json={"title": "Trip"}).json()
        r = c.post(f"/api/v1/notes/{note['id']}/promote", json={"as_kind": "event", "title": "Flight", "date": day,
                                                                 "time": "08:00"}).json()
        assert r["as"] == "event" and c.get(f"/api/v1/events/{r['id']}").json()["hhmm"] == "08:00"


def test_note_images(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with _app(tmp_path) as c:
        r = c.post("/api/v1/notes/images", content=PNG).json()
        assert r["src"].startswith("/api/v1/notes/images/img_") and r["name"].endswith(".png")
        got = c.get(r["src"])
        assert got.status_code == 200 and got.headers["content-type"] == "image/png" and got.content == PNG
        assert c.post("/api/v1/notes/images", content=b"<svg onload=alert(1)>").status_code == 415
        assert c.get("/api/v1/notes/images/..%2Ft.db").status_code == 404
        assert c.get("/api/v1/notes/images/img_0000000000000000.png").status_code == 404


def test_synced_times_keep_their_time_zone() -> None:
    """A phone event at 5:30 PM local time came through as 5:30 PM UTC: the TZID was ignored."""
    from zoneinfo import ZoneInfo

    from service.calendar_sync.ics import parse_events
    sydney = ZoneInfo("Australia/Sydney")
    text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a\r\nSUMMARY:Planning\r\n"
            "DTSTART;TZID=Australia/Sydney:20261216T173000\r\nDTEND;TZID=Australia/Sydney:20261216T190000\r\n"
            "END:VEVENT\r\nBEGIN:VEVENT\r\nUID:b\r\nSUMMARY:Floating\r\nDTSTART:20261216T090000\r\n"
            "END:VEVENT\r\nBEGIN:VEVENT\r\nUID:c\r\nSUMMARY:Utc\r\nDTSTART:20261216T090000Z\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:d\r\nSUMMARY:Odd zone\r\nDTSTART;TZID=Nowhere Standard Time:20261216T100000\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n")
    ev = {e["uid"]: e for e in parse_events(text, sydney)}
    assert (ev["a"]["start"], ev["a"]["end"]) == ("2026-12-16T06:30:00Z", "2026-12-16T08:00:00Z")  # AEDT = UTC+11
    assert ev["b"]["start"] == "2026-12-15T22:00:00Z"  # no zone: the user's own local time
    assert ev["c"]["start"] == "2026-12-16T09:00:00Z"
    assert ev["d"]["start"] == "2026-12-15T23:00:00Z"  # an unknown TZID: the user's zone
