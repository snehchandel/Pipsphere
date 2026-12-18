"""Meeting action items after the summary: due dates from the meeting's own date, mine vs other people's, turning
chosen items into tasks / reminders / parked tangents, undecided dated items on the calendar, and archived meetings
leaving search, questions, action lists and the calendar."""
from __future__ import annotations

import time
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from service.config import Settings
from service.daily.summary import find_item
from service.main import create_app
from service.meetings.actions import enrich, guess_my_name, is_mine
from service.meetings.due import resolve_due
from service.meetings.service import short_title

from tests.support.fake_ollama import FakeOllama

TUE = date(2026, 11, 24)


def test_deadline_words_become_dates_from_the_meeting_day() -> None:
    def day(text: str) -> str | None:
        d = resolve_due(text, TUE)
        return d.day.isoformat() if d else None

    assert day("Friday") == "2026-11-27" and day("next Friday") == "2026-12-04"
    assert day("November 26th") == "2026-11-26" and day("by the 3rd") == "2026-12-03" and day("Jan 5") == "2027-01-05"
    assert day("tomorrow EOD") == "2026-11-25" and resolve_due("tomorrow EOD", TUE).at.hour == 17  # type: ignore[union-attr]
    assert resolve_due("November 27th noon", TUE).at.hour == 12  # type: ignore[union-attr]
    soft = resolve_due("next week", TUE)
    assert soft is not None and soft.day.isoformat() == "2026-11-30" and not soft.exact
    assert day("end of month") == "2026-11-30" and day("in two weeks") == "2026-12-08"
    assert day("soon") is None and day("Not specified") is None and day(None) is None


def test_mine_and_enrich() -> None:
    assert is_mine("Alex", "Alex") and is_mine("Jordan and Alex", "alex") and not is_mine("Jordan", "Alex")
    assert not is_mine(None, "Alex") and not is_mine("Alex", "")
    m = {"started_at": "2026-11-24T15:00:00Z", "timezone": "America/Toronto"}
    s = {"action_items": [{"task": "Send it", "owner": "Alex", "due": "Friday"},
                          {"task": "Book it", "owner": "Lee", "due": "soon", "due_user": True, "due_date": "2026-12-01"}]}
    enrich(s, m, "Alex")
    a, b = s["action_items"]
    assert a["due_date"] == "2026-11-27" and a["mine"] and a["status"] == "new"
    assert b["due_date"] == "2026-12-01" and not b["mine"]  # a date the user set is kept
    assert guess_my_name([{"speakers": [{"name": "Alex"}, {"name": "Lee"}]}, {"speakers": [{"name": "Alex"}]},
                          {"speakers": [{"name": "Speaker 01"}]}]) == "Alex"


def _app(tmp_path, ollama):  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_local_ai_url=ollama.url)
    return TestClient(create_app(s))


def _summarised_meeting(c: TestClient) -> str:
    svcs = c.app.state.services  # type: ignore[attr-defined]
    repo = svcs.meetings.repo
    mid = repo.create("Weekly sync", "2026-11-24T15:00:00Z", "America/Toronto", "", status="READY")
    repo.replace_transcript(mid, [
        {"start_s": 0, "end_s": 4, "text": "I'll send the Q3 budget by Friday.", "speaker_key": "S1"},
        {"start_s": 5, "end_s": 9, "text": "And I will book the client room next week.", "speaker_key": "S2"},
        {"start_s": 10, "end_s": 14, "text": "Let's also check the zebra migration.", "speaker_key": "S1"}],
        [{"key": "S1", "name": "Alex"}, {"key": "S2", "name": "Lee"}])
    summary = {"title": "Weekly sync", "summary": "Budget and room.", "decisions": [], "topics": ["Q3 budget"],
               "action_items": [{"task": "Send the Q3 budget", "owner": "Alex", "due": "Friday"},
                                {"task": "Book the client room", "owner": "Lee", "due": "next week"},
                                {"task": "Check the zebra migration", "owner": None, "due": None}]}
    svcs.meetings._save_summary(mid, summary, "local/test")
    return mid


def test_choose_what_each_action_item_becomes_and_see_dated_ones_on_the_calendar(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    with _app(tmp_path, ollama) as c:
        assert c.put("/api/v1/settings/meetings", json={"my_name": "Alex"}).json()["my_name"] == "Alex"
        mid = _summarised_meeting(c)
        time.sleep(0.2)  # "my name" re-check runs in the background
        items = c.get("/api/v1/meetings/actions").json()["items"]
        assert [(a["task"], a["mine"], a["due_date"]) for a in items] == [
            ("Send the Q3 budget", True, "2026-11-27"), ("Book the client room", False, "2026-11-30"),
            ("Check the zebra migration", False, None)]  # mine first
        # calendar: my dated item shows as "from meeting" (kind 3); Lee's only when asked for
        def week(others: bool = False) -> list[dict]:  # type: ignore[type-arg]
            days = c.get(f"/api/v1/calendar?start=2026-11-23&days=14&others={str(others).lower()}").json()
            return [i | {"date": d["date"]} for d in days for i in d["items"] if i["kind"] == 3]
        assert [(i["title"], i["date"]) for i in week()] == [("Send the Q3 budget", "2026-11-27")]
        assert {i["title"] for i in week(True)} == {"Send the Q3 budget", "Book the client room"}
        # the user moves my item to Thursday, then makes it a task; Lee's becomes a follow-up reminder at 10:00
        a = c.patch(f"/api/v1/meetings/{mid}/actions/0", json={"due_date": "2026-11-26"}).json()
        assert a["due_date"] == "2026-11-26" and a["due_user"]
        made = c.post(f"/api/v1/meetings/{mid}/actions/convert", json={"items": [
            {"index": 0, "as": "task"}, {"index": 1, "as": "reminder", "time": "10:00"}]}).json()["made"]
        assert [x["as"] for x in made] == ["task", "reminder"]
        assert (made[1]["date"], made[1]["time"]) == ("2026-11-30", "10:00") and made[1]["title"]
        assert made[0]["date"] == "2026-11-26" and made[0]["time"] is None
        # the task knows its meeting (the app links back to it) and carries the summary's topic as a tag
        svcs = c.app.state.services  # type: ignore[attr-defined]
        task = svcs.manager.tasks.get_task(made[0]["id"])
        assert (task["source"], task["source_ref"]) == ("meeting", mid)
        assert [t["name"] for t in c.get("/api/v1/tasks").json()[0]["tags"]] == ["Q3 budget"]
        assert c.get(f"/api/v1/tasks/{task['id']}/related").json()["meeting"]["id"] == mid
        assert c.get("/api/v1/state").json()["ack"]["text"] == "1 task, 1 reminder set"  # PIP confirms it
        # every list shows a clickable pill naming the meeting an item came from (ADR-071)
        src = c.get("/api/v1/meetings/sources").json()["items"]
        assert src[made[0]["id"]] == {"meeting_id": mid, "title": "Weekly sync", "kind": "task"}
        assert src[made[1]["id"]]["kind"] == "reminder" and src[made[1]["id"]]["meeting_id"] == mid
        cal = c.get("/api/v1/calendar?start=2026-11-23&days=14&others=true").json()
        by_day = {d["date"]: d["items"] for d in cal}
        assert any(i["kind"] == 0 and i["title"] == "Send the Q3 budget" for i in by_day["2026-11-26"])
        assert any(i["kind"] == 1 and i["hhmm"] == "10:00" for i in by_day["2026-11-30"])
        assert week(True) == []  # decided items leave the "from meeting" layer: no duplicates
        # converting twice does nothing; the undated one is parked; dismissing works
        assert c.post(f"/api/v1/meetings/{mid}/actions/convert", json={"items": [{"index": 0, "as": "task"}]}).json()["made"] == []
        assert c.post(f"/api/v1/meetings/{mid}/park-actions", json={"indexes": [2]}).json()["parked_ids"]
        statuses = [a["status"] for a in c.get(f"/api/v1/meetings/{mid}").json()["summary"]["action_items"]]
        assert statuses == ["task", "reminder", "parked"]
        # deleting what was made makes the item undecided again, so it can be made into something new
        items = c.get(f"/api/v1/meetings/{mid}").json()["summary"]["action_items"]
        assert c.delete(f"/api/v1/reminders/{items[1]['ref_id']}").json()["deleted"]
        assert c.delete(f"/api/v1/parked/{items[2]['ref_id']}").json()["dismissed"]
        items = c.get(f"/api/v1/meetings/{mid}").json()["summary"]["action_items"]
        assert [(a["status"], a["ref_id"]) for a in items[1:]] == [("new", None), ("new", None)]
        assert items[0]["status"] == "task"  # its task still exists
        assert c.delete(f"/api/v1/tasks/{items[0]['ref_id']}").json()["deleted"]
        assert c.get(f"/api/v1/meetings/{mid}").json()["summary"]["action_items"][0]["status"] == "new"
        made = c.post(f"/api/v1/meetings/{mid}/actions/convert", json={"items": [{"index": 1, "as": "reminder"}]})
        assert [x["as"] for x in made.json()["made"]] == ["reminder"]
        # a reminder dragged onto Parked: the item follows it
        rid = made.json()["made"][0]["id"]
        pid = c.post("/api/v1/agenda/park", json={"kind": "reminder", "id": rid}).json()["parked_id"]
        a1 = c.get(f"/api/v1/meetings/{mid}").json()["summary"]["action_items"][1]
        assert (a1["status"], a1["ref_id"]) == ("parked", pid)
        # an undated reminder is never in the past: 09:00 today if still ahead, else 09:00 tomorrow
        r2 = c.post(f"/api/v1/meetings/{mid}/actions/convert", json={"items": [{"index": 2, "as": "reminder"}]}).json()
        m2 = r2["made"][0]
        assert m2["time"] == "09:00"
        due = datetime.fromisoformat(f"{m2['date']}T09:00").replace(tzinfo=ZoneInfo(c.get("/api/v1/settings").json()["timezone"]))
        assert due > datetime.now(UTC)
        # that reminder made into a task: the reminder is gone and the item follows it to the task
        t = c.post(f"/api/v1/reminders/{m2['id']}/task", json={"focus": False}).json()
        assert t["reused"] is False and c.app.state.services.manager.tasks.get_task(t["task_id"])  # type: ignore[attr-defined]
        assert all(r["id"] != m2["id"] for r in c.get("/api/v1/reminders").json())
        a2 = c.get(f"/api/v1/meetings/{mid}").json()["summary"]["action_items"][2]
        assert (a2["status"], a2["ref_id"]) == ("task", t["task_id"])
        assert c.post(f"/api/v1/reminders/{m2['id']}/task", json={}).status_code == 404
        assert c.patch(f"/api/v1/meetings/{mid}/actions/9", json={"status": "dismissed"}).status_code == 404
        assert c.post(f"/api/v1/meetings/{mid}/actions/convert", json={"items": [{"index": 0, "as": "x"}]}).status_code == 422
    ollama.close()


def test_a_deleted_action_item_leaves_every_list_and_a_new_summary_does_not_bring_it_back(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    with _app(tmp_path, ollama) as c:
        mid = _summarised_meeting(c)
        url = f"/api/v1/meetings/{mid}/actions"

        def left() -> list[str]:
            return [a["task"] for a in c.get(f"/api/v1/meetings/{mid}").json()["summary"]["action_items"]]

        assert c.delete(f"{url}/0?task=Send the Q3 budget").status_code == 204
        assert left() == ["Book the client room", "Check the zebra migration"]
        assert len(c.get("/api/v1/meetings/actions").json()["items"]) == 2
        days = c.get("/api/v1/calendar?start=2026-11-23&days=14&others=true").json()
        assert [i["title"] for d in days for i in d["items"] if i["kind"] == 3] == ["Book the client room"]
        # an old list: index 2 is gone, the words still find the item; unknown words delete nothing
        assert c.delete(f"{url}/0?task=Send the Q3 budget").status_code == 404
        assert c.delete(f"{url}/9").status_code == 404
        assert c.delete(f"{url}/2?task=Check the zebra migration").status_code == 204
        assert left() == ["Book the client room"]
        # one made into a reminder keeps its link to the meeting
        c.post(f"{url}/convert", json={"items": [{"index": 0, "as": "reminder"}]})
        assert c.delete(f"{url}/0").status_code == 409
        # summarised again: the deleted ones stay away, also slightly reworded, and a new one gets in
        c.app.state.services.meetings._save_summary(mid, {"title": "Weekly sync", "summary": "x", "decisions": [], "action_items": [  # type: ignore[attr-defined]
            {"task": "Send the Q3 budget.", "owner": "Alex", "due": "Friday"}, {"task": "Check zebra migration", "owner": None, "due": None},
            {"task": "Book the client room", "owner": "Lee", "due": "next week"},
            {"task": "Send the Q3 budget summary to Lee for review", "owner": "Alex", "due": None}]}, "local/test")
        assert left() == ["Book the client room", "Send the Q3 budget summary to Lee for review"]
    ollama.close()


def test_the_day_summary_finds_its_item_after_another_was_deleted() -> None:
    q = {"index": 1, "task": "Book the client room"}
    assert find_item([{"task": "Send it"}, {"task": "Book the client room"}], q) == 1
    assert find_item([{"task": "Book the client room"}, {"task": "Check it"}], q) == 0
    assert find_item([{"task": "Check it"}], q) is None


def test_long_action_items_become_titles_cut_between_words() -> None:
    long = "Write up every garden bed plan including size, soil type, sun hours, who waters it and when"
    t = short_title(long, 64)
    assert len(t) <= 64 and t.endswith("…") and long.startswith(t[:-1]) and long[len(t) - 1] == " "
    assert short_title("Book the  client room", 64) == "Book the client room"
    assert short_title("x" * 100, 10) == "x" * 9 + "…"  # one long word: cut it anyway


def test_archived_meetings_leave_search_questions_actions_and_calendar(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    with _app(tmp_path, ollama) as c:
        c.put("/api/v1/settings/meetings", json={"my_name": "Alex"})
        mid = _summarised_meeting(c)
        assert c.get("/api/v1/meetings/search?q=zebra").json()["hits"]
        assert c.post(f"/api/v1/meetings/{mid}/archive", json={"archived": True}).json()["archived"] is True
        assert c.get("/api/v1/meetings/search?q=zebra").json()["hits"] == []
        ans = c.post("/api/v1/meetings/ask", json={"question": "What about the zebra migration?"}).json()
        assert ans["sources"] == [] and len(ollama.chats) == 0  # nothing to answer from: no model call
        assert c.get("/api/v1/meetings/actions").json()["items"] == []
        assert len(c.get("/api/v1/meetings/actions?archived=true").json()["items"]) == 3
        days = c.get("/api/v1/calendar?start=2026-11-23&days=14&others=true").json()
        assert not [i for d in days for i in d["items"] if i["kind"] == 3]
        lst = c.get("/api/v1/meetings").json()["meetings"]
        assert lst[0]["id"] == mid and lst[0]["archived"] == 1  # still listed (in the Archived group of the app)
        c.post(f"/api/v1/meetings/{mid}/archive", json={"archived": False})
        assert c.get("/api/v1/meetings/search?q=zebra").json()["hits"]
    ollama.close()


def test_new_summary_and_deleted_meeting_refresh_pip_and_the_app(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Audit: a summary with dated items and a deleted meeting change the calendar, so the state must move on (PIP's
    CALENDAR_SYNC + the app's day lists refresh on it); before, both waited for some unrelated change."""
    ollama = FakeOllama()
    with _app(tmp_path, ollama) as c:
        m = c.app.state.services.manager  # type: ignore[attr-defined]
        seen: list[str] = []
        m.subscribe(lambda kind, payload: seen.append(kind))
        mid = _summarised_meeting(c)
        assert seen, "a summary with dated action items must call manager.changed()"
        seen.clear()
        assert c.delete(f"/api/v1/meetings/{mid}").status_code == 200
        assert seen, "deleting a meeting must call manager.changed()"
    ollama.close()


def test_meetings_worker_survives_a_job_whose_failure_path_fails(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Audit: an exception escaping a job (its own error handler failed: database busy) ended the worker thread, and
    the meetings queued behind it waited until something new was queued."""
    ollama = FakeOllama()
    with _app(tmp_path, ollama) as c:
        ms = c.app.state.services.meetings  # type: ignore[attr-defined]
        ran: list[str] = []

        def job(mid: str, n: int | None) -> None:
            ms._q.task_done()
            if mid == "first":
                raise RuntimeError("database is locked")
            ran.append(mid)

        ms._run_transcription = job
        ms.enqueue("first")
        ms.enqueue("second")
        for _ in range(60):
            if ran:
                break
            time.sleep(0.05)
        assert ran == ["second"]
    ollama.close()


def test_meeting_settings_quality_name_and_speech_model(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    with _app(tmp_path, ollama) as c:
        st = c.get("/api/v1/settings/meetings").json()
        assert st["summary_quality"] == "careful" and st["speech_model"] == "auto" and "large-v3-turbo" in st["speech_models"]
        st = c.put("/api/v1/settings/meetings", json={"summary_quality": "fast", "speech_model": "medium.en"}).json()
        assert st["summary_quality"] == "fast" and st["speech_model_active"] == "medium.en"
        assert c.app.state.services.meetings.stt.model_name == "medium.en"  # type: ignore[attr-defined]
        assert c.put("/api/v1/settings/meetings", json={"summary_quality": "best"}).status_code == 422
        _summarised_meeting(c)  # Alex and Lee once each: a tie, no guess
        assert c.get("/api/v1/settings/meetings").json()["my_name"] == ""
        repo = c.app.state.services.meetings.repo  # type: ignore[attr-defined]
        other = repo.create("1:1", "2026-11-25T15:00:00Z", "America/Toronto", "", status="READY")
        repo.replace_transcript(other, [{"start_s": 0, "end_s": 1, "text": "Hi", "speaker_key": "S1"}],
                                [{"key": "S1", "name": "Alex"}])
        st = c.get("/api/v1/settings/meetings").json()  # Alex is in most meetings: "me" until the user says otherwise
        assert st["my_name"] == "Alex" and not st["my_name_set"]
    ollama.close()
