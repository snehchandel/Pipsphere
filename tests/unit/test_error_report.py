"""Error reports (ADR-056): the scrubber and the report bundle. Everything personal here is fictional and planted on
purpose: a database, prefs, logs and a device report full of fake names, task text, transcripts, keys and network
identifiers must come out of the report clean, while the technical detail stays readable."""
from __future__ import annotations

import io
import json
import sqlite3
import threading
import zipfile
from pathlib import Path
from urllib.parse import unquote_plus

import pytest
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.reports.report import Problems, build_report, issue_url
from service.reports.scrub import Scrubber

FAKE_KEY = "sk-" + "fake0123456789abcdefghijklmnopqrst"  # fictional, planted to be removed; split so no key scanner trips
LINK_TOKEN = "9f" * 32
APP_KEY = "pip_k9QmZr4TfakeAppKey12345"
MAC = "3C:71:BF:12:9A:4E"  # private-ok (fictional)
EMAIL = "rowan.ashdown@example.org"
SSID = "Sparrow-Nest-5G"
IP = "192.168.7.42"
IPV6 = "fe80::1c2b:3aff:fe4d:5e6f"
AWAY = "rowan-home.example-dyndns.net"
WIN_PATH = r"C:\Users\rowan.ashdown\AppData\Local\PIP\logs\pip.log"
MAC_PATH = "/Users/rowanashdown/Library/Application Support/PIP/pip.db"
TRANSCRIPT = "we agreed the blue lantern budget moves to the spring quarter after the review"
NOTE_BODY = "Ask the landlord about the leaking radiator in the hallway before winter"
PLANTED = [FAKE_KEY, LINK_TOKEN, APP_KEY, MAC, EMAIL, SSID, IP, IPV6, AWAY, "rowan.ashdown", "rowanashdown",
           "Marigold", "Quenby", "Rowan", "Ashdown", "Ezekiel", "Thorne", "Lowercliff", "Brightwater",
           "passport", "blue lantern", "spring quarter", "leaking radiator", "hunter2", "pip-3c71",
           "Quarterly kite festival", "Sourdough"]


def make_db(path: Path) -> None:
    c = sqlite3.connect(path)
    c.executescript("""
        create table meeting_speakers(name text); create table speaker_profiles(name text);
        create table meetings(title text, summary_json text, notes text);
        create table meeting_segments(text text, raw_text text);
        create table tasks(title text, if_then_cue text, note text); create table steps(title text);
        create table notes(title text, body text); create table reminders(title text, note text);
        create table alarms(title text, tts_script text);
        create table event_log(id integer primary key, ts_utc text, level text, category text, message text, context text);
    """)
    c.executemany("insert into meeting_speakers values (?)", [("Marigold Quenby",), ("Speaker 2",)])
    c.execute("insert into speaker_profiles values ('Ezekiel Thorne')")
    c.execute("insert into meetings values ('Quarterly kite festival', '{}', '')")
    c.execute("insert into meeting_segments values (?, ?)", (TRANSCRIPT, TRANSCRIPT))
    c.execute("insert into tasks values ('Renew the passport for Ezekiel', '', '')")
    c.execute("insert into steps values ('Call the Brightwater clinic')")
    c.execute("insert into notes values ('Sourdough', ?)", (NOTE_BODY,))
    c.commit()
    c.close()


PREFS = {"my_name": "Rowan Ashdown", "device_net": {"ssid": SSID, "ip": IP, "host": "pip-3c71.local"},
         "away_host": AWAY, "weather_location": {"name": "Lowercliff", "latitude": 51.234, "longitude": -2.5}}

LOG = f"""2026-12-07 10:00:00,123 pip.meetings ERROR [summary] Summary failed: {TRANSCRIPT} ConnectTimeout
2026-12-07 10:00:01,456 pip.link WARNING wifi link to {IP} ({MAC}) lost, ssid={SSID}, host pip-3c71.local
2026-12-07 10:00:02,000 pip.planner ERROR [planner] Step refinement failed: Kimi unreachable task='Renew the passport for Ezekiel'
2026-12-07 10:00:03,000 pip.speech INFO opened {WIN_PATH} and {MAC_PATH}
2026-12-07 10:00:04,000 pip.access WARNING rejected key {APP_KEY} Authorization: Bearer {FAKE_KEY}
2026-12-07 10:00:05,000 pip.settings INFO wifi password=hunter2 token={LINK_TOKEN} for {EMAIL} via {IPV6}
2026-12-07 10:00:06,000 pip.meetings INFO speaker Marigold Quenby merged into "Ezekiel Thorne" (state 'TRANSCRIBING')
2026-12-07 10:00:07,000 pip.away INFO dialing {AWAY}:18423 from Lowercliff
2026-12-07 10:00:08,000 pip.notes ERROR saving note failed: {NOTE_BODY}
Traceback (most recent call last):
  File "C:\\Users\\rowan.ashdown\\AppData\\Local\\Programs\\PIP Companion\\_internal\\service\\meetings\\service.py", line 812, in _run
KeyError: 'busy_kind'
"""


def assert_clean(text: str, planted: list[str] = PLANTED) -> None:
    low = text.lower()
    left = [p for p in planted if p.lower() in low]
    assert not left, f"personal data left in the report: {left}"


@pytest.fixture()
def scrub(tmp_path: Path) -> Scrubber:
    make_db(tmp_path / "pip.db")
    return Scrubber.for_pc(tmp_path / "pip.db", PREFS, secrets=[FAKE_KEY, LINK_TOKEN])


def test_a_log_full_of_personal_data_comes_out_clean_but_readable(scrub: Scrubber) -> None:
    out = scrub.lines(LOG)
    assert_clean(out)
    # the technical detail survives: times, levels, loggers, exception names, code identifiers, line numbers
    for kept in ("2026-12-07 10:00:00,123", "pip.meetings ERROR", "ConnectTimeout", "Kimi unreachable", "line 812",
                 "KeyError: 'busy_kind'", "'TRANSCRIBING'", "_internal\\service\\meetings\\service.py", ":18423"):
        assert kept in out, kept
    assert "<secret>" in out and "<ip>" in out and "<mac>" in out and "<email>" in out and "<name>" in out
    assert "<text>" in out


def test_mac_and_windows_home_folders_lose_the_user_name() -> None:
    s = Scrubber()
    assert s.text("/Users/jamie/Library/Logs/PIP/pip.log") == "/Users/<user>/Library/Logs/PIP/pip.log"
    assert s.text("/home/jamie/.local/pip") == "/home/<user>/.local/pip"
    assert s.text(r"D:\Users\jamie\pip.db") == r"D:\Users\<user>\pip.db"
    assert s.text("C:/Users/jamie/AppData") == "C:/Users/<user>/AppData"


def test_times_and_versions_are_not_mistaken_for_addresses() -> None:
    s = Scrubber()
    assert s.text("at 10:00:00 firmware 1.11.1 app 1.4.0 port 127.0.0.1:18421") == \
        "at 10:00:00 firmware 1.11.1 app 1.4.0 port 127.0.0.1:18421"


def test_json_values_drop_personal_keys(scrub: Scrubber) -> None:
    diag = {"fw_ver": "1.12.0", "free_heap_b": 33700, "wifi": {"ssid": SSID, "ip": IP, "rssi": -51, "host": "pip-3c71"},
            "mac": MAC, "ui": {"fps10": 194}}
    out = scrub.json(diag)
    assert_clean(out)
    back = json.loads(out)
    assert back["fw_ver"] == "1.12.0" and back["wifi"]["rssi"] == -51 and back["wifi"]["ssid"] == "<removed>"


def test_the_report_bundle_is_clean(tmp_path: Path, scrub: Scrubber) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "errors.log").write_text(LOG, encoding="utf-8")
    (logs / "pip.log").write_text(LOG * 3, encoding="utf-8")
    events = [{"ts_utc": "2026-12-07T10:00:00Z", "level": "ERROR", "category": "planner",
               "message": "Step refinement failed: Renew the passport for Ezekiel"}]
    problems = [{"ts": "2026-12-07T10:00:00", "category": "notes", "title": f"note failed for {EMAIL}"}]
    r = build_report(scrub, logs_dir=logs, versions={"app": "1.4.0", "os": "Windows 11", "firmware_device": "1.12.0"},
                     facts={"transport": "USB_HARDWARE", "folder": WIN_PATH}, device={"wifi": {"ssid": SSID}},
                     events=events, problems=problems, note=f"Rowan here: it broke after the Marigold meeting, mail {EMAIL}")
    assert set(r.files) >= {"README.txt", "summary.json", "errors.txt", "events.txt", "device.json", "pip.log",
                            "problems.json", "note.txt"}
    for name, text in r.files.items():
        assert_clean(text), name
    with zipfile.ZipFile(io.BytesIO(r.zip_bytes())) as z:
        assert sorted(z.namelist()) == sorted(r.files)
        assert_clean(" ".join(z.read(n).decode() for n in z.namelist()))
    url = issue_url("https://github.com/example/pip/issues/new", r)
    assert_clean(unquote_plus(url))
    assert "labels=bug" in url and len(url) < 8000


def test_crash_reporting_only_keeps_a_list_when_turned_on(tmp_path: Path) -> None:
    on = {"v": False}
    p = Problems(tmp_path / "problems.json", lambda: on["v"])
    p.note("planner", "Step refinement failed")
    assert p.items() == []
    on["v"] = True
    p.note("planner", "Step refinement failed")
    assert [i["category"] for i in p.items()] == ["planner"]
    p.clear()
    assert p.items() == []


def test_the_api_shows_the_report_before_saving_and_never_sends_it(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    prefs = tmp_path / "prefs.json"
    prefs.write_text(json.dumps({**PREFS, "link_token": LINK_TOKEN}), encoding="utf-8")
    s = Settings(pip_db_path=str(tmp_path / "pip.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(prefs), pip_voices_dir=str(tmp_path / "voices"),
                 pip_updates=False, moonshot_api_key=FAKE_KEY)
    sent: list[str] = []
    earlier = set(threading.enumerate())  # a worker an earlier test left running is not this app calling out

    def no_network(*_a: object, **_k: object) -> None:
        if threading.current_thread() not in earlier:
            sent.append("network")
        raise AssertionError("no network in this test")

    monkeypatch.setattr("httpx.Client.send", no_network)
    with TestClient(create_app(s)) as c:
        svcs = c.app.state.services  # type: ignore[attr-defined]
        svcs.db.log("ERROR", "planner", "Step refinement failed: Renew the passport for Ezekiel")
        # the user's own words, as the app keeps them
        assert c.post("/api/v1/tasks", json={"title": "Renew the passport for Ezekiel",
                                             "target_date": "2026-12-07"}).status_code < 300
        logs = tmp_path / "logs"
        logs.mkdir(exist_ok=True)
        # only what this app's own database and settings know (no meetings or notes here): those lines are planted
        known = [x for x in LOG.splitlines() if TRANSCRIPT not in x and NOTE_BODY not in x and "Marigold" not in x]
        (logs / "errors.log").write_text("\n".join(known), encoding="utf-8")
        planted = [x for x in PLANTED if x not in ("Marigold", "Quenby", "Ezekiel Thorne", "Thorne", "blue lantern",
                                                     "spring quarter", "leaking radiator", "Brightwater",
                                                     "Quarterly kite festival", "Sourdough")]
        assert c.get("/api/v1/reports/settings").json() == {"crash_reports": False, "problems": 0,
                                                             "folder": str(tmp_path / "reports")}
        p = c.post("/api/v1/reports/preview", json={"note": f"Broke for {EMAIL}", "include_logs": False}).json()
        names = [f["name"] for f in p["files"]]
        assert "pip.log" not in names and "errors.txt" in names and "note.txt" in names
        assert_clean(json.dumps(p), planted)
        assert not (tmp_path / "reports").exists()  # shown, not saved, not sent
        saved = c.post(f"/api/v1/reports/{p['id']}/save").json()
        zpath = Path(saved["path"])
        assert zpath.parent == tmp_path / "reports" and zpath.name == p["file_name"]
        with zipfile.ZipFile(zpath) as z:
            assert_clean(" ".join(z.read(n).decode() for n in z.namelist()), planted)
        assert saved["issue_url"].startswith("https://github.com/") and "issues/new" in saved["issue_url"]
        assert c.post("/api/v1/reports/nope/save").status_code == 404
        assert c.post("/api/v1/reports/reveal", json={"file_name": "../pip.db"}).status_code == 404
    assert not sent  # nothing left the PC
