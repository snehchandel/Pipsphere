"""Merging a meeting recorded in parts: the recording stopped and was started again. The audio is joined in time
order, the lines move to their place, names carry over, the notes say what happened, the other parts go."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.meetings.service import SR, wav_header

from tests.support.meeting_audio import ScriptedSegmentsSTT

FIRST = [(0.5, 2.0, "Welcome to the planning session."), (2.5, 5.5, "First item is the garden fence.")]
SECOND = [(0.5, 3.0, "Picking up where we left off."), (3.5, 5.5, "The fence gets painted in May.")]


def _pcm(seconds: float, seed: int) -> bytes:
    return (np.random.default_rng(seed).normal(0, 2000, int(SR * seconds))).astype("<i2").tobytes()


def _client(tmp_path: Path) -> TestClient:
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    return TestClient(create_app(s))


def _import(c: TestClient, lines, pcm: bytes, title: str, start: str, end: str) -> str:  # type: ignore[no-untyped-def]
    ms = c.app.state.services.meetings  # type: ignore[attr-defined]
    ms.stt = ScriptedSegmentsSTT(lines)
    mid = c.post(f"/api/v1/meetings/import?filename=a.wav&title={title}", content=wav_header(len(pcm)) + pcm).json()["id"]
    assert ms.wait_idle(30)
    ms.repo.update(mid, started_at=start, ended_at=end)
    return str(mid)


def test_two_parts_become_one_meeting_with_a_note(tmp_path: Path) -> None:
    with _client(tmp_path) as c:
        ms = c.app.state.services.meetings  # type: ignore[attr-defined]
        a_pcm, b_pcm = _pcm(6, 1), _pcm(6, 2)
        # given out of order: the merge goes by start time
        b = _import(c, SECOND, b_pcm, "Meeting", "2026-03-02T10:12:00Z", "2026-03-02T10:12:06Z")
        a = _import(c, FIRST, a_pcm, "Garden club", "2026-03-02T10:00:00Z", "2026-03-02T10:00:06Z")
        first_key = c.get(f"/api/v1/meetings/{a}").json()["segments"][0]["speaker_key"]
        c.put(f"/api/v1/meetings/{a}/speakers/{first_key}", json={"name": "Ana", "remember": False})

        assert c.post("/api/v1/meetings/merge", json={"ids": [a]}).status_code == 422  # one part is not a merge
        assert c.post("/api/v1/meetings/merge", json={"ids": [a, "meet_nope"]}).status_code == 404
        r = c.post("/api/v1/meetings/merge", json={"ids": [b, a]})
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["id"] == a and out["merged"] == [b] and out["duration_s"] == 12.0
        assert out["not_recorded_s"] == 714.0  # 10:00:06 to 10:12:00

        m = c.get(f"/api/v1/meetings/{a}").json()
        assert m["title"] == "Garden club" and m["duration_s"] == 12.0
        assert m["ended_at"].startswith("2026-03-02T10:12:06")
        assert [x["text"] for x in m["segments"]] == [t for *_, t in FIRST + SECOND]
        assert [x["start_s"] for x in m["segments"]] == [0.5, 2.5, 6.5, 9.5]  # the second part starts at 6 s
        assert [x["idx"] for x in m["segments"]] == [0, 1, 2, 3]
        assert "Merged from 2 recordings, since the recording was stopped partway through" in m["notes"]  # private-ok (the app's own wording)
        assert "0:06 into this recording" in m["notes"] and "about 11:54 in between was not recorded" in m["notes"]
        ana = m["segments"][0]["speaker_key"]
        assert {sp["key"]: sp["name"] for sp in m["speakers"]}[ana] == "Ana"
        assert c.get(f"/api/v1/meetings/{a}/audio").content == wav_header(len(a_pcm) + len(b_pcm)) + a_pcm + b_pcm

        assert c.get(f"/api/v1/meetings/{b}").status_code == 404
        assert not list(Path(m["audio_path"]).parent.glob(f"{b}*"))
        hits = c.get("/api/v1/meetings/search?q=painted").json()["hits"]
        assert hits and all(h["meeting_id"] == a for h in hits)
        assert ms.repo.get(a)["summary_status"] == "NONE"


def test_a_part_still_recording_or_trimmed_is_refused(tmp_path: Path) -> None:
    with _client(tmp_path) as c:
        ms = c.app.state.services.meetings  # type: ignore[attr-defined]
        a = _import(c, FIRST, _pcm(6, 1), "One", "2026-03-02T10:00:00Z", "2026-03-02T10:00:06Z")
        b = _import(c, SECOND, _pcm(6, 2), "Two", "2026-03-02T10:05:00Z", "2026-03-02T10:05:06Z")
        ms.repo.update(b, status="RECORDING")
        assert c.post("/api/v1/meetings/merge", json={"ids": [a, b]}).status_code == 409
        ms.repo.update(b, status="READY")
        assert c.post(f"/api/v1/meetings/{b}/trim", json={"start_s": 0.4}).status_code == 200
        assert ms.wait_idle(30)
        r = c.post("/api/v1/meetings/merge", json={"ids": [a, b]})
        assert r.status_code == 422 and "trim" in r.json()["detail"]
        assert c.get(f"/api/v1/meetings/{a}").json()["duration_s"] == 6.0  # nothing changed
