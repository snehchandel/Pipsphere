"""Loop B: Playwright E2E + visual capture of the desktop app against a live sim_rlcd.

  python tools/verify_desktop_ui.py          # writes artifacts/desktop/<viewport>/*.png + results.json
Uses the system Microsoft Edge (Chromium) so no browser download is needed."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_stack import ROOT, Stack  # noqa: E402

OUT = ROOT / "artifacts/desktop"
VIEWS = [("today", "/"), ("upcoming", "/upcoming"), ("calendar", "/calendar"), ("notes", "/notes"),
         ("tasks", "/tasks"), ("voice", "/voice"), ("focus", "/focus"),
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
    page.get_by_role("button", name="Start").click()
    stack.wait(lambda: stack.http.get("/api/v1/device/diagnostics").json()["diag"]["ui_state"] == "RUNNING", 6,
               "device RUNNING")
    png = stack.http.get("/api/v1/device/framebuffer.png").content
    (OUT / "device_running_fb.png").write_bytes(png)
    log.append("desktop Start -> sim_rlcd RUNNING, framebuffer captured")
    first = stack.state()["active_step_id"]
    stack.http.post("/api/v1/device/simulate-button", json={"button": "BOOT", "gesture": "SHORT"})
    page.get_by_text("Step done!").first.wait_for(timeout=6000)  # live WS update, no reload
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
    log += calendar_drag(page, stack, base)
    log += today_drag(page, stack, base)
    log += focus_edit(page, stack, base)
    log += tasks_board(page, stack, base)
    log += meeting_review(page, stack, base)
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
    page.mouse.move(x, y + 76, steps=5)  # 76 px = 1 hour (TimeGrid HOUR_PX)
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
    page.mouse.move(bx, by + 38, steps=4)  # 38 px = 30 min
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
                                               "steps": [{"title": "Open the CST report", "duration_min": 5}]}).json()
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
    page.get_by_role("button", name="New task").first.click()
    page.get_by_role("button", name="Cancel").wait_for()  # the panel's form is the fresh "new" one (it remounts)
    page.locator("#nt-title").fill("Plant the tulips")
    page.locator("#nt-note").fill("Bulbs are in the shed.")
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
    page.get_by_role("radio", name="Board").click()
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
    # a folder in the sidebar lists it
    f = stack.http.post("/api/v1/folders", json={"name": "Garden"}).json()
    stack.http.patch(f"/api/v1/tasks/{t['id']}", json={"folder_id": f["id"]})
    page.goto(base + "/tasks")
    page.get_by_role("link", name="Garden").click()
    page.wait_for_url(f"**/folders/{f['id']}")
    page.get_by_label("Tasks", exact=True).get_by_text("Plant the tulips").wait_for()
    page.screenshot(path=str(OUT / "1440x900/folder_page.png"), full_page=True)
    stack.http.delete(f"/api/v1/tasks/{t['id']}")
    stack.http.delete(f"/api/v1/folders/{f['id']}")
    page.evaluate("localStorage.removeItem('pip.tasks.view')")
    return ["tasks: made in the panel (description + tag), dragged To do -> In progress on the board, opened from Today,"
            " listed in its sidebar folder"]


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
    stack.wait(lambda: stack.http.get(f"/api/v1/meetings/{mid}").json()["summary_status"] == "READY", 30,
               "summarised on this PC")
    page.get_by_text("Summary by this PC").wait_for()
    # another summary format (Template menu): only the format step reruns, the sections appear, action items stay
    page.get_by_role("button", name="PIP standard").click()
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
    assert "You: Who is sending the Q3 budget?" in clip and "You: And by when?" in clip and clip.count("PIP: ") == 2, clip
    page.screenshot(path=str(OUT / "1440x900/meeting_ask.png"), full_page=True)
    # Recent: back to the meetings, then the chat reopens from the sidebar - the conversation only
    ask.get_by_role("button", name="Meetings", exact=True).click()
    page.wait_for_url("**/meetings")
    page.get_by_title("Meetings · Who is sending the Q3 budget?").click()
    page.wait_for_url(f"**/meetings/ask/{chat_id}")
    ask.get_by_text("And by when?").wait_for()
    assert page.locator("#meetings-panel-list").count() == 0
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
               and x["summary_status"] == "READY", 240, "trim undone, transcribed and summarised again")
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
    md = stack.http.get(f"/api/v1/meetings/{mid}/export?format=md").text
    assert "**Priya**" in md and "pricing" in md.lower()
    stack.http.delete(f"/api/v1/meetings/{mid}")
    for v in stack.http.get("/api/v1/voices").json():
        if v["name"] == "Priya":
            stack.http.delete(f"/api/v1/voices/{v['id']}")
    return [("meetings: imported 2-voice recording -> Whisper transcript with 2 speakers -> named in the UI -> "
             "summarised on this PC (fake local AI) -> stand-up format -> question + follow-up answered, saved under "
             "Recent, answer and conversation copied, reopened from Recent, source opened -> trimmed at both ends and "
             "undone -> graph: transcript, summary, person, "
             "back to the list -> exported")]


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
            try:
                flow_log = flows(page, stack, stack.base)
            except AssertionError as e:
                failures.append(f"flow: {e}")
            stack.wait(lambda: stack.health().get("link_state") == "TETHERED", 10, "relinked")
            time.sleep(0.5)
            for w, h in VIEWPORTS:
                page.set_viewport_size({"width": w, "height": h})
                for i, (name, path) in enumerate(VIEWS, 1):
                    check_view(page, probe, path, OUT / f"{w}x{h}/{i:02d}_{name}.png", results)
            page.set_viewport_size({"width": 480, "height": 800})
            check_view(page, probe, "/", OUT / "480x800/01_today.png", results)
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
