"""Reports and ideas sent to the developer's private sheet (ADR-078): what the app sends, what the script keeps."""
from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.reports.report import can_send

from tests.support.fake_feedback import FakeFeedback

ROOT = Path(__file__).parents[2]


@pytest.fixture()
def receiver() -> Iterator[FakeFeedback]:
    fake = FakeFeedback()
    yield fake
    fake.stop()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_sheet_script_keeps_reports_as_text_and_refuses_the_rest() -> None:
    r = subprocess.run(["node", str(ROOT / "tests/support/feedback_sheet_check.js"), str(ROOT / "tools/feedback_sheet.gs")],
                       check=False, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def test_reports_travel_only_over_https() -> None:
    assert can_send("https://feedback.example.com/v1/feedback") and can_send("http://127.0.0.1:1/x")
    assert not can_send("") and not can_send("http://feedback.example.com/v1/feedback")


def test_the_app_sends_exactly_what_it_showed(tmp_path: Path, receiver: FakeFeedback) -> None:
    s = Settings(pip_db_path=str(tmp_path / "pip.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"), pip_voices_dir=str(tmp_path / "voices"),
                 pip_updates=False, pip_feedback_url=receiver.url)
    with TestClient(create_app(s)) as c:
        assert c.get("/api/v1/reports/settings").json()["can_send"] is True
        assert c.post("/api/v1/reports/preview", json={"kind": "idea", "note": " "}).status_code == 422
        idea = c.post("/api/v1/reports/preview", json={"kind": "idea", "note": "Print a summary, mail reader@example.com"}).json()
        assert [f["name"] for f in idea["files"]] == ["note.txt", "summary.json"]
        assert "reader@example.com" not in json.dumps(idea)
        assert not receiver.reports  # shown, not sent
        bug = c.post("/api/v1/reports/preview", json={"note": "It stopped"}).json()
        for p in (idea, bug):
            assert c.post(f"/api/v1/reports/{p['id']}/send", json={"contact": "reader@example.com"}).status_code == 200
            got = receiver.reports[-1]
            assert got["files"] == {f["name"]: f["text"] for f in p["files"]}
            assert got["kind"] == p["kind"] and got["contact"] == "reader@example.com"
            assert c.post(f"/api/v1/reports/{p['id']}/send", json={}).status_code == 404  # gone once sent


def test_a_failed_send_keeps_the_report(tmp_path: Path) -> None:
    s = Settings(pip_db_path=str(tmp_path / "pip.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"), pip_voices_dir=str(tmp_path / "voices"),
                 pip_updates=False, pip_feedback_url="http://127.0.0.1:9/v1/feedback")
    with TestClient(create_app(s)) as c:
        p = c.post("/api/v1/reports/preview", json={"kind": "idea", "note": "Print a summary"}).json()
        r = c.post(f"/api/v1/reports/{p['id']}/send", json={})
        assert r.status_code == 502 and "Could not reach" in r.json()["detail"]
        saved = c.post(f"/api/v1/reports/{p['id']}/save").json()
        assert "labels=enhancement" in saved["issue_url"] and Path(saved["path"]).is_file()


@pytest.mark.parametrize(("answer", "says"), [(b'{"ok": false, "message": "busy"}', "Too many reports"),
                                              (b"<html>Google error page</html>", "could not take"), (b"[]", "could not take")])
def test_a_refused_report_is_never_called_sent(tmp_path: Path, receiver: FakeFeedback, answer: bytes, says: str) -> None:
    receiver.answer = answer
    s = Settings(pip_db_path=str(tmp_path / "pip.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"), pip_voices_dir=str(tmp_path / "voices"),
                 pip_updates=False, pip_feedback_url=receiver.url)
    with TestClient(create_app(s)) as c:
        p = c.post("/api/v1/reports/preview", json={"kind": "idea", "note": "Print a summary"}).json()
        r = c.post(f"/api/v1/reports/{p['id']}/send", json={})
        assert r.status_code == 502 and says in r.json()["detail"]
