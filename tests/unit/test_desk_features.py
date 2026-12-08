"""Tags, recurring tasks, notes, and calendar sync (fakes only — no live Google or iCloud)."""
from __future__ import annotations

import json
from datetime import date

import httpx
from service.calendar.agenda import day_items, task_on_day, upcoming_feed
from service.calendar.ask import agenda_text
from service.calendar_sync.google import GoogleCalendar
from service.calendar_sync.icloud import ICloudCalendar
from service.calendar_sync.ics import parse_events, vevent
from service.calendar_sync.sync import CalendarSync
from service.meetings.graph import build_graph
from service.notes.store import NoteStore
from service.tags import TagRepo, suggest


class _Settings:
    pip_use_keyring = False

    def __init__(self) -> None:
        self.saved: dict[str, str] = {}

    def prefs(self) -> dict[str, str]:
        return dict(self.saved)

    def save_prefs(self, **updates):  # type: ignore[no-untyped-def]
        self.saved.update(updates)
        return self.saved


def test_suggest_tags_and_user_can_replace_them(manager) -> None:  # type: ignore[no-untyped-def]
    assert [n for n, _ in suggest("Morning run and a work review")] == ["health", "work"]
    tags = TagRepo(manager.db)
    tid = manager.tasks.create_task("Pushups", [{"title": "Do the set", "duration_min": 10}], "2026-12-07",
                                    "America/Toronto")
    tags.apply_suggestions("task", tid, "Pushups x100")
    assert [t["name"] for t in tags.for_items("task", [tid])[tid]] == ["health"]
    renamed = tags.set_item("task", tid, ["Ideas"])
    assert [t["name"] for t in renamed] == ["Ideas"]


def test_recurring_task_lands_on_its_days_and_one_day_can_be_done(manager) -> None:  # type: ignore[no-untyped-def]
    tid = manager.tasks.create_task("Pushups", [{"title": "Do the set", "duration_min": 10}], "2026-12-07",
                                    "America/Toronto", start_hhmm="07:30")
    manager.tasks.update_task(tid, rrule_days="MO,WE,FR")
    task = manager.tasks.get_task(tid)
    assert task_on_day(task, date(2026, 12, 7)) == (True, False)  # Monday
    assert task_on_day(task, date(2026, 12, 8))[0] is False  # Tuesday
    items = day_items(manager.tasks.list_tasks(), [], [], date(2026, 12, 7), manager.tz)
    assert items[0]["recurring"] is True and items[0]["done"] is False
    manager.tasks.mark_occurrence(tid, "2026-12-07", True)
    again = day_items(manager.tasks.list_tasks(), [], [], date(2026, 12, 7), manager.tz)
    assert again[0]["done"] is True
    friday = day_items(manager.tasks.list_tasks(), [], [], date(2026, 12, 11), manager.tz)
    assert friday and friday[0]["done"] is False
    feed = upcoming_feed(manager.tasks.list_tasks(), [], [], date(2026, 12, 7), manager.tz, days=7)
    assert feed[0]["label"] == "Today"


def test_note_blocks_search_and_stay_a_note_until_promoted(manager) -> None:  # type: ignore[no-untyped-def]
    store = NoteStore(manager.db)
    folder = store.add_folder("Ideas")
    note = store.create("Weekend in Lisbon", folder["id"], cover="red")
    saved = store.update(note["id"], blocks=[
        {"kind": "heading", "body": "Before we fly"},
        {"kind": "task", "body": "Pack camera"},
        {"kind": "paragraph", "body": "A quiet weekend, nothing booked yet."},
    ], starred=True)
    assert saved["starred"] == 1 and saved["folder"] == "Ideas"
    assert len(saved["blocks"]) == 3
    hits = store.search("camera weekend")
    assert hits and hits[0]["id"] == note["id"]
    # promoting is a separate call the user makes; the note is still there
    assert store.get(note["id"])["title"] == "Weekend in Lisbon"


def test_ics_round_trip() -> None:
    from datetime import UTC, datetime
    start = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
    end = datetime(2026, 12, 8, 16, 0, tzinfo=UTC)
    text = vevent("uid-1", "Design review", start, end)
    parsed = parse_events(text)
    assert parsed[0]["uid"] == "uid-1" and parsed[0]["title"] == "Design review"
    assert parsed[0]["start"].startswith("2026-12-08T15:00")


def test_google_sync_imports_events_and_exports_a_timed_task(manager) -> None:  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "ya", "refresh_token": "rt"})
        if path.endswith("/calendarList"):
            return httpx.Response(200, json={"items": [
                {"id": "primary", "summary": "Home", "primary": True},
                {"id": "pip", "summary": "PIP"},
            ]})
        if request.method == "GET" and path.endswith("/events"):
            return httpx.Response(200, json={"items": [{
                "id": "e1", "summary": "Design review", "etag": "1",
                "start": {"dateTime": "2026-12-08T15:00:00Z"}, "end": {"dateTime": "2026-12-08T16:00:00Z"},
            }]})
        if request.method == "POST" and path.endswith("/calendars"):
            return httpx.Response(200, json={"id": "pip"})
        if request.method in ("POST", "PUT") and "/events" in path:
            return httpx.Response(200, json={"id": "made-1"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404, json={"path": path})

    google = GoogleCalendar(httpx.Client(transport=httpx.MockTransport(handler)))
    sync = CalendarSync(manager.db, _Settings(), manager, google=google)
    sync._store_account("google", "Google", json.dumps(
        {"refresh_token": "rt", "client_id": "cid", "client_secret": ""}),
        [{"id": "primary", "name": "Home", "primary": True}])
    manager.tasks.create_task("Reply to Ana", [{"title": "Write the note", "duration_min": 15}],
                              "2026-12-08", "America/Toronto", start_hhmm="16:00")
    result = sync.sync_all()
    assert result["errors"] == []
    assert result["imported"] == 1
    titles = [e["title"] for e in sync.events_for("2026-12-07", 5)]
    assert "Design review" in titles
    assert result["exported"] == 1
    day = day_items([], [], [], date(2026, 12, 8), manager.tz, sync.events_for("2026-12-08", 1))
    assert any(i["kind"] == 4 and i["title"] == "Design review" for i in day)



def test_a_failing_calendar_backs_off_and_says_why(manager) -> None:  # type: ignore[no-untyped-def]
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(401)

    icloud = ICloudCalendar(httpx.Client(transport=httpx.MockTransport(handler)))
    sync = CalendarSync(manager.db, _Settings(), manager, icloud=icloud)
    clock = {"t": 0.0}
    sync._clock = lambda: clock["t"]
    sync._store_account("icloud", "iCloud", json.dumps({"email": "pat@example.com", "app_password": "x"}),
                        [{"id": "https://caldav.example.com/cal/home/", "name": "Home"}])
    assert sync.sync_all()["errors"] == ["icloud"]
    row = sync.status()["accounts"][0]
    assert row["last_error"].startswith("sign-in refused (HTTP 401) while reading events")
    assert "pat@example.com" not in row["last_error"]
    tried = len(calls)
    clock["t"] = 600.0  # ten minutes later: still waiting, no request at all
    assert sync.sync_all()["errors"] == [] and len(calls) == tried
    clock["t"] = 3601.0  # an hour on: one more try
    sync.sync_all()
    assert len(calls) > tried


def test_icloud_makes_pips_calendar_on_the_accounts_own_server() -> None:
    """iCloud answers reads on caldav.icloud.com but refuses MKCALENDAR there (403): the account's own server
    (the calendar-home-set, e.g. p9-caldav) is where PIP's calendar must be made."""
    made: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url, m = str(request.url), request.method
        if m == "PROPFIND" and url == "https://caldav.icloud.com/":
            return httpx.Response(207, text='<d:multistatus xmlns:d="DAV:"><d:response><d:propstat><d:prop>'
                                  '<d:current-user-principal><d:href>/42/principal/</d:href></d:current-user-principal>'
                                  '</d:prop></d:propstat></d:response></d:multistatus>')
        if m == "PROPFIND" and url.endswith("/42/principal/"):
            return httpx.Response(207, text='<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
                                  '<d:response><d:propstat><d:prop><c:calendar-home-set>'
                                  '<d:href>https://p9-caldav.icloud.com/42/calendars/</d:href></c:calendar-home-set>'
                                  '</d:prop></d:propstat></d:response></d:multistatus>')
        if m == "PROPFIND" and url == "https://p9-caldav.icloud.com/42/calendars/":
            return httpx.Response(207, text='<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
                                  '<d:response><d:href>/42/calendars/home/</d:href><d:propstat><d:prop>'
                                  '<d:displayname>Home</d:displayname><d:resourcetype><d:collection/><c:calendar/>'
                                  '</d:resourcetype></d:prop></d:propstat></d:response></d:multistatus>')
        if m == "MKCALENDAR":
            if not url.startswith("https://p9-caldav.icloud.com/"):
                return httpx.Response(403)
            made.append(url)
            return httpx.Response(201)
        return httpx.Response(404)

    icloud = ICloudCalendar(httpx.Client(transport=httpx.MockTransport(handler)))
    assert [c["id"] for c in icloud.discover("pat@example.com", "x")] == ["https://p9-caldav.icloud.com/42/calendars/home/"]
    url = icloud.ensure_pip("pat@example.com", "x", "https://caldav.icloud.com/42/calendars/")
    assert url.startswith("https://p9-caldav.icloud.com/42/calendars/") and made == [url]


def test_one_calendar_through_two_accounts_lists_each_event_once(manager) -> None:  # type: ignore[no-untyped-def]
    sync = CalendarSync(manager.db, _Settings(), manager)
    ev = {"uid": "u1", "title": "Dentist", "start": "2026-12-09T15:00:00Z", "end": "2026-12-09T16:00:00Z"}
    for _ in range(2):
        aid = sync._store_account("icloud", "pat@example.com", "{}", [{"id": "https://caldav.example.com/home/",
                                                                       "name": "Home"}])
        sync._replace(aid, "https://caldav.example.com/home/", [ev])
    assert [e["title"] for e in sync.events_for("2026-12-09", 1)] == ["Dentist"]

def test_notes_join_the_meeting_graph() -> None:
    meetings = [{
        "id": "m1", "title": "Lisbon holiday", "speakers": [], "summary": None, "started_at": "2026-10-21T10:00:00Z",
        "duration_s": 60, "status": "READY", "archived": 0, "summary_status": "NONE",
    }]
    graph = build_graph(meetings, [], notes=[{"id": "n1", "title": "Lisbon packing", "body": "camera and charger"}])
    kinds = {n["kind"] for n in graph["nodes"]}
    assert "note" in kinds
    assert any(e["kind"] == "mentioned" and e["source"].startswith("note:") for e in graph["edges"])


def test_agenda_question_context_lists_the_day() -> None:
    text = agenda_text([{"label": "Today", "items": [{"hhmm": "10:00", "title": "Design review"}]}])
    assert "Design review" in text and "Today" in text
    old = agenda_text([{"date": "", "label": "Overdue", "items": [{"hhmm": "", "title": "Send the deck", "date": "2026-12-04"}]},
                       {"date": "2026-12-07", "label": "Today", "items": []}])
    assert "not today's" in old and "Send the deck (was due 2026-12-04)" in old
