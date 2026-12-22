"""The first-run setup and the calendar wizard (ADR-077), part of verify_desktop_ui.py."""
from __future__ import annotations

import json
from pathlib import Path

from e2e_stack import Stack
from playwright.sync_api import Page, Route


def _voice(page: Page, **now: object) -> dict[str, object]:
    """A PC without a voice (this PC may have one): the page is told what a fresh install would tell it."""
    v: dict[str, object] = {"installed": False, "ready": False, "wanted": False, "supported": True, "removable": False,
                            "state": "idle", "done_mb": 0, "total_mb": 97, "error": "", **now}

    def answer(route: Route) -> None:
        if route.request.method == "POST":
            v.update(state="downloading", done_mb=40)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(v))
    page.route("**/api/v1/settings/voice-pack", answer)
    return v


def voice_offers(page: Page, base: str, out: Path) -> list[str]:
    """Without a voice nothing ends in an error: each place that could speak offers the download (ADR-080)."""
    _voice(page, wanted=True)
    page.goto(base + "/")
    page.get_by_role("group", name="Add a voice").first.wait_for()
    page.get_by_text("this computer has no voice yet").wait_for()
    page.screenshot(path=str(out / "voice_today.png"))
    page.goto(base + "/alarms")
    page.get_by_label("Sound", exact=True).click()
    page.get_by_role("option", name="Spoken wake-up, then chimes").click()
    page.get_by_text("A spoken wake-up needs a voice").wait_for()
    page.screenshot(path=str(out / "voice_alarms.png"))
    page.goto(base + "/settings?section=speech")
    page.get_by_text("Reads your day summary aloud").wait_for()
    page.screenshot(path=str(out / "voice_settings.png"))
    page.unroute("**/api/v1/settings/voice-pack")
    return ["voice: a PC without one gets the download offered on Today, Alarms and Settings, never an error"]


def setup_and_calendar(page: Page, stack: Stack, base: str, out: Path) -> list[str]:
    stack.http.put("/api/v1/setup", json={"done": False}).raise_for_status()
    v = _voice(page)
    page.goto(base + "/")
    page.get_by_text("Welcome to Pipsphere").wait_for()
    page.get_by_text("English only").first.wait_for()
    page.screenshot(path=str(out / "setup_1.png"))
    page.get_by_label("Your name, as people say it in meetings", exact=False).fill("Alex")
    page.get_by_role("button", name="Next", exact=True).click()
    page.get_by_text("Check your microphone").wait_for()
    page.screenshot(path=str(out / "setup_2.png"))
    page.get_by_role("button", name="Next", exact=True).click()
    page.get_by_text("Meeting notes, written for you").wait_for()
    page.screenshot(path=str(out / "setup_3.png"))
    page.get_by_role("button", name="Next", exact=True).click()
    page.get_by_text("You're set").wait_for()
    offer = page.get_by_role("dialog").get_by_role("group", name="Add a voice")
    page.get_by_text("everything above works without these").wait_for()
    offer.get_by_text("A PIP board also speaks").wait_for()
    page.screenshot(path=str(out / "setup_4.png"))
    offer.get_by_role("button", name="Download").click()
    offer.get_by_text("40 of 97 MB").wait_for()
    v.update(state="done", ready=True, installed=True)
    offer.get_by_text("Voice ready").wait_for(timeout=5000)
    page.unroute("**/api/v1/settings/voice-pack")
    page.get_by_role("button", name="Open Pipsphere").click()
    page.get_by_text("You're set").wait_for(state="detached")
    stack.wait(lambda: stack.http.get("/api/v1/setup").json()["done"] is True, 5, "setup remembered as done")
    page.goto(base + "/settings?section=calendars")
    page.get_by_role("button", name="Connect a calendar").click()
    page.get_by_role("radio", name="Google", exact=False).click()
    page.get_by_role("button", name="Next", exact=True).click()
    page.get_by_label("Private link", exact=True).fill("https://127.0.0.1:9/private/basic.ics")  # nothing listens there: says so, saves nothing
    page.get_by_role("button", name="Connect", exact=True).click()
    page.get_by_role("alert").wait_for(timeout=20000)
    page.screenshot(path=str(out / "calendar_link.png"))
    page.keyboard.press("Escape")
    assert stack.http.get("/api/v1/sync/calendars").json()["accounts"] == []
    return voice_offers(page, base, out) + ["setup: 4 screens (name, microphone, local AI, done + optional voice) remembered; calendar link wizard explains a dead link"]
