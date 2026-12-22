"""Loop B: Playwright E2E + visual capture of the desktop app against a live sim_rlcd.

  python tools/verify_desktop_ui.py          # writes artifacts/desktop/<viewport>/*.png + results.json
Uses the system Microsoft Edge (Chromium) so no browser download is needed."""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_stack import ROOT, Stack  # noqa: E402
from e2e_notes import notes_editor  # noqa: E402
from e2e_setup import setup_and_calendar  # noqa: E402
from e2e_updates import updates_settings  # noqa: E402

OUT = ROOT / "artifacts/desktop"
VIEWS = [("today", "/"), ("upcoming", "/upcoming"), ("calendar", "/calendar"), ("notes", "/notes"),
         ("tasks", "/tasks"), ("reminders", "/reminders"), ("voice", "/voice"), ("focus", "/focus"), ("plan", "/plan"),
         ("meetings", "/meetings"), ("meeting_chat", "/meetings/ask"), ("alarms", "/alarms"), ("device", "/device"), ("settings", "/settings")]
VIEWPORTS = [(1440, 900), (900, 700)]
DUMP = "Finish Q3 report, also remind me to call dentist, and set alarm for 3pm"


class Probe:
    def __init__(self, page: Page) -> None:
        self.console: list[str] = []
        self.page_errors: list[str] = []
        self.bad_http: list[str] = []
        page.on("console", lambda m: self.console.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: self.page_errors.append(str(e)))
        page.on("response", lambda r: self.bad_http.append(f"{r.status} {r.url}") if r.status >= 400 else None)

    def reset(self) -> None:
        self.console.clear()
        self.page_errors.clear()
        self.bad_http.clear()


A11Y_JS = """() => {
  const out = {main: !!document.querySelector('main'), nav: !!document.querySelector('nav'), unnamed: []};
  for (const el of document.querySelectorAll('button, input, select, textarea, a[href]')) {
    const name = (el.getAttribute('aria-label') || el.textContent || el.getAttribute('title') || '').trim();
    const labelled = el.id && document.querySelector(`label[for="${el.id}"]`);
    if (!name && !labelled && !el.getAttribute('aria-labelledby')) out.unnamed.push(el.outerHTML.slice(0, 80));
  }
  out.overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth + 1;
  return out;
}"""


def check_view(page: Page, probe: Probe, path: str, shot: Path, results: list[dict]) -> None:  # type: ignore[type-arg]
    probe.reset()
    page.goto(page.url.split("/", 3)[0] + "//" + page.url.split("/", 3)[2] + path)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(600)
    a11y = page.evaluate(A11Y_JS)
    shot.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(shot), full_page=True)
    ok = not (probe.console or probe.page_errors or probe.bad_http or a11y["unnamed"] or a11y["overflow"]
              or not a11y["main"] or not a11y["nav"])
    results.append({"view": path, "shot": str(shot.relative_to(ROOT)), "ok": ok, "console": probe.console[:],
                    "page_errors": probe.page_errors[:], "http": probe.bad_http[:], **a11y})


def flows(page: Page, stack: Stack, base: str) -> list[str]:
    log: list[str] = []
    page.goto(base + "/voice")
    page.fill("#dump-text", DUMP)
    page.get_by_role("button", name="Break it down").click()
    page.get_by_role("button", name="Accept all").wait_for()
    plan = stack.http.get("/api/v1/voice/sessions").json()[0]
    p = json.loads(plan["raw_json"])
    steps = p["active_task"]["steps"]
    assert 3 <= len(steps) <= 6 and steps[0]["is_starter"] and 2 <= steps[0]["duration_min"] <= 5
    assert len(p["parked"]) == 1 and [s["kind"] for s in p["scheduled"]] == ["ALARM"]
    page.get_by_role("button", name="Accept all").click()
    stack.wait(lambda: stack.state()["active_task"], 5, "plan committed")
    log.append("desktop->device: brain dump parsed (steps/starter/parked/alarm) and accepted")
    page.goto(base + "/focus")  # Focus owns the step list and tools; Today shows the step in focus with its dial
    just = page.get_by_role("button", name="Just start: 2 min")
    offered = not (steps[0]["is_starter"] and steps[0]["duration_min"] <= 2)  # a 2-min starter needs no 2-min start
    if offered:
        just.wait_for()  # offered while the task has not begun...
    page.get_by_role("button", name="Start", exact=True).click()
    just.wait_for(state="detached")  # ...and gone once its timer has run
    stack.wait(lambda: stack.http.get("/api/v1/device/diagnostics").json()["diag"]["ui_state"] == "RUNNING", 6,
               "device RUNNING")
    png = stack.http.get("/api/v1/device/framebuffer.png").content
    (OUT / "device_running_fb.png").write_bytes(png)
    log.append("desktop Start -> sim_rlcd RUNNING, framebuffer captured")
    first = stack.state()["active_step_id"]
    stack.http.post("/api/v1/device/simulate-button", json={"button": "BOOT", "gesture": "SHORT"})
    page.get_by_text("Step done").first.wait_for(timeout=6000)  # live WS update, no reload
    st = {s["id"]: s for s in stack.state()["active_task"]["steps"]}
    assert st[first]["status"] == "COMPLETED"
    log.append("device BOOT click -> step completed in SQLite -> desktop updated live")
    page.get_by_role("button", name="Start next step").click()
    n = len(stack.state()["active_task"]["steps"])
    stack.http.post("/api/v1/device/simulate-button", json={"button": "BOOT", "gesture": "HOLD", "hold_ms": 1300})
    page.get_by_text("(second half)").first.wait_for(timeout=6000)
    assert len(stack.state()["active_task"]["steps"]) == n + 1
    log.append("device BOOT hold -> rescue split visible on desktop, zero lost duration")
    page.goto(base + "/")
    strip = page.get_by_label("Now focusing", exact=True)
    strip.get_by_label("Time remaining").wait_for()
    assert strip.get_by_role("link", name="Open Focus").count() == 1
    assert page.get_by_role("button", name="Complete step").count() == 0  # the full controls live on Focus only
    assert page.get_by_label("Time remaining").count() == 1
    log.append("today: Now focusing card (dial with time left + Open Focus), one timer per page")
    page.locator('button[aria-keyshortcuts="/"]').click()  # Ask Pipsphere lives in the dock (bottom right); on Today it holds the day chat
    page.fill("#ask-day-input", "unsaved thought survives")
    rev = stack.state()["revision"]
    step_id = stack.state()["active_step_id"]
    stack.stop_sim()
    page.get_by_text("Standalone / Disconnected").wait_for(timeout=4500)
    assert page.input_value("#ask-day-input") == "unsaved thought survives"
    page.screenshot(path=str(OUT / "1440x900/disconnected_today.png"), full_page=True)
    log.append("sim stopped -> calm Standalone banner within 4 s, form input preserved")
    stack.start_sim(offline_events=f"STEP_COMPLETE:{step_id}")
    stack.wait(lambda: stack.state()["revision"] > rev and {s["id"]: s for s in
               stack.state()["active_task"]["steps"]}[step_id]["status"] == "COMPLETED", 12, "offline reconcile")
    log.append("sim restarted with queued STEP_COMPLETE -> reconciled, revision incremented")
    page.fill("#ask-day-input", "")
    page.get_by_role("dialog", name="Ask Pipsphere").get_by_role("button", name="Close").click()
    log += calendar_drag(page, stack, base)
    log += today_drag(page, stack, base)
    log += focus_edit(page, stack, base)
    log += tasks_board(page, stack, base)
    log += reminders_links(page, stack, base)  # Reminders page + every item opening in its home tab
    log += upcoming_flow(page, stack, base)
    log += meeting_review(page, stack, base)
    log += review_rituals(page, stack, base)
    log += notes_editor(page, stack, base)  # Notes: blocks, links, mentions, drag, search, voice note (e2e_notes.py)
    log += updates_settings(page, stack, base, OUT / "1440x900")  # Updates & help, error report (e2e_updates.py)
    log += setup_and_calendar(page, stack, base, OUT / "1440x900")  # first-run setup, calendar by link (e2e_setup.py)
    return log


def calendar_drag(page: Page, stack: Stack, base: str) -> list[str]:
    """Outlook-style editing: drag a block one hour later, then drag its bottom edge 30 minutes longer."""
    from datetime import date, timedelta
    day = (date.today() + timedelta(days=1)).isoformat()
    t = stack.http.post("/api/v1/tasks", json={"title": "Drag me", "target_date": day, "start_hhmm": "10:00",
                                               "steps": [{"title": "Drive to the bank", "duration_min": 30}]}).json()
    page.goto(base + "/calendar")
    block = page.get_by_role("button", name="Drag me, ", exact=False).first
    block.wait_for()
    page.wait_for_timeout(300)  # the grid opens scrolled to "now": bring the block into view first
    block.scroll_into_view_if_needed()
    box = block.bounding_box()
    assert box
    x, y = box["x"] + box["width"] / 2, box["y"] + 12
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + 20, steps=3)
    page.mouse.move(x, y + 56, steps=5)  # 56 px = 1 hour (TimeGrid HOUR_PX)
    page.mouse.up()
    stack.wait(lambda: stack.http.get(f"/api/v1/tasks?date_from={day}&date_to={day}").json()[0]["start_hhmm"] == "11:00",
               5, "task moved to 11:00")
    block = page.get_by_role("button", name="Drag me, ", exact=False).first
    page.wait_for_timeout(400)
    block.scroll_into_view_if_needed()
    box = block.bounding_box()
    assert box
    bx, by = box["x"] + box["width"] / 2, box["y"] + box["height"] - 2
    page.mouse.move(bx, by)
    page.mouse.down()
    page.mouse.move(bx, by + 10, steps=2)
    page.mouse.move(bx, by + 22, steps=4)  # 22 px = 30 min
    page.mouse.up()
    stack.wait(lambda: next(i for i in stack.http.get(f"/api/v1/calendar?start={day}&days=1").json()[0]["items"]
                            if i["id"] == t["id"])["duration_min"] == 60, 5, "task resized to 60 min")
    page.screenshot(path=str(OUT / "1440x900/calendar_dragged.png"), full_page=True)
    # click the block: the editor opens beside the grid, both on screen at once (no scrolling to the bottom)
    page.get_by_role("button", name="Drag me, ", exact=False).first.scroll_into_view_if_needed()
    page.get_by_role("button", name="Drag me, ", exact=False).first.click()
    editor = page.get_by_label("Edit Drag me", exact=True)
    editor.wait_for()
    vh = page.viewport_size["height"] if page.viewport_size else 900
    eb, gb = editor.bounding_box(), page.get_by_role("button", name="Drag me, ", exact=False).first.bounding_box()
    assert eb and gb and eb["y"] + eb["height"] <= vh and 0 <= gb["y"] < vh, (eb, gb)
    assert eb["x"] > gb["x"] + gb["width"], "editor should sit beside the grid"
    page.screenshot(path=str(OUT / "1440x900/calendar_editing.png"))
    editor.get_by_label("Time").fill("12:30")
    editor.get_by_role("button", name="Save").click()
    stack.wait(lambda: stack.http.get(f"/api/v1/tasks?date_from={day}&date_to={day}").json()[0]["start_hhmm"] == "12:30",
               5, "task moved to 12:30 from the side editor")
    stack.http.delete(f"/api/v1/tasks/{t['id']}")
    return ["calendar: block dragged 10:00 -> 11:00 and resized 30 -> 60 min by its edge",
            "calendar: clicked block opens the editor beside the grid (both in view), time saved from there"]


def today_drag(page: Page, stack: Stack, base: str) -> list[str]:
    """Today page: drag a task to Tomorrow, from there onto Parked tangents, and back onto Today (resumes)."""
    from datetime import date, timedelta
    today, tomorrow = date.today().isoformat(), (date.today() + timedelta(days=1)).isoformat()
    t = stack.http.post("/api/v1/tasks", json={"title": "Drag across days", "target_date": today,
                                               "steps": [{"title": "Open the reading report", "duration_min": 5}]}).json()
    # Tomorrow sits under Parked in the Later panel: with a task in focus it is below a 900 px window, and a scripted
    # drag can't scroll the page the way a person's does near the edge. A tall window keeps both in view.
    page.set_viewport_size({"width": 1440, "height": 1500})
    page.goto(base + "/")
    today_card, tomorrow_card = page.get_by_label("Today", exact=True), page.get_by_label("Tomorrow", exact=True)
    parked_card = page.get_by_label("Parked tangents", exact=True)
    today_card.get_by_text("Drag across days").wait_for()
    today_card.get_by_test_id("agenda-row").filter(has_text="Drag across days").drag_to(tomorrow_card)
    stack.wait(lambda: stack.http.get(f"/api/v1/tasks?date_from={tomorrow}&date_to={tomorrow}").json()
               and any(x["id"] == t["id"] for x in stack.http.get(f"/api/v1/tasks?date_from={tomorrow}&date_to={tomorrow}").json()),
               5, "task dragged to tomorrow")
    tomorrow_card.get_by_text("Drag across days").wait_for()
    tomorrow_card.get_by_test_id("agenda-row").filter(has_text="Drag across days").drag_to(parked_card)
    stack.wait(lambda: any(p.get("task_id") == t["id"] for p in stack.state()["parked"]), 5, "task dragged to parked")
    parked_card.get_by_text("Drag across days", exact=True).wait_for()
    page.screenshot(path=str(OUT / "1440x900/today_dragged_to_parked.png"), full_page=True)
    parked_card.get_by_test_id("parked-row").filter(has_text="Drag across days").drag_to(today_card)
    stack.wait(lambda: any(x["id"] == t["id"] for x in stack.state()["tasks"]), 5, "parked task resumed today")
    stack.http.delete(f"/api/v1/tasks/{t['id']}")
    page.set_viewport_size({"width": 1440, "height": 900})
    return ["today: task dragged Today -> Tomorrow -> Parked tangents -> back to Today (resumed with its steps)"]


def focus_edit(page: Page, stack: Stack, base: str) -> list[str]:
    """Focus page: the task's scheduled time shows, the task and a step are renamed in place, a step is added by hand
    and removed again. The task's name and time are put back afterwards."""
    task = stack.state()["active_task"]
    assert task, "a task is in focus"
    tid, title, n = task["id"], task["title"], len(task["steps"])
    stack.http.patch(f"/api/v1/tasks/{tid}", json={"start_hhmm": "15:30", "target_date": task["target_date"]})
    page.goto(base + "/focus")
    page.get_by_text("Scheduled", exact=False).first.wait_for()
    page.get_by_role("button", name=f"Task name: {title}. Rename").click()
    page.get_by_label("Task name", exact=True).fill("Quarterly report draft")
    page.keyboard.press("Enter")
    stack.wait(lambda: stack.state()["active_task"]["title"] == "Quarterly report draft", 5, "task renamed")
    page.get_by_label("New step name").fill("Check the totals")
    page.get_by_label("Minutes for the new step").fill("6")
    page.get_by_role("button", name="Add step", exact=True).click()
    stack.wait(lambda: len(stack.state()["active_task"]["steps"]) == n + 1, 5, "step added")
    assert stack.state()["active_task"]["steps"][-1]["duration_min"] == 6
    page.get_by_role("button", name="Step name: Check the totals. Rename").click()
    page.get_by_label("Step name", exact=True).fill("Check the totals twice")
    page.keyboard.press("Enter")
    stack.wait(lambda: stack.state()["active_task"]["steps"][-1]["title"] == "Check the totals twice", 5, "step renamed")
    page.screenshot(path=str(OUT / "1440x900/focus_edited.png"), full_page=True)
    page.get_by_role("button", name="Remove Check the totals twice").click()
    stack.wait(lambda: len(stack.state()["active_task"]["steps"]) == n, 5, "step removed")
    stack.http.patch(f"/api/v1/tasks/{tid}", json={"title": title, "start_hhmm": ""})
    return ["focus: scheduled time shown, task and step renamed in place, a step added by hand (6 min) and removed"]


def tasks_board(page: Page, stack: Stack, base: str) -> list[str]:
    """Tasks page: a task made in the right panel (description, tag, no AI), dragged on the board from To do to In
    progress, opened from Today by its name, and found in its folder from the sidebar. Cleaned up afterwards."""
    page.goto(base + "/tasks")
    page.evaluate("localStorage.removeItem('pip.tasks.view')")
    page.goto(base + "/tasks")
    page.get_by_role("button", name="Add task").first.click()
    page.get_by_role("button", name="Cancel").wait_for()  # the panel's form is the fresh "new" one (it remounts)
    page.locator("#nt-title").fill("Plant the tulips")
    page.locator("#nt-note").fill("Bulbs are in the shed.")
    page.locator("#nt-tags").click()  # TagInput: a closed "Add a tag" button carries the id until clicked, then the input does
    page.locator("#nt-tags").fill("garden")
    page.keyboard.press("Enter")
    page.get_by_label("Break into steps with AI").uncheck()
    page.get_by_role("button", name="Create task").click()

    def made() -> dict | None:  # type: ignore[type-arg]
        return next((t for t in stack.http.get("/api/v1/tasks").json() if t["title"] == "Plant the tulips"), None)
    stack.wait(lambda: made() is not None, 5, "task created from the panel")
    t = made() or {}
    assert t["source"] == "manual" and t["note"] == "Bulbs are in the shed." and [x["name"] for x in t["tags"]] == ["garden"]
    page.get_by_label("Task: Plant the tulips").wait_for()
    page.get_by_role("tab", name="Board").click()
    card = page.get_by_test_id("board-todo").get_by_test_id("task-row").filter(has_text="Plant the tulips")
    card.drag_to(page.get_by_test_id("board-doing"))
    stack.wait(lambda: (made() or {}).get("board") == "doing", 5, "task dragged to In progress")
    page.get_by_test_id("board-doing").get_by_text("Plant the tulips").wait_for()
    page.screenshot(path=str(OUT / "1440x900/tasks_board.png"), full_page=True)
    # Today: the name opens the task in Tasks with its panel
    page.goto(base + "/")
    page.get_by_role("button", name="Plant the tulips", exact=True).click()
    page.wait_for_url(f"**/tasks?open={t['id']}")
    page.get_by_label("Task: Plant the tulips").wait_for()
    # its folder's page lists it (folders are no longer in the main sidebar: the Notes page keeps them)
    f = stack.http.post("/api/v1/folders", json={"name": "Garden"}).json()
    stack.http.patch(f"/api/v1/tasks/{t['id']}", json={"folder_id": f["id"]})
    page.goto(base + "/tasks")
    page.get_by_role("heading", name="Tasks").first.wait_for()
    assert page.get_by_role("link", name="Garden").count() == 0
    page.goto(base + f"/folders/{f['id']}")
    page.get_by_label("Tasks", exact=True).get_by_test_id("folder-task").filter(has_text="Plant the tulips").wait_for()
    page.screenshot(path=str(OUT / "1440x900/folder_page.png"), full_page=True)
    stack.http.delete(f"/api/v1/tasks/{t['id']}")
    stack.http.delete(f"/api/v1/folders/{f['id']}")
    page.evaluate("localStorage.removeItem('pip.tasks.view')")
    return ["tasks: made in the panel (description + tag), dragged To do -> In progress on the board, opened from Today,"
            " listed on its folder page (no folders in the sidebar)"]


def reminders_links(page: Page, stack: Stack, base: str) -> list[str]:
    """Reminders page (design audit): a reminder made in its panel (note + tag), then opened in its home tab from
    Today, the Calendar's day panel, a folder page and search (Ctrl+K); an alarm deep link opens its editor; ticked
    done from the editor. Light and dark screenshots of the page. Cleaned up afterwards."""
    today = time.strftime("%Y-%m-%d")
    page.goto(base + "/reminders")
    page.get_by_role("button", name="New reminder").first.click()
    page.locator("#nr-title").fill("Water the ferns")
    page.locator("#nr-time").fill("23:30")
    page.locator("#nr-note").fill("The big pot too")
    page.locator("#nr-tags").click()  # TagInput opens on click (see tasks_board)
    page.locator("#nr-tags").fill("garden")
    page.keyboard.press("Enter")  # commits the tag; must not submit the form
    page.wait_for_url("**/reminders?open=new")
    # the form is not remounted when the URL moves to ?open=new: what was typed stays
    assert page.locator("#nr-title").input_value() == "Water the ferns"
    assert page.get_by_role("button", name="Remove tag garden").count() == 1
    page.get_by_role("button", name="Create reminder").click()

    def made() -> dict | None:  # type: ignore[type-arg]
        return next((r for r in stack.http.get("/api/v1/reminders").json() if r["title"] == "Water the ferns"), None)
    stack.wait(lambda: made() is not None, 5, "reminder created from the panel")
    r = made() or {}
    assert r["note"] == "The big pot too" and [t["name"] for t in r["tags"]] == ["garden"], r
    rid = r["id"]
    page.get_by_label("Reminder: Water the ferns").wait_for()
    page.get_by_test_id("reminder-row").filter(has_text="Water the ferns").wait_for()
    page.screenshot(path=str(OUT / "1440x900/reminders.png"), full_page=True)
    page.evaluate("localStorage.setItem('pip-theme', 'dark')")
    page.reload()
    page.get_by_label("Reminder: Water the ferns").wait_for()
    page.screenshot(path=str(OUT / "1440x900/reminders_dark.png"), full_page=True)
    page.evaluate("localStorage.removeItem('pip-theme')")
    # Today: the name opens it in Reminders
    page.goto(base + "/")
    page.get_by_role("button", name="Water the ferns", exact=True).first.click()
    page.wait_for_url(f"**/reminders?open={rid}")
    page.get_by_label("Reminder: Water the ferns").wait_for()
    # the Calendar's day panel: the row's link to its home tab
    page.goto(base + f"/calendar?date={today}")
    page.get_by_role("button", name="Show the day's list").click()  # the side panel opens only when asked
    row = page.get_by_label("Items on this day").locator("li").filter(has_text="Water the ferns")
    row.hover()
    row.get_by_role("button", name="Open Water the ferns in Reminders").click()
    page.wait_for_url(f"**/reminders?open={rid}")
    # a folder page lists it and opens it in Reminders
    f = stack.http.post("/api/v1/folders", json={"name": "Balcony"}).json()
    stack.http.patch(f"/api/v1/reminders/{rid}", json={"folder_id": f["id"]})
    page.goto(base + f"/folders/{f['id']}")
    page.get_by_test_id("folder-reminder").filter(has_text="Water the ferns").click()
    page.wait_for_url(f"**/reminders?open={rid}")
    # search from anywhere
    page.goto(base + "/settings")
    page.get_by_role("button", name="Open search").wait_for()  # the shell (and its Ctrl+K listener) is up
    page.keyboard.press("Control+k")
    page.get_by_role("textbox", name="Search everything").fill("ferns")
    page.get_by_test_id("search-hit").first.wait_for()
    page.keyboard.press("Enter")
    page.wait_for_url(f"**/reminders?open={rid}")
    page.get_by_label("Reminder: Water the ferns").get_by_role("button", name="Mark done").click()
    stack.wait(lambda: (made() or {}).get("done") == 1, 5, "reminder ticked done in its editor")
    # an alarm's deep link opens it in the editor
    a = stack.http.post("/api/v1/alarms", json={"title": "Stretch break", "local_hhmm": "23:45", "schedule_kind": "RECURRING",
                                                "rrule_days": "MO,TU,WE,TH,FR,SA,SU", "audio_mode": "CHIME"}).json()
    page.goto(base + f"/alarms?open={a['id']}")
    page.get_by_label("Edit alarm").wait_for()
    assert page.locator("#al-title").input_value() == "Stretch break"
    page.locator("[data-testid='alarm-row'].lit").first.wait_for()  # the next alarm is the lit row
    page.screenshot(path=str(OUT / "1440x900/alarms_open.png"), full_page=True)
    stack.http.delete(f"/api/v1/alarms/{a['id']}")
    stack.http.delete(f"/api/v1/reminders/{rid}")
    stack.http.delete(f"/api/v1/folders/{f['id']}")
    return [("reminders: made in the panel (note + tag), opened in Reminders from Today, the Calendar day panel, a folder"
             " and search (Ctrl+K), ticked done in its editor; an alarm deep link opens its editor")]


def meeting_review(page: Page, stack: Stack, base: str) -> list[str]:
    """Two Piper voices -> imported recording -> real Whisper + speaker detection -> name a speaker in the UI."""
    import io
    import wave
    lines = [("en_GB-jenny_dioco-medium", "Good morning. Let's go through the launch checklist together."),
             ("en_US-ryan-medium", "Sure. The landing page is finished and the emails are scheduled for Monday."),
             ("en_GB-jenny_dioco-medium", "Great. Did legal approve the new pricing table yet?"),
             ("en_US-ryan-medium", "Not yet, I will chase them this afternoon and report back tomorrow.")]
    pcm = b""
    for voice, text in lines:
        r = stack.http.get("/api/v1/speech/say.wav", params={"text": text, "voice": voice}, timeout=60)
        if r.status_code != 200:
            return ["meetings: skipped (Piper voices not available)"]
        with wave.open(io.BytesIO(r.content)) as w:
            pcm += w.readframes(w.getnframes()) + bytes(16000)  # 0.5 s pause between turns
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    mid = stack.http.post("/api/v1/meetings/import?filename=launch.wav&title=Launch%20check", content=out.getvalue(),
                          timeout=60).json()["id"]
    stack.wait(lambda: stack.http.get(f"/api/v1/meetings/{mid}").json()["status"] in ("READY", "FAILED"), 240,
               "meeting transcribed")
    m = stack.http.get(f"/api/v1/meetings/{mid}").json()
    assert m["status"] == "READY", m.get("error")
    assert len(m["speakers"]) == 2, [s["name"] for s in m["speakers"]]
    page.goto(base + "/meetings")
    page.get_by_role("button", name="Launch check", exact=False).first.click()
    page.get_by_role("button", name="Speakers", exact=False).click()  # the speakers dialog
    page.get_by_label("Name for Speaker 01").fill("Priya")
    page.get_by_label("Name for Speaker 01").press("Enter")
    stack.wait(lambda: any(s["name"] == "Priya" for s in stack.http.get(f"/api/v1/meetings/{mid}").json()["speakers"]),
               5, "speaker renamed")
    page.get_by_label("Name for Priya").wait_for()  # the dialog reloaded with the new name
    page.keyboard.press("Escape")
    assert stack.http.get(f"/api/v1/meetings/{mid}").json()["summary_status"] == "NONE"  # never by itself (ADR-062)
    page.get_by_role("button", name="Generate note", exact=True).click()
    stack.wait(lambda: stack.http.get(f"/api/v1/meetings/{mid}").json()["summary_status"] == "READY", 30,
               "summarised on this PC when asked")
    page.get_by_text("Summary by this PC").wait_for()
    # another summary format (Template menu): only the format step reruns, the sections appear, action items stay
    page.get_by_role("button", name="Standard").click()
    page.get_by_role("menuitem", name="Daily stand-up").click()
    page.get_by_text("Per person", exact=True).wait_for(timeout=30000)
    page.get_by_label("Search all meetings or ask a question").fill("Who is sending the Q3 budget?")
    page.get_by_role("button", name="Ask", exact=True).click()
    # the question opens a conversation on its own page (no meeting beside it), saved as a chat under Recent;
    # a follow-up carries the earlier turn
    ask = page.get_by_role("region", name="Ask your meetings")
    ask.get_by_text("Answered by this PC").wait_for()
    page.wait_for_url("**/meetings/ask/chat*")
    assert page.locator("#meetings-panel-list").count() == 0, "the meeting view is not shown beside the chat"
    ask.get_by_label("Ask a follow-up question").fill("And by when?")
    ask.get_by_label("Ask a follow-up question").press("Enter")
    ask.get_by_text("Answered by this PC").nth(1).wait_for()
    chat_id = page.url.rsplit("/", 1)[-1]
    chat = stack.http.get(f"/api/v1/chats/{chat_id}").json()
    assert chat["kind"] == "meeting" and [ln["who"] for ln in chat["lines"]] == ["you", "pip", "you", "pip"], chat
    assert chat["lines"][1]["sources"] and chat["lines"][1]["sources"][0]["meeting_id"] == mid, chat["lines"][1]
    # copy one answer, then the whole conversation (read back from the clipboard)
    ask.get_by_role("button", name="Copy this answer").first.click()
    clip = page.evaluate("navigator.clipboard.readText()")
    assert clip.startswith(chat["lines"][1]["text"]) and "Sources: Launch check" in clip, clip
    ask.get_by_role("button", name="Copy the whole conversation").click()
    clip = page.evaluate("navigator.clipboard.readText()")
    assert "You: Who is sending the Q3 budget?" in clip and "You: And by when?" in clip and clip.count("Pipsphere: ") == 2, clip
    page.screenshot(path=str(OUT / "1440x900/meeting_ask.png"), full_page=True)
    # Recent: back to the meetings, then the chat reopens from the sidebar - the conversation only
    ask.get_by_role("button", name="Meetings", exact=True).click()
    page.wait_for_url("**/meetings")
    page.keyboard.press("Control+b")  # the rail widens: Recent sits in its folded "Pinned and recent" list (ADR-069)
    fold = page.get_by_role("button", name="Pinned and recent")
    if fold.get_attribute("aria-expanded") != "true":
        fold.click()
    page.get_by_title("Meetings · Who is sending the Q3 budget?").click()
    page.wait_for_url(f"**/meetings/ask/{chat_id}")
    ask.get_by_text("And by when?").wait_for()
    page.keyboard.press("Control+b")
    assert page.get_by_role("tabpanel", name="List").count() == 0
    # a source opens the meeting at that moment
    ask.get_by_role("button", name="Launch check", exact=False).first.click()
    page.wait_for_url("**/meetings")
    page.get_by_text("Summary by this PC").wait_for()
    page.screenshot(path=str(OUT / "1440x900/meeting_review.png"), full_page=True)
    page.get_by_role("button", name="Recording", exact=True).click()  # Recording menu -> Transcribe again
    page.get_by_role("menuitem", name="Transcribe again", exact=False).click()
    page.get_by_label("Speech model").wait_for()
    page.get_by_role("button", name="Cancel").click()
    # Recording menu -> Trim the recording…: the meeting "started" after the first line and "ended" before the last;
    # the lines kept move to the new start; then undo the trim
    import math
    start, end = math.ceil(m["segments"][0]["end_s"]), int(m["segments"][-1]["start_s"])
    page.get_by_role("button", name="Recording", exact=True).click()
    page.get_by_role("menuitem", name="Trim the recording", exact=False).click()
    for edge, sec in (("started", start), ("ended", end)):
        for unit, v in (("hours", 0), ("minutes", sec // 60), ("seconds", sec % 60)):
            page.get_by_label(f"The meeting {edge} at {unit}", exact=True).fill(str(v))
    page.get_by_text("takes off the first", exact=False).wait_for()
    page.get_by_text("Last line kept").wait_for()
    page.screenshot(path=str(OUT / "1440x900/meeting_trim.png"))
    page.get_by_role("button", name="Trim", exact=True).click()

    def now() -> dict:  # type: ignore[type-arg]
        return stack.http.get(f"/api/v1/meetings/{mid}").json()  # type: ignore[no-any-return]
    stack.wait(lambda: (x := now())["status"] == "READY" and not x["trimming"] and x["trimmed"]["end_s"] > 0, 30, "recording trimmed")
    cut = now()
    assert len(cut["segments"]) == len(m["segments"]) - 2 and cut["duration_s"] == end - start, (len(cut["segments"]), cut["duration_s"])
    assert cut["segments"][0]["start_s"] < 1.0, cut["segments"][0]  # moved to the new start
    assert any(s["name"] == "Priya" for s in cut["speakers"])
    page.get_by_text("set aside)", exact=False).wait_for()
    page.get_by_role("button", name="Recording", exact=True).click()
    page.get_by_role("menuitem", name="Undo the trim", exact=False).click()
    stack.wait(lambda: (x := now())["status"] == "READY" and x["trimmed"] == {"start_s": 0, "end_s": 0}
               and x["summary_status"] == "READY", 240, "trim undone and transcribed again (the summary is kept)")
    back = now()
    assert len(back["segments"]) == len(m["segments"]) and back["started_at"] == m["started_at"]
    # Graph tab: the meeting, its summary and Priya are nodes; meeting -> transcript, summary, person -> back to the list
    page.get_by_role("button", name="More").click()
    page.get_by_role("menuitem", name="Show in graph").click()
    page.get_by_role("tab", name="Graph", selected=True).wait_for()
    page.get_by_label("Transcript", exact=True).get_by_text("pricing", exact=False).first.wait_for()
    page.get_by_role("button", name="Summary", exact=True).click()
    page.get_by_text("Summary by this PC").wait_for()
    page.get_by_label("Find a meeting, person or topic").fill("Priya")
    page.get_by_label("Find a meeting, person or topic").press("Enter")
    page.get_by_text("In 1 meeting").wait_for()
    page.screenshot(path=str(OUT / "1440x900/meeting_graph.png"))
    page.locator("#meetings-panel-graph").get_by_role("button", name="Launch check", exact=False).first.click()
    page.get_by_role("button", name="Open meeting").click()
    page.get_by_role("tab", name="List", selected=True).wait_for()
    # folders (ADR-076): file the meeting into a new one, open it, and the question stays inside it
    page.get_by_role("button", name="Move meetings to a folder").click()
    page.get_by_role("checkbox", name="Launch check", exact=False).click()
    page.get_by_role("button", name="Move to").click()
    page.get_by_role("option", name="New folder", exact=False).click()
    page.get_by_label("Name of the new folder").fill("Studio")
    page.screenshot(path=str(OUT / "1440x900/meeting_folders.png"))
    page.get_by_role("button", name="Move 1", exact=True).click()
    stack.wait(lambda: bool(stack.http.get(f"/api/v1/meetings/{mid}").json()["folder_id"]), 5, "meeting filed")
    fid = stack.http.get(f"/api/v1/meetings/{mid}").json()["folder_id"]
    page.locator("#mr-folder").get_by_text("Studio", exact=True).wait_for()  # its own page names the new folder
    page.get_by_role("button", name="Folder of meetings").click()
    page.get_by_role("option", name="No folder", exact=False).click()
    assert page.get_by_role("navigation", name="All meetings").get_by_text("Launch check").count() == 0
    page.get_by_role("button", name="Folder of meetings").click()
    page.get_by_role("option", name="Studio (1)").click()
    page.get_by_role("button", name="Move meetings to a folder").click()  # a dialog stays open while its menu is used
    page.get_by_role("button", name="Move to").click()
    page.get_by_role("option", name="Studio", exact=True).click()
    page.get_by_role("button", name="Cancel", exact=True).click()
    page.get_by_role("navigation", name="All meetings").get_by_text("Launch check").wait_for()
    page.get_by_label("Search the meetings in Studio or ask a question").fill("Who approves the pricing table?")
    page.screenshot(path=str(OUT / "1440x900/meeting_folder_open.png"))
    page.get_by_role("button", name="Ask", exact=True).click()
    page.wait_for_url("**/meetings/ask/chat*")
    ask.get_by_text("Only meetings in Studio", exact=False).wait_for()
    page.screenshot(path=str(OUT / "1440x900/meeting_folder_ask.png"))
    cid = page.url.split("?")[0].rsplit("/", 1)[-1]
    assert stack.http.get(f"/api/v1/chats/{cid}").json()["folder"] == fid
    page.goto(f"{base}/folders/{fid}")
    page.get_by_test_id("folder-meeting").wait_for()
    page.screenshot(path=str(OUT / "1440x900/folder_with_meeting.png"))
    stack.http.delete(f"/api/v1/folders/{fid}")
    md = stack.http.get(f"/api/v1/meetings/{mid}/export?format=md").text
    assert "**Priya**" in md and "pricing" in md.lower()
    stack.http.delete(f"/api/v1/meetings/{mid}")
    for v in stack.http.get("/api/v1/voices").json():
        if v["name"] == "Priya":
            stack.http.delete(f"/api/v1/voices/{v['id']}")
    return [("meetings: imported 2-voice recording -> Whisper transcript with 2 speakers -> named in the UI -> "
             "summarised on this PC (fake local AI) -> stand-up format -> question + follow-up answered, saved under "
             "Recent, answer and conversation copied, reopened from Recent, source opened -> filed in a folder, asked inside it -> trimmed at both ends and "
             "undone -> graph: transcript, summary, person, "
             "back to the list -> exported")]


def review_rituals(page: Page, stack: Stack, base: str) -> list[str]:
    """A 2-minute starter on the Focus timer and a parked thought for the inbox, both through the API (Just start only
    shows before a task begins), then Plan: the pace without streaks, a parked note let go and another put on
    tomorrow with the Tomorrow key (it becomes a task in tomorrow's lane)."""
    task = stack.state()["active_task"]
    assert task, "a task is in focus"
    page.goto(base + "/focus")
    stack.http.post("/api/v1/review/unstick/starter", json={})
    def on_timer() -> str:  # the step on the timer ("" while the click is still on its way)
        st = stack.state()
        return next((s["title"] for s in (st["active_task"] or {}).get("steps", []) if s["id"] == st["active_step_id"]), "")
    stack.wait(lambda: on_timer().startswith("Just start:"), 5, "2-minute starter on the timer")
    st = stack.state()
    cur = next(s for s in st["active_task"]["steps"] if s["id"] == st["active_step_id"])
    assert cur["duration_min"] == 2 and st["timer"]["state"] == "RUNNING"
    stack.http.post("/api/v1/review/unstick/capture", json={"text": "Look up train times"})  # for the weekly inbox below
    stack.wait(lambda: any(p["title"] == "Look up train times" for p in stack.state()["parked"]), 5, "thought parked")
    page.screenshot(path=str(OUT / "1440x900/focus_starter.png"), full_page=True)
    stack.http.post(f"/api/v1/steps/{cur['id']}/complete")  # the starter is done: a finished step for Progress

    page.goto(base + "/plan")  # Plan (ADR-072): the pace, everything without a day, the week's lanes
    page.get_by_test_id("plan-pace").wait_for()
    assert not any(w in page.get_by_test_id("plan-pace").inner_text().lower() for w in ("streak", "missed", "broke"))
    gone = page.locator('[data-testid="plan-row"]', has_text="Look up train times")
    gone.hover()  # a row's keys show on hover
    gone.get_by_role("button", name="Let go of Look up train times").click()
    stack.wait(lambda: all(p["title"] != "Look up train times" for p in stack.state()["parked"]), 5, "parked note let go")
    stack.http.post("/api/v1/review/unstick/capture", json={"text": "Phone the plumber"})
    row = page.locator('[data-testid="plan-row"]', has_text="Phone the plumber")
    row.hover()
    row.get_by_role("button", name="Plan Phone the plumber for tomorrow").click()
    tomorrow = page.locator('[data-testid="plan-lane"]').nth(1)
    tomorrow.get_by_text("Phone the plumber").wait_for()
    made = next(t for t in stack.http.get("/api/v1/tasks").json() if t["title"] == "Phone the plumber")
    assert made["target_date"] == tomorrow.get_attribute("data-day")  # a parked note became a task on that day
    page.screenshot(path=str(OUT / "1440x900/plan.png"), full_page=True)
    stack.http.delete(f"/api/v1/tasks/{made['id']}")
    return ["focus: Just start: 2 min offered before the task begins, hidden after; 2-minute starter on the timer",
            "plan: pace without streaks, a parked note let go, another planned for tomorrow from the backlog"]


def upcoming_empty(page: Page, base: str) -> None:
    """Upcoming with nothing planned: the encouraging empty state, not an empty list."""
    page.goto(base + "/upcoming")
    page.get_by_test_id("upcoming-empty").wait_for()
    page.screenshot(path=str(OUT / "1440x900/upcoming_empty.png"), full_page=True)


def upcoming_flow(page: Page, stack: Stack, base: str) -> list[str]:
    """Upcoming: overdue first, tag filter and search, quick add for tomorrow, a done tick with Undo, snooze by button
    and by key, a drag onto another day, a row opening its home tab; screenshots in light and dark."""
    from datetime import date, timedelta
    d0 = date.today()
    today, tomorrow = d0.isoformat(), (d0 + timedelta(days=1)).isoformat()
    next_monday = (d0 + timedelta(days=7 - d0.weekday())).isoformat()
    h = stack.http
    seed = h.post("/api/v1/tasks", json={"title": "Water the tomato seedlings", "target_date": today,
                                         "note": "Only the small pots\nThe big ones were done on Sunday",
                                         "tags": ["Garden"]}).json()
    drill = h.post("/api/v1/tasks", json={"title": "Return the borrowed drill",
                                          "target_date": (d0 - timedelta(days=2)).isoformat(), "tags": ["Errands"]}).json()
    bike = h.post("/api/v1/reminders", json={"title": "Call the bike shop", "due_local": f"{tomorrow}T10:00:00",
                                             "note": "Ask about the brake pads"}).json()

    def day_of(item_id: str) -> str:
        for g in h.get("/api/v1/agenda/upcoming?days=30").json()["groups"]:
            for i in g["items"]:
                if i["id"] == item_id:
                    return i.get("date") or g["date"]
        return ""

    page.goto(base + "/upcoming")
    page.get_by_test_id("upcoming-row").first.wait_for()
    overdue, today_panel = page.get_by_test_id("upcoming-overdue"), page.get_by_test_id("upcoming-today")
    overdue.get_by_text("Return the borrowed drill").wait_for()
    today_panel.get_by_text("Only the small pots").wait_for()  # the note's first line, under the row
    assert page.locator("[data-testid='upcoming-row'].lit").count() <= 1  # one lit row: the next timed item
    rows = page.get_by_test_id("upcoming-row")
    # the light screenshot with everything on it, then the same page at night
    page.screenshot(path=str(OUT / "1440x900/upcoming_light.png"), full_page=True)
    page.evaluate("localStorage.setItem('pip-theme', 'dark')")
    page.reload()
    page.get_by_test_id("upcoming-row").first.wait_for()
    page.screenshot(path=str(OUT / "1440x900/upcoming_dark.png"), full_page=True)
    page.evaluate("localStorage.removeItem('pip-theme')")
    page.reload()
    page.get_by_test_id("upcoming-row").first.wait_for()

    page.get_by_role("button", name="Show tag").click()
    page.get_by_role("option", name="#Garden").click()
    stack.wait(lambda: rows.count() == 1, 3, "tag filter")
    assert "tomato" in rows.first.inner_text()
    page.get_by_role("button", name="Show tag").click()
    page.get_by_role("option", name="All tags").click()
    page.keyboard.press("/")
    page.keyboard.type("drill")
    stack.wait(lambda: rows.count() == 1, 3, "search")
    page.keyboard.press("Escape")
    stack.wait(lambda: rows.count() >= 3, 3, "search cleared")

    page.get_by_role("button", name="Add something tomorrow").click()
    page.get_by_label(f"New item on {date.fromisoformat(tomorrow).strftime('%A')}").fill("Buy seed compost")
    page.keyboard.press("Enter")
    stack.wait(lambda: any(t["title"] == "Buy seed compost" and t["target_date"] == tomorrow
                           for t in h.get("/api/v1/tasks").json()), 5, "quick add tomorrow")
    compost = next(t for t in h.get("/api/v1/tasks").json() if t["title"] == "Buy seed compost")
    page.keyboard.press("Escape")

    page.get_by_role("checkbox", name="Mark Water the tomato seedlings done").click()
    stack.wait(lambda: next(t for t in h.get("/api/v1/tasks").json() if t["id"] == seed["id"])["status"] == "COMPLETED",
               5, "ticked done")
    page.get_by_role("status").get_by_role("button", name="Undo").first.click()
    stack.wait(lambda: next(t for t in h.get("/api/v1/tasks").json() if t["id"] == seed["id"])["status"] != "COMPLETED",
               5, "undo done")

    page.get_by_test_id("upcoming-row").filter(has_text="Return the borrowed drill").hover()  # actions show on hover
    page.get_by_role("button", name="Snooze Return the borrowed drill to tomorrow").click()
    stack.wait(lambda: day_of(drill["id"]) == tomorrow, 5, "snoozed to tomorrow")
    page.get_by_test_id("upcoming-row").filter(has_text="Call the bike shop").focus()
    page.keyboard.press("w")
    stack.wait(lambda: day_of(bike["id"]) == next_monday, 5, "w snoozes to next week")

    page.get_by_test_id("upcoming-day").and_(page.locator(f"[data-day='{tomorrow}']")) \
        .get_by_test_id("upcoming-row").filter(has_text="Buy seed compost") \
        .drag_to(page.locator(f"[data-testid='upcoming-day'][data-day='{today}']"))
    stack.wait(lambda: day_of(compost["id"]) == today, 5, "dragged to today")

    page.get_by_role("button", name="Return the borrowed drill", exact=True).click()
    page.wait_for_url(f"**/tasks?open={drill['id']}")
    for tid in (seed["id"], drill["id"], compost["id"]):
        h.delete(f"/api/v1/tasks/{tid}")
    h.delete(f"/api/v1/reminders/{bike['id']}")
    return [("upcoming: overdue first, next-up readout, tag filter + search, quick add tomorrow, done + Undo, snooze "
             "(button -> tomorrow, key w -> next Monday), drag tomorrow -> today, row opens /tasks?open=<id>, light + dark")]


def main() -> int:
    stack = Stack()
    stack.start()
    results: list[dict] = []  # type: ignore[type-arg]
    flow_log: list[str] = []
    failures: list[str] = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                      permissions=["clipboard-read", "clipboard-write"])  # the Copy buttons
            page = ctx.new_page()
            probe = Probe(page)
            page.goto(stack.base + "/")
            page.wait_for_load_state("networkidle")
            page.screenshot(path=str(OUT / "1440x900/00_today_empty.png"), full_page=True)
            upcoming_empty(page, stack.base)
            try:
                flow_log = flows(page, stack, stack.base)
            except (AssertionError, PlaywrightError) as e:  # incl. TimeoutError: a failure in results.json, not a crash
                failures.append(f"flow: {type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")
                traceback.print_exc()
            stack.wait(lambda: stack.health().get("link_state") == "TETHERED", 10, "relinked")
            time.sleep(0.5)
            for w, h in VIEWPORTS:
                page.set_viewport_size({"width": w, "height": h})
                for i, (name, path) in enumerate(VIEWS, 1):
                    check_view(page, probe, path, OUT / f"{w}x{h}/{i:02d}_{name}.png", results)
            page.set_viewport_size({"width": 480, "height": 800})
            check_view(page, probe, "/", OUT / "480x800/01_today.png", results)
            # every view at night too (Navy night), at the main size
            page.set_viewport_size({"width": 1440, "height": 900})
            page.evaluate("localStorage.setItem('pip-theme', 'dark')")
            for i, (name, path) in enumerate(VIEWS, 1):
                check_view(page, probe, path, OUT / f"1440x900_dark/{i:02d}_{name}.png", results)
            page.evaluate("localStorage.removeItem('pip-theme')")
            browser.close()
    finally:
        stack.stop()
    failures += [f"{r['shot']}: {k}" for r in results for k in ("console", "page_errors", "http", "unnamed")
                 if r[k]] + [f"{r['shot']}: horizontal overflow" for r in results if r["overflow"]]
    (OUT / "results.json").write_text(json.dumps({"flows": flow_log, "views": results, "failures": failures}, indent=2))
    for line in flow_log:
        print("FLOW OK:", line)
    print(f"views checked: {len(results)}, failures: {len(failures)}")
    for f in failures:
        print("FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
