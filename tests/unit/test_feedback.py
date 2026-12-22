"""Reports and ideas sent to the developer's own server (ADR-078): what is sent, what the receiver takes and refuses."""
from __future__ import annotations

import importlib.util
import json
import threading
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.reports.report import can_send

_spec = importlib.util.spec_from_file_location("feedback_server", Path(__file__).parents[2] / "tools" / "feedback_server.py")
assert _spec and _spec.loader
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)

GOOD = {"id": "0123456789abcdef", "kind": "idea", "contact": "", "files": {"note.txt": "Print a summary"}}


@pytest.fixture()
def receiver(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    box = tmp_path / "box"
    server = fs.make_server(box, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}{fs.PATH}", box
    server.shutdown()
    server.server_close()


def post(url: str, body: object, sender: str = "203.0.113.5") -> int:
    return httpx.post(url, json=body, headers={"X-Forwarded-For": sender}).status_code


def test_only_whole_reports_are_kept_and_nothing_can_be_read_back(receiver: tuple[str, Path], capsys) -> None:  # type: ignore[no-untyped-def]
    url, box = receiver
    assert post(url, GOOD) == 201
    assert post(url, GOOD) == 201  # sent twice (a lost answer): kept once
    bad = [[], {**GOOD, "kind": "spam"}, {**GOOD, "id": "../../etc/passwd"}, {**GOOD, "files": {"../x.txt": "a"}},
           {**GOOD, "files": {}}, {**GOOD, "contact": "x" * 201}, {**GOOD, "files": {"note.txt": 3}}]
    for i, b in enumerate(bad):
        assert post(url, b, f"203.0.113.{i + 10}") == 400
    assert post(url, {**GOOD, "files": {"note.txt": "x" * fs.MAX_BODY}}, "203.0.113.99") == 413
    assert [p.name for p in box.iterdir()] == ["0123456789abcdef.json"]
    assert "203.0.113" not in (box / "0123456789abcdef.json").read_text()  # no sender address
    assert httpx.get(url).status_code == 404
    assert httpx.get(url + "/0123456789abcdef").status_code == 404
    assert fs.main(["list", "--dir", str(box)]) == 0
    assert "Print a summary" in capsys.readouterr().out


def test_floods_are_refused(receiver: tuple[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    url, _ = receiver
    codes = [post(url, {**GOOD, "id": f"{i:016x}"}) for i in range(fs.PER_SENDER + 1)]
    assert codes == [201] * fs.PER_SENDER + [429]
    # a made-up first entry does not make a new sender: the front end's own entry is the last one
    assert post(url, {**GOOD, "id": "f" * 16}, "198.51.100.7, 203.0.113.5") == 429
    assert post(url, {**GOOD, "id": "e" * 16}, "203.0.113.6") == 201
    monkeypatch.setattr(fs, "MAX_STORED", 1)
    assert post(url, {**GOOD, "id": "d" * 16}, "203.0.113.7") == 507


def test_a_stranger_cannot_send_control_codes_to_the_terminal() -> None:
    assert "\x1b" not in fs.printable("\x1b[2Jhello\n")


def test_reports_travel_only_over_https() -> None:
    assert can_send("https://feedback.example.com/v1/feedback") and can_send("http://127.0.0.1:1/x")
    assert not can_send("") and not can_send("http://feedback.example.com/v1/feedback")


def test_the_app_sends_exactly_what_it_showed(tmp_path: Path, receiver: tuple[str, Path]) -> None:
    url, box = receiver
    s = Settings(pip_db_path=str(tmp_path / "pip.db"), pip_transport="none", pip_use_keyring=False, pip_stt_preload=False,
                 pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"), pip_voices_dir=str(tmp_path / "voices"),
                 pip_updates=False, pip_feedback_url=url)
    with TestClient(create_app(s)) as c:
        assert c.get("/api/v1/reports/settings").json()["can_send"] is True
        assert c.post("/api/v1/reports/preview", json={"kind": "idea", "note": " "}).status_code == 422
        idea = c.post("/api/v1/reports/preview", json={"kind": "idea", "note": "Print a summary, mail reader@example.com"}).json()
        assert [f["name"] for f in idea["files"]] == ["note.txt", "summary.json"]
        assert "reader@example.com" not in json.dumps(idea)
        assert not box.exists() or not list(box.iterdir())  # shown, not sent
        bug = c.post("/api/v1/reports/preview", json={"note": "It stopped"}).json()
        for p in (idea, bug):
            assert c.post(f"/api/v1/reports/{p['id']}/send", json={"contact": "reader@example.com"}).status_code == 200
            got = json.loads((box / f"{p['id']}.json").read_text(encoding="utf-8"))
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
