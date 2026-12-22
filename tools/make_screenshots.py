"""Screenshots and a short demo GIF of the app for the README, made from FICTIONAL demo data.

Starts the app on a throw-away data folder (port 18441, no PIP board, no AI calls), seeds a few made-up meetings and a
task, and photographs the screens with Playwright. Nothing from your own data folder is read.

    .venv\\Scripts\\python tools\\make_screenshots.py          -> docs/images/app/*.png + demo.gif
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import wave
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

import numpy as np
import uvicorn
from PIL import Image
from playwright.sync_api import sync_playwright
from service.config import Settings
from service.main import create_app

OUT = ROOT / "docs" / "images" / "app"
PORT = 18441
BASE = f"http://127.0.0.1:{PORT}"

LAUNCH = [  # (speaker, seconds, line) - a made-up product meeting
    ("S1", 0, "Morning everyone. Let's go through the launch plan for the reading app."),
    ("S2", 7, "Sure. The beta build is ready - I sent it to the twenty testers yesterday."),
    ("S1", 15, "Great. Any blockers on the onboarding screens?"),
    ("S3", 21, "The illustrations are a bit late. I'll have them by Thursday."),
    ("S2", 28, "I can mock them in the meantime so QA isn't blocked."),
    ("S1", 35, "Good. Then we keep the launch on the 12th. Priya, can you book the review with finance?"),
    ("S3", 44, "Yes, I'll book it for Wednesday afternoon."),
    ("S1", 51, "Last thing: the ad budget. Let's hold it until the beta feedback is in."),
    ("S2", 59, "Agreed. I'll summarise the feedback by Friday."),
    ("S1", 66, "Thanks all - same time next week."),
]
SUMMARY = {
    "title": "Launch plan sync",
    "summary": "The team checked the reading app's launch plan. The beta is with 20 testers, the onboarding illustrations "
               "arrive Thursday, and the launch stays on the 12th. Ad spending waits for the beta feedback.",
    "outcome": "Launch stays on the 12th; the ad budget waits for the beta feedback.",
    "key_points": ["[00:07] Sam sent the beta build to 20 testers", "[00:21] Priya delivers the illustrations by Thursday",
                   "[00:28] Sam mocks them meanwhile so QA isn't blocked", "[00:51] Ad budget on hold until the beta feedback"],
    "decisions": ["Keep the launch on the 12th", "Hold the ad budget until the beta feedback is in"],
    "topics": ["Launch plan", "Beta testing", "Ad budget"],
    "action_items": [
        {"task": "Deliver the onboarding illustrations", "owner": "Priya", "due": "Thursday", "said_at": "00:21"},
        {"task": "Book the review with finance", "owner": "Priya", "due": "Wednesday afternoon", "said_at": "00:44"},
        {"task": "Summarise the beta feedback", "owner": "Sam", "due": "Friday", "said_at": "00:59"}],
    "template": "pip", "template_name": "Standard",
}
OTHERS = [  # (title, minutes ago, minutes long, source, people)
    ("Weekly 1:1 with Jordan", 60 * 21 + 17, 28, "PC", ["Jordan", "Alex"]),
    ("Client call - Northwind", 60 * 46 + 42, 41, "PHONE", ["Alex", "Dana", "Lee"]),
    ("Design review", 60 * 70 + 5, 35, "DEVICE", ["Alex", "Priya", "Sam"]),
]


def wav(path: Path, seconds: int) -> None:
    t = np.arange(16000 * seconds) / 16000
    x = (np.sin(2 * np.pi * 180 * t) * np.sin(2 * np.pi * 0.7 * t) * 1200).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(x.tobytes())

NOTE = """## Aim
The class can explain **why** a volcano erupts, in their own words.

- [x] Print the cross-section worksheet
- [ ] Borrow the model from the science room
- [ ] Find a two-minute eruption clip

> [!tip] Start with the baking-soda demo. Questions come by themselves.

## Timing
1. Demo and guesses: 10 minutes
2. Worksheet in pairs: 20 minutes
3. One sentence each to finish: 5 minutes

See also [[Reading group]].
"""


def seed(svc) -> dict[str, str]:  # type: ignore[no-untyped-def]
    ms = svc.meetings
    ms.dir.mkdir(parents=True, exist_ok=True)
    ids: dict[str, str] = {}
    now = datetime.now(UTC)
    for title, ago, minutes, source, people in OTHERS:
        start = now - timedelta(minutes=ago)
        mid = ms.repo.create(title, start.strftime("%Y-%m-%dT%H:%M:%SZ"), svc.manager.tz.key, "", source=source, status="READY")
        segs = [{"start_s": i * 9.0, "end_s": i * 9.0 + 8, "text": "…", "speaker_key": f"S{i % len(people) + 1}",
                 "raw_text": None, "embedding": None} for i in range(len(people))]
        spk = [{"key": f"S{i + 1}", "name": n, "profile_id": None, "auto": False} for i, n in enumerate(people)]
        ms.repo.replace_transcript(mid, segs, spk)
        ms.repo.update(mid, duration_s=minutes * 60.0, summary_status="READY", summary_engine="local/gemma4:e4b",
                       summary_json=json.dumps({**SUMMARY, "title": title, "action_items": []}))
    start = now - timedelta(hours=2)
    mid = ms.repo.create("Launch plan sync", start.strftime("%Y-%m-%dT%H:%M:%SZ"), svc.manager.tz.key, "", source="PC", status="READY")
    path = ms.dir / f"{mid}.wav"
    wav(path, 75)
    segs = [{"start_s": float(t), "end_s": float(t) + 6.5, "text": text, "speaker_key": k, "raw_text": None, "embedding": None}
            for k, t, text in LAUNCH]
    spk = [{"key": "S1", "name": "Alex", "profile_id": None, "auto": True}, {"key": "S2", "name": "Sam", "profile_id": None, "auto": False},
           {"key": "S3", "name": "Priya", "profile_id": None, "auto": False}]
    ms.repo.replace_transcript(mid, segs, spk)
    ms.repo.update(mid, audio_path=str(path), duration_s=75.0, summary_status="READY", summary_engine="local/gemma4:e4b",
                   summary_json=json.dumps(SUMMARY), notes="Weekly launch sync for the reading app.", speech_model="parakeet-tdt-0.6b-v3")
    ms.repo.reindex(mid)
    ids["launch"] = mid
    pending = ms.repo.create("Team retro", now.strftime("%Y-%m-%dT%H:%M:%SZ"), svc.manager.tz.key, "", source="PHONE", status="TRANSCRIBING")
    ms.repo.update(pending, duration_s=1860.0, progress=0.62)
    ids["pending"] = pending
    svc.chats.put("demo-ask", "meeting", "Who is doing the illustrations?", [
        {"who": "you", "text": "Who is doing the illustrations?"},
        {"who": "pip", "engine": "local/gemma4:e4b", "text": "Priya delivers the onboarding illustrations by Thursday "
         "[Launch plan sync @ 00:21]. Until then Sam mocks them, so testing isn't blocked [Launch plan sync @ 00:28].",
         "sources": [{"meeting_id": mid, "title": "Launch plan sync", "date": start.strftime("%Y-%m-%d"), "start_s": 21.0, "at": "00:21"},
                     {"meeting_id": mid, "title": "Launch plan sync", "date": start.strftime("%Y-%m-%d"), "start_s": 28.0, "at": "00:28"}]},
        {"who": "you", "text": "And what did we decide about the ad budget?"},
        {"who": "pip", "engine": "local/gemma4:e4b", "text": "It stays on hold until the beta feedback is in [Launch plan sync @ 00:51].",
         "sources": [{"meeting_id": mid, "title": "Launch plan sync", "date": start.strftime("%Y-%m-%d"), "start_s": 51.0, "at": "00:51"}]}])
    ids["ask"] = "demo-ask"
    ids["note"] = svc.notes.create("Lesson plan: volcanoes", None, "note", "none", body_md=NOTE)["id"]
    svc.notes.create("Reading group", None, "note", "none", body_md="Chapter 4 by Tuesday.")
    svc.notes.create("Contract questions", None, "note", "none", body_md="- Notice period\n- Who signs")
    return ids


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="pip-shots-"))
    (tmp / "settings.json").write_text(json.dumps({"onboarding_done": True, "my_name": "Alex"}), encoding="utf-8")
    s = Settings(pip_db_path=str(tmp / "pip.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(tmp / "settings.json"), pip_host_port=PORT, pip_speaker_model="", pip_tutorial=False,
                 pip_local_ai_url="http://127.0.0.1:9")
    app = create_app(s)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not getattr(app.state, "services", None):
        time.sleep(0.2)
    time.sleep(1.0)
    svc = app.state.services
    ids = seed(svc)
    today, tz = date.today().isoformat(), svc.manager.tz.key
    tid = svc.manager.tasks.create_task("Finish the Q3 report", [
        {"title": "Open the report template", "duration_min": 5, "is_starter": True, "activity": "computer"},
        {"title": "Write the three headline numbers", "duration_min": 15},
        {"title": "Draft the summary paragraph", "duration_min": 20}], today, tz)
    # Today shows one card per kind (BRAND.md §6): the task in focus, a reminder, an alarm (added below), a done task
    svc.manager.tasks.create_task("Email the venue about Friday", [{"title": "Send the email", "duration_min": 5}], today, tz,
                                  status="COMPLETED")
    soon = datetime.now(UTC) + timedelta(minutes=50)
    svc.manager.tasks.add_reminder("Call the dentist back", soon.strftime("%Y-%m-%dT%H:%M:%SZ"), tz)
    svc.manager.tasks.park("Look into a standing desk", "also check whether a standing desk helps with focus")
    svc.manager.activate_task(tid)
    svc.manager.changed()
    frames: list[Path] = []
    with sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:  # noqa: BLE001 - Playwright's own browser not downloaded: use Edge, which every Windows PC has
            b = p.chromium.launch(channel="msedge")
        page = b.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        demo_mics = {"microphones": [  # never this PC's own device names in public screenshots
            {"id": "demo-1", "name": "Built-in microphone", "default": True, "bluetooth": False},
            {"id": "demo-2", "name": "USB conference speaker", "default": False, "bluetooth": False}],
            "pc_sound": {"available": True, "name": "Speakers", "bluetooth": False},
            "pip": {"connected": False, "how": ""}, "default_mic": "",
            "default_now": {"kind": "pc", "id": "demo-1", "name": "Built-in microphone"}, "recording": {"pc": {"active": False}, "streams": [], "pip": []}}
        page.route("**/api/v1/recording/sources", lambda r: r.fulfill(json=demo_mics))

        def demo_note_mic(route) -> None:  # type: ignore[no-untyped-def]
            route.fulfill(json={**route.fetch().json(), "mic": {"kind": "pc", "id": "demo-1", "name": "Built-in microphone"}})

        page.route("**/api/v1/notes/record", demo_note_mic)

        def shot(name: str, wait: float = 0.8) -> Path:
            time.sleep(wait)
            f = OUT / f"{name}.png"
            page.screenshot(path=str(f))
            print("saved", f.relative_to(ROOT))
            return f

        page.goto(f"{BASE}/meetings")
        page.get_by_role("button", name="Launch plan sync").first.click()
        page.get_by_text("Summary by this PC").wait_for()
        frames.append(shot("meetings"))
        page.get_by_role("button", name="New recording").first.click()
        page.get_by_text("Also record what this PC plays").wait_for()
        frames.insert(0, shot("new-recording"))
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Team retro").first.click()
        page.get_by_text("Transcribing…", exact=False).first.wait_for()
        frames.insert(1, shot("transcribing"))
        page.get_by_role("button", name="Launch plan sync").first.click()
        page.get_by_role("button", name="Standard").click()
        frames.append(shot("templates"))
        page.keyboard.press("Escape")
        page.goto(f"{BASE}/meetings/ask/{ids['ask']}")
        page.get_by_text("by Thursday", exact=False).first.wait_for()
        frames.append(shot("ask"))
        page.goto(f"{BASE}/settings?section=calendars")
        page.get_by_role("button", name="Connect a calendar").click()
        page.get_by_text("Which calendar do you use?").wait_for()
        frames.append(shot("calendar-setup"))
        page.keyboard.press("Escape")
        page.goto(f"{BASE}/notes/{ids['note']}")
        page.get_by_text("Lesson plan: volcanoes").first.wait_for()
        shot("notes", 1.2)
        page.goto(f"{BASE}/settings?section=connections")
        frames.append(shot("connections"))
        page.get_by_role("button", name="An AI assistant").click()
        shot("wizard-assistant")
        page.keyboard.press("Escape")
        page.goto(f"{BASE}/settings?section=meetings")
        shot("settings-meetings")
        later = datetime.now() + timedelta(hours=3)
        if later.date() == date.today():  # a one-time alarm later today, so Today shows its card
            page.request.post(f"{BASE}/api/v1/alarms", data={"title": "Water the plants", "local_hhmm": later.strftime("%H:%M"),
                                                             "fire_date": today})
        page.goto(f"{BASE}/")
        shot("today")
        page.evaluate("localStorage.setItem('pip-theme', 'dark')")  # the dark version (Navy night)
        page.reload()
        shot("today-dark")
        page.evaluate("localStorage.removeItem('pip-theme')")
        page.goto(f"{BASE}/meetings?view=graph")
        shot("graph", 2.5)
        s.save_prefs(onboarding_done=False)  # a new user's first screen
        page.goto(f"{BASE}/")
        page.get_by_role("dialog").wait_for()
        shot("setup")
        s.save_prefs(onboarding_done=True)
        key = svc.apps.create("Demo phone", ["meetings:read", "meetings:write", "record"], kind="phone")[1]
        m = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True)
        m.goto(f"{BASE}/phone/")
        m.evaluate(f"localStorage.setItem('pip_key', '{key}'); localStorage.setItem('pip_app', 'My phone')")
        m.goto(f"{BASE}/phone/")
        m.get_by_text("Launch plan sync").first.wait_for()
        time.sleep(0.6)
        m.screenshot(path=str(OUT / "phone.png"))
        print("saved docs/images/app/phone.png")
        b.close()
    # demo.gif: new recording -> transcribing -> the note -> other formats -> connections (2.6 s each)
    imgs = [Image.open(f).convert("RGB").resize((1080, 675), Image.Resampling.LANCZOS) for f in frames]
    pal = [im.quantize(colors=128, method=Image.Quantize.MEDIANCUT) for im in imgs]
    pal[0].save(OUT / "demo.gif", save_all=True, append_images=pal[1:], duration=2600, loop=0, optimize=True)
    print("saved docs/images/app/demo.gif", round((OUT / "demo.gif").stat().st_size / 1e6, 2), "MB")
    server.should_exit = True
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
