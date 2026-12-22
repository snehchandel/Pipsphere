"""The first-run setup and the calendar wizard (ADR-077), part of verify_desktop_ui.py."""
from __future__ import annotations

from pathlib import Path

from e2e_stack import Stack
from playwright.sync_api import Page


def setup_and_calendar(page: Page, stack: Stack, base: str, out: Path) -> list[str]:
    stack.http.put("/api/v1/setup", json={"done": False}).raise_for_status()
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
    page.screenshot(path=str(out / "setup_4.png"))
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
    return ["setup: 4 screens (name, microphone, local AI, done) remembered; calendar link wizard explains a dead link"]
