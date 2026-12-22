"""Recording from this PC (two tracks), and phones/apps streaming over /ws/record (ADR-043)."""
from __future__ import annotations

import io
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from service.capture import pc
from service.capture.pc import channel_of, looks_bluetooth
from service.config import Settings
from service.main import create_app
from starlette.websockets import WebSocketDisconnect

from tests.support.meeting_audio import ScriptedSegmentsSTT


def _settings(tmp_path: Path) -> Settings:
    return Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                    pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))


class ToneSource:  # TEST DOUBLE: stands in for a capture thread (a sine on the mic, noise bursts on "pc")
    def __init__(self, kind: str, device_id: str | None) -> None:
        self.kind, self.device_id, self.name = kind, device_id, f"Test {kind}"
        self.buf = np.zeros(0, dtype=np.float32)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.error, self.level = "", 0.0
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        n = 0
        while not self.stop.is_set():
            t = np.arange(n, n + 320) / 16000
            x = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32) if self.kind == "mic" else \
                np.zeros(320, np.float32)
            n += 320
            with self.lock:
                self.buf = np.concatenate((self.buf, x))
            time.sleep(0.02)

    take = pc._Source.take


def test_pc_recording_writes_a_meeting_and_both_tracks(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(pc, "_Source", ToneSource)
    monkeypatch.setattr(pc, "PC_SOUND_SUPPORTED", True)  # loopback as on Windows (the test source stands in)
    with TestClient(create_app(_settings(tmp_path))) as c:
        ms = c.app.state.services.meetings  # type: ignore[attr-defined]
        ms.stt = ScriptedSegmentsSTT([(0.0, 0.8, "Hello from the PC.")])
        r = c.post("/api/v1/recording/start", json={"title": "Call with Sam"}).json()
        mid = r["meeting_id"]
        assert c.post("/api/v1/recording/start", json={}).status_code == 409  # one at a time
        time.sleep(1.2)
        end = time.monotonic() + 5
        while (st := c.get("/api/v1/recording").json()["pc"])["mic"]["level"] <= 0.05 and time.monotonic() < end:
            time.sleep(0.05)  # the level is of the last few ms: low for a moment when a busy machine starves the source
        assert st["active"] and st["mic"]["level"] > 0.05 and st["pc_sound"]["on"]
        c.post("/api/v1/recording/pause")
        paused_at = c.get("/api/v1/recording").json()["pc"]["seconds"]
        time.sleep(0.6)
        assert c.get("/api/v1/recording").json()["pc"]["seconds"] == paused_at  # paused audio is dropped
        c.post("/api/v1/recording/resume")
        time.sleep(0.5)
        assert c.post("/api/v1/recording/stop").json()["queued"]
        assert ms.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["title"] == "Call with Sam" and m["source"] == "PC" and m["status"] == "READY"
        assert m["duration_s"] > 1.0
        tracks = ms.dir / f"{mid}.tracks.raw"
        assert tracks.stat().st_size == int(m["duration_s"] * 16000) * 4 or abs(tracks.stat().st_size / 4 / 16000 - m["duration_s"]) < 0.2
        assert channel_of(tracks, 0.0, 0.8) == "room"
        assert c.post("/api/v1/recording/stop").status_code == 409


def test_mac_records_the_microphone_only(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """macOS has no loopback in soundcard: PC sound is offered as unavailable and a request for it is ignored."""
    monkeypatch.setattr(pc, "_Source", ToneSource)
    monkeypatch.setattr(pc, "PC_SOUND_SUPPORTED", False)
    with TestClient(create_app(_settings(tmp_path))) as c:
        ms = c.app.state.services.meetings  # type: ignore[attr-defined]
        ms.stt = ScriptedSegmentsSTT([(0.0, 0.8, "Hello from the Mac.")])
        c.post("/api/v1/recording/start", json={"title": "Mic only"})
        time.sleep(0.6)
        st = c.get("/api/v1/recording").json()["pc"]
        assert st["active"] and not st["pc_sound"]["on"]
        assert c.post("/api/v1/recording/stop").json()["queued"]
        assert ms.wait_idle(30)


def test_room_and_call_are_clustered_apart(tmp_path) -> None:  # type: ignore[no-untyped-def]
    tracks = tmp_path / "x.tracks.raw"
    st = np.zeros((16000 * 4, 2), dtype="<i2")
    st[: 16000 * 2, 0] = 8000   # 0-2 s: loud on the mic (the room)
    st[16000 * 2:, 1] = 8000    # 2-4 s: loud in the PC's sound (the call)
    st[16000 * 2:, 0] = 2000    # ...which the mic also hears, quieter (speakers, not headphones)
    tracks.write_bytes(st.tobytes())
    assert channel_of(tracks, 0.2, 1.8) == "room" and channel_of(tracks, 2.2, 3.8) == "call"
    assert channel_of(tmp_path / "none.raw", 0, 1) is None
    assert looks_bluetooth("Headset (WH-1000XM5 Hands-Free)") and not looks_bluetooth("Microphone (Realtek(R) Audio)")


def _webm_bytes() -> bytes:
    import av

    buf = io.BytesIO()
    with av.open(buf, mode="w", format="webm") as out:
        s = out.add_stream("libopus", rate=48000)
        s.layout = "mono"  # type: ignore[attr-defined]
        t = np.arange(48000 * 2) / 48000
        x = (0.3 * np.sin(2 * np.pi * 300 * t)).astype(np.float32).reshape(1, -1)
        for i in range(0, x.shape[1], 960):
            f = av.AudioFrame.from_ndarray(x[:, i:i + 960], format="flt", layout="mono")
            f.sample_rate = 48000
            for p in s.encode(f):
                out.mux(p)
        for p in s.encode(None):
            out.mux(p)
    return buf.getvalue()


def test_phone_streams_pcm_and_webm_over_the_websocket(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = _settings(tmp_path)
    with TestClient(create_app(s)) as c:
        ms = c.app.state.services.meetings  # type: ignore[attr-defined]
        ms.stt = ScriptedSegmentsSTT([(0.0, 0.8, "Hi from my phone.")])
        code = c.post("/api/v1/apps/pair-code", json={"name": "Pixel"}).json()["code"]
        c.app.state.services.lan.stop()  # type: ignore[attr-defined]  (pairing turned it on)
        key = c.post("/api/v1/pair", json={"code": code}).json()["key"]
        pcm = (np.sin(np.arange(8000 * 3) / 5) * 4000).astype("<i2").tobytes()  # 3 s at 8 kHz
        with c.websocket_connect(f"/ws/record?key={key}") as ws:
            ws.send_json({"type": "start", "title": "Coffee chat", "format": "pcm16", "rate": 8000})
            mid = ws.receive_json()["meeting_id"]
            for i in range(0, len(pcm), 1601):  # odd-sized messages: the odd byte carries over
                ws.send_bytes(pcm[i:i + 1601])
            ws.send_json({"type": "stop"})
            assert ws.receive_json() == {"type": "stopped", "meeting_id": mid}
        assert ms.wait_idle(30)
        m = c.get(f"/api/v1/meetings/{mid}").json()
        assert m["source"] == "PHONE" and m["title"] == "Coffee chat" and abs(m["duration_s"] - 3.0) < 0.05
        with c.websocket_connect(f"/ws/record?key={key}") as ws:
            ws.send_json({"type": "start", "format": "webm"})
            mid2 = ws.receive_json()["meeting_id"]
            data = _webm_bytes()
            for i in range(0, len(data), 3000):
                ws.send_bytes(data[i:i + 3000])
            ws.send_json({"type": "stop"})
            assert ws.receive_json()["type"] == "stopped"
        assert ms.wait_idle(30)
        assert abs(c.get(f"/api/v1/meetings/{mid2}").json()["duration_s"] - 2.0) < 0.15
        reader = c.post("/api/v1/apps", json={"name": "Reader", "scopes": ["meetings:read"]}).json()["key"]
        with pytest.raises(WebSocketDisconnect) as refused, c.websocket_connect(f"/ws/record?key={reader}") as ws:
            ws.receive_json()
        assert refused.value.code == 4403  # a key without the 'record' permission
