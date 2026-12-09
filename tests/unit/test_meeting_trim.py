"""Trimming a recording to the meeting: it started late into the recording and/or the recording ran on after it.
Audio and lines outside go, the lines kept move to the new start, the summary is redone, the trimmed audio is kept
and can be put back."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from service.config import Settings
from service.main import create_app
from service.meetings import service as meeting_service
from service.meetings.service import SR, trim_audio, trimmed, untrim_audio, wav_header

from tests.support.meeting_audio import ScriptedSegmentsSTT

LINES = [(0.5, 2.0, "Testing, is this on?"), (3.0, 5.0, "Good morning everyone."), (5.2, 7.0, "Morning, let's start."),
         (7.2, 9.5, "First the budget."), (10.0, 11.5, "Someone else talking after the meeting.")]


def _pcm(seconds: float, seed: int = 2) -> bytes:
    return (np.random.default_rng(seed).normal(0, 2000, int(SR * seconds))).astype("<i2").tobytes()


def test_trim_audio_keeps_both_ends_and_puts_them_back(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(meeting_service, "COPY_CHUNK", 10_000)  # many chunks: the in-place shifts must not overlap
    pcm = _pcm(10)
    wav = tmp_path / "m.wav"
    wav.write_bytes(wav_header(len(pcm)) + pcm)
    tracks = tmp_path / "m.tracks.raw"
    stereo = _pcm(20, seed=3)  # 10 s of int16 stereo
    tracks.write_bytes(stereo)

    assert trim_audio(wav, 2.0, 8.0) == (2.0, 6.0)
    assert wav.read_bytes() == wav_header(6 * SR * 2) + pcm[2 * SR * 2: 8 * SR * 2]
    assert tracks.read_bytes() == stereo[2 * SR * 4: 8 * SR * 4]
    assert trimmed(wav) == (2.0, 2.0)
    assert trim_audio(wav, 1.0, 4.0) == (1.0, 3.0)  # a second trim: everything taken off is kept, in order
    assert trimmed(wav) == (3.0, 4.0)
    assert trim_audio(wav, 0.5, None) == (0.5, 2.5)  # only the start

    assert untrim_audio(wav) == 10.0
    assert wav.read_bytes() == wav_header(len(pcm)) + pcm  # byte for byte as recorded
    assert tracks.read_bytes() == stereo
    assert trimmed(wav) == (0.0, 0.0)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["m.tracks.raw", "m.wav"]


def _client(tmp_path: Path) -> TestClient:
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    return TestClient(create_app(s))


def test_trim_meeting_keeps_the_middle_and_redoes_the_summary(tmp_path: Path) -> None:
    with _client(tmp_path) as c:
        ms = c.app.state.services.meetings  # type: ignore[attr-defined]
        ms.stt = ScriptedSegmentsSTT(LINES)
        pcm = _pcm(12)
        mid = c.post("/api/v1/meetings/import?filename=a.wav&title=Sync", content=wav_header(len(pcm)) + pcm).json()["id"]
        assert ms.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert len(m["segments"]) == 5 and m["trimmed"] == {"start_s": 0, "end_s": 0} and not m["trimming"]
        started = datetime.fromisoformat(m["started_at"])
        keys = {sp["key"] for sp in m["speakers"]}
        c.put(f"/api/v1/meetings/{mid}/speakers/{m['segments'][1]['speaker_key']}", json={"name": "Ana", "remember": False})

        for bad in ({"end_s": 13.0}, {"start_s": 6.0, "end_s": 9.0}, {"start_s": 0}):  # too long, < 5 s kept, no change
            assert c.post(f"/api/v1/meetings/{mid}/trim", json=bad).status_code == 422, bad
        assert c.post(f"/api/v1/meetings/{mid}/untrim").status_code == 422  # nothing trimmed yet
        r = c.post(f"/api/v1/meetings/{mid}/trim", json={"start_s": 2.5, "end_s": 9.0}).json()
        assert r == {"queued": True, "start_s": 2.5, "end_s": 9.0, "cut_off_s": 5.5}
        assert ms.wait_idle(30)

        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["status"] == "READY" and m["duration_s"] == 6.5 and m["trimmed"] == {"start_s": 2.5, "end_s": 3.0}
        assert [x["text"] for x in m["segments"]] == [t for _, _, t in LINES[1:4]]
        assert [(x["start_s"], x["end_s"]) for x in m["segments"]] == [(0.5, 2.5), (2.7, 4.5), (4.7, 6.5)]  # moved by 2.5 s
        assert [x["idx"] for x in m["segments"]] == [0, 1, 2]
        assert (datetime.fromisoformat(m["started_at"]) - started).total_seconds() == 2  # 2.5 s, to the second
        assert "Ana" in [sp["name"] for sp in m["speakers"]]  # names stay; no new transcription
        assert {sp["key"] for sp in m["speakers"]} <= keys
        assert m["summary_status"] == "NONE"  # a trim never starts a summary by itself
        assert c.get(f"/api/v1/meetings/{mid}/audio").content[44:] == pcm[int(2.5 * SR) * 2: 9 * SR * 2]
        assert not c.get("/api/v1/meetings/search?q=Someone").json()["hits"]

        assert c.post(f"/api/v1/meetings/{mid}/untrim").json()["queued"]
        assert ms.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["duration_s"] == 12.0 and m["trimmed"] == {"start_s": 0, "end_s": 0} and len(m["segments"]) == 5
        assert m["segments"][1]["start_s"] == 3.0
        assert datetime.fromisoformat(m["started_at"]) == started  # back where it was
        ana = next(x["speaker_key"] for x in m["segments"] if x["text"] == "Good morning everyone.")
        assert {sp["key"]: sp["name"] for sp in m["speakers"]}[ana] == "Ana"  # carried over at the right time

        assert c.delete(f"/api/v1/meetings/{mid}").status_code == 200
        assert not list(Path(m["audio_path"]).parent.glob(f"{mid}*"))


def test_trimming_only_the_end(tmp_path: Path) -> None:
    with _client(tmp_path) as c:
        ms = c.app.state.services.meetings  # type: ignore[attr-defined]
        ms.stt = ScriptedSegmentsSTT(LINES)
        pcm = _pcm(12)
        mid = c.post("/api/v1/meetings/import?filename=a.wav&title=Sync", content=wav_header(len(pcm)) + pcm).json()["id"]
        assert ms.wait_idle(30)
        assert c.post(f"/api/v1/meetings/{mid}/trim", json={"end_s": 9.8}).status_code == 200
        assert ms.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["duration_s"] == 9.8 and len(m["segments"]) == 4 and m["segments"][0]["start_s"] == 0.5
