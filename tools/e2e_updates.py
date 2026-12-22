"""E2E for Settings > Updates & help (ADR-056), run by verify_desktop_ui.py: the two update choices saved, Check now
against an unreachable feed shows a calm error (the stack never talks to GitHub), the first-time question, and the
error-report dialog showing its scrubbed files without saving or sending anything."""
from __future__ import annotations

from pathlib import Path

from e2e_stack import Stack
from playwright.sync_api import Page, expect


def updates_settings(page: Page, stack: Stack, base: str, out: Path) -> list[str]:
    log: list[str] = []
    page.goto(base + "/settings?section=updates")
    card = page.get_by_label("Updates", exact=True)
    expect(card.get_by_text("This version")).to_be_visible()
    check = card.get_by_label("Check for updates")
    auto = card.get_by_label("Install updates automatically")
    expect(check).to_be_checked()
    expect(auto).not_to_be_checked()  # off until the user says yes
    card.get_by_role("button", name="Yes, keep Pipsphere up to date").click()
    expect(auto).to_be_checked()
    assert stack.http.get("/api/v1/updates").json()["auto"] is True
    auto.click()  # controlled by the server's answer, so no .uncheck() (it checks the state at once)
    stack.wait(lambda: stack.http.get("/api/v1/updates").json()["auto"] is False, 5, "auto-install turned off")
    expect(auto).not_to_be_checked()
    log.append("updates: check on by default, auto-install off until asked, the first-time question saves the answer")
    card.get_by_role("button", name="Check now").click()
    expect(card.get_by_role("alert")).to_contain_text("Could not reach the update server", timeout=15000)
    log.append("updates: Check now against an unreachable feed -> calm error, nothing installed")

    reports = page.get_by_label("Error reports", exact=True)
    reports.get_by_role("button", name="Send error report").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("What were you doing when it went wrong?").fill("The summary never appeared")
    dialog.get_by_role("button", name="Show what will be sent").click()
    tabs = dialog.get_by_role("tablist", name="Files in the report")
    expect(tabs.get_by_role("tab", name="README.txt")).to_be_visible(timeout=15000)
    for name in ("summary.json", "errors.txt", "note.txt"):
        expect(tabs.get_by_role("tab", name=name)).to_be_visible()
    tabs.get_by_role("tab", name="note.txt").click()
    expect(dialog.get_by_label("Contents of note.txt")).to_contain_text("The summary never appeared")
    page.screenshot(path=str(out / "settings_error_report.png"))
    dialog.get_by_role("button", name="Close dialog").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    folder = Path(stack.http.get("/api/v1/reports/settings").json()["folder"])
    assert not folder.exists() or not any(folder.iterdir()), "closing the dialog saved nothing"
    reports.get_by_role("button", name="Suggest an idea").click()
    dialog.get_by_label("What would make Pipsphere better for you?").fill("Print a meeting summary")
    dialog.get_by_role("button", name="Show what will be sent").click()
    expect(dialog.get_by_role("tab")).to_have_count(2, timeout=15000)  # the words and the versions, no logs
    dialog.get_by_label("E-mail for a reply").fill("reader@example.com")
    dialog.get_by_role("button", name="Send to the developer").click()
    expect(dialog.get_by_role("status")).to_contain_text("Sent. Thank you!", timeout=15000)
    dialog.get_by_role("button", name="Done").click()
    log.append("idea: words + versions shown, sent without an account (a stand-in for the feedback sheet)")
    log.append("error report: note -> every scrubbed file shown before saving; closed -> nothing saved or sent")
    return log
