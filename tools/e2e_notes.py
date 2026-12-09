"""E2E for Notes (ADR-054), run by verify_desktop_ui.py: a page built with / commands, a [[link]] with its backlink,
an @mention, a to-do ticked, a block dragged, search, and a voice note recorded through the simulator's microphone."""
from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

from e2e_stack import SIM, Stack
from playwright.sync_api import Locator, Page, expect


def _body(stack: Stack, nid: str) -> str:
    return str(stack.http.get(f"/api/v1/notes/{nid}").json()["body_md"])


def _saved(stack: Stack, nid: str, want: str, what: str) -> None:
    stack.wait(lambda: want in _body(stack, nid), 8, what)


def notes_editor(page: Page, stack: Stack, base: str) -> list[str]:
    log: list[str] = []
    seed = stack.http.post("/api/v1/notes", json={"title": "Seed list"}).json()
    task = stack.http.post("/api/v1/tasks", json={"title": "Water the beds", "target_date": time.strftime("%Y-%m-%d"),
                                                  "steps": [{"title": "Fill the can", "duration_min": 5}]}).json()
    page.goto(base + "/notes")
    page.wait_for_url("**/notes/note_*")  # Notes opens the last page you had open (here the newest, Seed list)
    shown = page.url
    page.get_by_role("button", name="New page").click()
    page.wait_for_url(lambda u: "/notes/note_" in u and u != shown)
    nid = page.url.rsplit("/", 1)[1]
    page.get_by_label("Page title").fill("Garden plan")
    page.get_by_label("Page title").press("Enter")
    page.locator("[data-block-view]").first.click()
    kb = page.keyboard
    kb.type("/head")
    expect(page.get_by_role("listbox", name="Blocks")).to_be_visible()
    kb.press("Enter")
    kb.type("Spring beds")
    kb.press("Enter")
    kb.type("/todo")
    kb.press("Enter")
    kb.type("Buy compost")
    kb.press("Enter")
    kb.type("Fix the hose")
    kb.press("Enter")
    kb.press("Enter")  # an empty to-do leaves the list
    kb.type("/divider")
    kb.press("Enter")
    kb.type("See [[Seed")
    expect(page.get_by_role("listbox", name="Link a page").get_by_role("option", name="Seed list")).to_be_visible()
    kb.press("Enter")
    kb.press("Enter")
    kb.type("Today: @Water")
    expect(page.get_by_role("listbox", name="Mention a task or reminder")).to_be_visible()
    kb.press("Enter")
    page.get_by_label("Page title").click()  # leave the block: it shows formatted
    want = (f"# Spring beds\n\n- [ ] Buy compost\n- [ ] Fix the hose\n\n---\n\nSee [[Seed list]]\n\n"
            f"Today: [@Water the beds](pip:task/{task['id']})\n")
    stack.wait(lambda: _body(stack, nid) == want, 8, f"page saved as Markdown: {want!r}")
    assert page.locator('[data-block="h1"]').inner_text().strip() == "Spring beds"
    log.append("notes: / commands (heading, to-do, divider), [[ link and @ mention typed -> saved as Markdown")

    page.get_by_role("checkbox", name="Done: Buy compost").click()
    _saved(stack, nid, "- [x] Buy compost", "to-do ticked")
    hose = page.locator('[data-block="todo"]', has_text="Fix the hose")
    compost = page.locator('[data-block="todo"]', has_text="Buy compost")
    hose.hover()
    hose.get_by_role("button", name="Drag to move, click for options").drag_to(compost, target_position={"x": 120, "y": 3})
    _saved(stack, nid, "- [ ] Fix the hose\n- [x] Buy compost", "block dragged above the other")
    log.append("notes: to-do ticked, block dragged to a new place")

    page.locator('[data-mention="task"]').click()
    page.wait_for_url(lambda u: "/tasks" in u and f"open={task['id']}" in u)
    page.go_back()
    page.wait_for_url(f"**/notes/{nid}")
    page.locator('[data-page-link="Seed list"]').click()
    page.wait_for_url(f"**/notes/{seed['id']}")
    expect(page.get_by_role("region", name="Linked from")).to_contain_text("Garden plan")
    page.get_by_label("Search notes").fill("compost")
    expect(page.get_by_role("region", name="Search results")).to_contain_text("Garden plan")
    page.get_by_label("Search notes").fill("")
    log.append("notes: mention opens the task, [[link]] opens the page, its backlink and search find Garden plan")
    log += voice_note(page, stack, base)
    return log


def _sim_has_mic() -> bool:
    r = subprocess.run([str(SIM)], capture_output=True, text=True, timeout=10, check=False)
    return "--mic" in (r.stdout + r.stderr)


def voice_note(page: Page, stack: Stack, base: str) -> list[str]:
    """Hold KEY -> the picker -> Note -> hold KEY to talk: the simulator plays a Piper recording as its microphone."""
    if not _sim_has_mic():
        return ["notes: voice note via the simulator SKIPPED (this sim_rlcd has no --mic yet)"]
    r = stack.http.get("/api/v1/speech/say.wav", params={"text": "The shed key is under the blue pot. Buy oil for the mower."},
                       timeout=60)
    if r.status_code != 200:
        return ["notes: voice note via the simulator SKIPPED (Piper voice not available)"]
    wav = Path(stack.tmp) / "voice_note.wav"
    wav.write_bytes(r.content)

    def boot_id() -> int:
        return int((stack.state()["device"]["telemetry"] or {}).get("boot_id", 0))

    old = boot_id()
    time.sleep(1.1)  # the simulator's boot id is its start time in seconds
    stack.stop_sim()
    stack.start_sim(mic=str(wav))
    # health still says TETHERED until the host notices the old simulator is gone: wait for the new one's report
    stack.wait(lambda: stack.health().get("link_state") == "TETHERED" and boot_id() not in (0, old), 20,
               "relinked with the microphone")
    time.sleep(1.0)  # the host re-sends state and calendar after a device restart
    before = {n["id"] for n in stack.http.get("/api/v1/notes").json()["notes"]}

    def press(gesture: str, ms: int = 0) -> None:
        stack.http.post("/api/v1/device/simulate-button", json={"button": "KEY", "gesture": gesture, "hold_ms": ms})

    press("HOLD", 1300)  # the voice picker opens on Brain dump
    time.sleep(1.6)
    for _ in range(4):  # Calendar, Brain dump, Focus, Alarms, Meeting, Note: four steps from Brain dump
        press("SHORT")
        time.sleep(0.7)  # clicks closer than the 300 ms double-click window would read as a double click (= back)
    press("HOLD", 4500)  # talk: the sim streams the recording while KEY is held
    made = stack.wait(lambda: [n for n in stack.http.get("/api/v1/notes").json()["notes"]
                               if n["id"] not in before and n.get("source") == "pip"], 90, "voice note saved from PIP")
    note = stack.http.get(f"/api/v1/notes/{made[0]['id']}").json()
    # speech-to-text may mis-hear a word ("shed" -> "shared"): check words it reliably gets, in both texts
    sure = ("key", "blue", "pot", "oil", "mower")
    for text in (note["raw_transcript"], note["body_md"]):
        heard = [w for w in sure if w in text.lower()]
        assert len(heard) >= 3, (text, heard)
    page.goto(f"{base}/notes/{note['id']}")
    expect(_pip_chip(page)).to_be_visible()
    log = [f"notes: voice note via the simulator (Note picked on PIP) -> \"{note['title']}\" from PIP, raw words kept"]
    return log + record_from_app(page, stack, base, note["id"])


def _pip_chip(page: Page) -> Locator:
    """The "from PIP" chip on the open page (the page list also says "from PIP" under each voice note)."""
    return page.get_by_role("article").get_by_text("from PIP", exact=True)


def record_from_app(page: Page, stack: Stack, base: str, last: str) -> list[str]:
    """Record on PIP from the app (LISTEN activity 7, no limit) and Stop (RECORD_STOP): the new page opens by itself.
    The Record button uses the app's default microphone, so PIP is made the default for this step and put back after."""
    before = stack.http.get("/api/v1/recording/sources").json()["default_mic"]
    stack.http.put("/api/v1/recording/default-mic", json={"mic": "pip"}).raise_for_status()
    try:
        return _record_on_pip(page, stack, base, last)
    finally:
        stack.http.put("/api/v1/recording/default-mic", json={"mic": before}).raise_for_status()


def _record_on_pip(page: Page, stack: Stack, base: str, last: str) -> list[str]:
    status = stack.http.get("/api/v1/notes/record").json()
    if not status["can_start"]:
        return [f"notes: record on PIP from the app SKIPPED ({status['why'] or status.get('pip_why')})"]
    if status["mic"]["kind"] != "pip":  # PIP is the default, so only old firmware lands here
        return [f"notes: record on PIP from the app SKIPPED ({status.get('pip_why') or 'PIP not the mic'})"]
    page.goto(f"{base}/notes/{last}")
    rec = page.get_by_role("complementary", name="Pages and folders")
    rec.get_by_role("button", name="Record", exact=True).click()
    expect(rec.get_by_role("button", name=re.compile(r"^Stop recording"))).to_be_visible(timeout=8000)
    time.sleep(5.5)  # the simulator streams the same recording as its microphone
    rec.get_by_role("button", name=re.compile(r"^Stop recording")).click()
    page.wait_for_url(lambda u: "/notes/" in u and not u.rstrip("/").endswith(last), timeout=90_000)
    note = stack.http.get(f"/api/v1/notes/{page.url.rstrip('/').rsplit('/', 1)[-1]}").json()
    assert note["source"] == "pip" and len([w for w in ("key", "blue", "pot", "oil", "mower")
                                            if w in note["raw_transcript"].lower()]) >= 3, note["raw_transcript"]
    expect(_pip_chip(page)).to_be_visible()
    return [f"notes: Record on PIP from the app -> Stop -> \"{note['title']}\" opened by itself"]
