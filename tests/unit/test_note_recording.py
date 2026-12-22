"""Long voice notes on PIP's microphone (ADR-054): to disk, transcribed in pieces, tidied in parts, started from the app."""
from __future__ import annotations

import json
import struct
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from service.api import routes_desk
from service.capture import pc
from service.capture.pc import choose_mic
from service.config import Settings
from service.main import create_app
from service.meetings.local_ai import LocalAI
from service.meetings.service import wav_header
from service.notes.recording import WINDOW_S, NoteRecorder, quiet_cut
from service.notes.store import NoteStore
from service.notes.voice import PART_CHARS, VoiceNotes, parts, summary_ok
from service.protocol.frames import AckStatus, Activity, FrameType
from service.speech.pipeline import VoicePipeline
from service.storage.db import Database
from service.tags import TagRepo

from tests.support.fake_ollama import FakeOllama

SR = 16000


class _Pieces:  # test double for speech-to-text: one line per piece it is given
    def __init__(self, lines: list[str] | None = None) -> None:
        self.lines = lines
        self.seconds: list[float] = []

    def transcribe_segments(self, audio: Any, on_segment: Any = None) -> list[tuple[float, float, str]]:
        self.seconds.append(len(audio) / SR)
        if self.lines is None:
            return [(0.0, 1.0, f"Piece {len(self.seconds)} of the shed plan.")]
        return [(0.0, 1.0, self.lines.pop(0))] if self.lines else []


def _until(pred: Any, t: float = 10.0) -> None:
    end = time.time() + t
    while time.time() < end and not pred():
        time.sleep(0.02)
    assert pred()


def _recorder(tmp_path: Path, stt: Any, made: list[str], events: list[tuple[str, dict[str, Any]]]) -> NoteRecorder:
    def make(text: str, progress: Any) -> dict[str, Any]:
        progress("tidying", 0.5)
        made.append(text)
        return {"id": f"note_{len(made)}", "title": "Shed plan", "engine": "rules"}
    return NoteRecorder(tmp_path / "notes_audio", stt, make, lambda k, p: events.append((k, dict(p))))


def test_a_long_recording_goes_to_disk_and_is_transcribed_in_pieces(tmp_path) -> None:  # type: ignore[no-untyped-def]
    stt, made, events = _Pieces(), [], []
    rec = _recorder(tmp_path, stt, made, events)
    rec.start(9)
    assert rec.owns(9) and rec.recording()["state"] == "recording"
    second = (np.sin(np.arange(SR) / 3.0) * 8000).astype("<i2").tobytes()
    for seq in range(int(WINDOW_S * 2.2)):  # 4.4 minutes, one second per write
        rec.data(9, second, None)
    assert rec.recording()["seconds"] == pytest.approx(WINDOW_S * 2.2, abs=0.1)
    rec.end(9)
    _until(lambda: rec.status["state"] == "saved")
    assert len(stt.seconds) == 3 and all(s <= WINDOW_S + 0.1 for s in stt.seconds)  # never the whole hour at once
    assert sum(stt.seconds) == pytest.approx(WINDOW_S * 2.2, abs=0.5)
    assert made == ["Piece 1 of the shed plan. Piece 2 of the shed plan. Piece 3 of the shed plan."]
    assert (tmp_path / "notes_audio" / "note_1.wav").exists()  # the recording stays beside its page
    assert not list((tmp_path / "notes_audio").glob("rec-*.wav"))
    states = [p["state"] for k, p in events if k == "note_recording"]
    assert states[0] == "recording" and "transcribing" in states and "tidying" in states and states[-1] == "saved"
    assert ("notes_updated", {"id": "note_1", "source": "pip"}) in events


def test_a_recording_with_nothing_said_makes_no_page(tmp_path) -> None:  # type: ignore[no-untyped-def]
    made: list[str] = []
    rec = _recorder(tmp_path, _Pieces([]), made, [])
    rec.start(3)
    rec.data(3, bytes(SR * 2 * 5))
    rec.end(3)
    _until(lambda: rec.status["state"] == "empty")
    assert made == [] and not list((tmp_path / "notes_audio").glob("*.wav"))


def test_the_name_said_first_is_not_part_of_the_note(tmp_path) -> None:  # type: ignore[no-untyped-def]
    made: list[str] = []
    rec = _recorder(tmp_path, _Pieces(["Note. The gate code changed."]), made, [])
    rec.start(4)
    rec.data(4, bytes(SR * 2 * 3))
    rec.end(4)
    _until(lambda: rec.status["state"] == "saved")
    assert made == ["The gate code changed."]


def test_an_unfinished_recording_becomes_a_note_at_the_next_start(tmp_path) -> None:  # type: ignore[no-untyped-def]
    folder = tmp_path / "notes_audio"
    folder.mkdir()
    left = folder / "rec-20261208-101500-5.wav"
    left.write_bytes(wav_header(0) + bytes(SR * 2 * 4))  # the PC stopped before the header got its length
    made: list[str] = []
    rec = _recorder(tmp_path, _Pieces(["The ladder is in the garage."]), made, [])
    rec.recover()
    _until(lambda: rec.status["state"] == "saved")
    assert made == ["The ladder is in the garage."] and (folder / "note_1.wav").exists()


def _dictation(tmp_path: Path, lines: list[str], pages: dict[str, list[str]],
               made: list[str], events: list[tuple[str, dict[str, Any]]]) -> NoteRecorder:
    rec = _recorder(tmp_path, _Pieces(lines), made, events)

    def append(nid: str, text: str) -> dict[str, Any] | None:
        if nid not in pages:
            return None
        pages[nid].append(text)
        return {"id": nid, "title": "Garden", "blocks": [{"body": b} for b in pages[nid]]}
    rec.append = append
    return rec


def test_dictation_adds_the_words_to_the_open_page(tmp_path) -> None:  # type: ignore[no-untyped-def]
    pages, made, events = {"note_garden": ["Seeds to buy."]}, [], []
    rec = _dictation(tmp_path, ["Water the tomatoes on Friday."], pages, made, events)
    rec.into("note_garden")
    rec.start(6, "PC")
    assert rec.recording()["into"] == "note_garden"
    rec.data(6, bytes(SR * 2 * 3))
    rec.end(6)
    _until(lambda: rec.status["state"] == "saved")
    assert pages["note_garden"] == ["Seeds to buy.", "Water the tomatoes on Friday."] and made == []  # no new note
    assert rec.status["into"] == "note_garden" and rec.status["text"] == "Water the tomatoes on Friday."
    assert not list((tmp_path / "notes_audio").glob("*.wav"))
    rec.start(7)  # the target is used once: the next recording is an ordinary note
    assert rec.recording()["into"] is None


def test_dictation_target_expires_and_survives_a_crash(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    pages: dict[str, list[str]] = {"note_garden": []}
    made: list[str] = []
    rec = _dictation(tmp_path, ["Prune the roses."], pages, made, [])
    rec.into("note_garden")
    t0 = time.time()
    monkeypatch.setattr("service.notes.recording.time.time", lambda: t0 + 60)  # PIP never started: too late now
    rec.start(8)
    assert rec.recording()["into"] is None
    monkeypatch.undo()
    folder = tmp_path / "notes_audio"
    (folder / "rec-20261208-101500-9@note_garden.wav").write_bytes(wav_header(0) + bytes(SR * 2 * 2))
    rec.recover()
    _until(lambda: pages["note_garden"] == ["Prune the roses."])


def test_dictation_into_a_deleted_page_makes_a_note_instead(tmp_path) -> None:  # type: ignore[no-untyped-def]
    made: list[str] = []
    rec = _dictation(tmp_path, ["Call the plumber."], {}, made, [])
    rec.into("note_gone")
    rec.start(5)
    rec.data(5, bytes(SR * 2 * 2))
    rec.end(5)
    _until(lambda: rec.status["state"] == "saved")
    assert made == ["Call the plumber."]  # nothing said is lost


def test_quiet_cut_lands_in_the_pause() -> None:
    audio = np.ones(SR * 20, dtype=np.float32) * 0.5
    audio[int(SR * 14.0): int(SR * 14.3)] = 0.0  # a pause at 14 s
    assert 14.0 <= quiet_cut(audio, 18.0) <= 14.3


def test_long_text_is_tidied_part_by_part(tmp_path) -> None:  # type: ignore[no-untyped-def]
    sentence = "The blue shed needs a new roof before the rain comes. "
    text = sentence * (PART_CHARS // len(sentence) * 2 + 5)
    pieces = parts(text.strip())
    assert len(pieces) == 3 and all(len(p) <= PART_CHARS for p in pieces) and " ".join(pieces) == text.strip()
    ollama = FakeOllama()
    try:
        db = Database(str(tmp_path / "t.db"))
        vn = VoiceNotes(NoteStore(db), TagRepo(db), LocalAI(ollama.url, model="gemma4:e4b"), mode=lambda: "local",
                        vocabulary=list, topics=list)
        stages: list[tuple[str, float]] = []
        note = vn.make(text, progress=lambda st, p: stages.append((st, p)))
        assert note["engine"] == "local/gemma4:e4b" and note["engine_note"] == ""
        assert len(ollama.chats) == 3  # one request per part, each well inside the local model's context
        assert note["body_md"].count("## The blue shed needs") == 3
        assert [p for _, p in stages] == [0.0, 1 / 3, 2 / 3, 1.0]
        ollama.reply = {"title": "Roof", "markdown": "Roof repair costs 900 pounds on Friday.", "tags": []}
        kept = vn.make(text)  # every part invents a number: every part keeps the spoken words
        assert kept["engine"] == "rules" and "never said" in kept["engine_note"]
        assert "900" not in kept["body_md"] and kept["body_md"].startswith("The blue shed needs a new roof")
    finally:
        ollama.close()


def _audio_file(path: Path, seconds: float = 2.0, rate: int = 44100, channels: int = 2) -> Path:
    """A WAV like a phone or a PC would save it (not 16 kHz mono), so the upload is really converted."""
    t = np.arange(int(seconds * rate)) / rate
    tone = (np.sin(2 * np.pi * 220 * t) * 6000).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(tone, channels).tobytes())
    return path


def test_an_uploaded_audio_file_becomes_a_note_with_a_summary(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ollama = FakeOllama()
    try:
        db = Database(str(tmp_path / "t.db"))
        store = NoteStore(db)
        folder = store.add_folder("Lectures")
        vn = VoiceNotes(store, TagRepo(db), LocalAI(ollama.url, model="gemma4:e4b"), mode=lambda: "local",
                        vocabulary=list, topics=list)
        events: list[tuple[str, dict[str, Any]]] = []
        rec = NoteRecorder(tmp_path / "notes_audio", _Pieces(["The shed roof leaks. Buy tar on Saturday. Call Ana."]),
                           lambda text, progress, source="pip", **kw: vn.make(text, source, progress=progress, **kw),
                           lambda k, p: events.append((k, dict(p))))
        st = rec.import_file(_audio_file(tmp_path / "Shed memo.wav"), "Shed memo", folder["id"])
        assert st["state"] == "transcribing" and st["source"] == "upload" and st["seconds"] == pytest.approx(2.0, abs=0.05)
        _until(lambda: rec.status["state"] == "saved")
        note = store.get(rec.status["note_id"])
        assert note is not None and note["source"] == "upload" and note["folder_id"] == folder["id"]
        assert note["body_md"].startswith("## Summary\n\n- The shed roof leaks.\n- Buy tar on Saturday.\n\n---\n\n")
        assert "- Call Ana." in note["body_md"]  # the whole recording is still on the page, under the summary
        assert note["raw_transcript"] == "The shed roof leaks. Buy tar on Saturday. Call Ana."
        audio = tmp_path / "notes_audio"
        assert (audio / f"{note['id']}.wav").exists() and not list(audio.glob("rec-*"))  # WAV kept, options gone
        states = [p["state"] for k, p in events if k == "note_recording"]
        assert "summarizing" in states and all(p.get("name") == "Shed memo" for k, p in events if k == "note_recording")
        assert ("notes_updated", {"id": note["id"], "source": "upload"}) in events
    finally:
        ollama.close()


def test_a_summary_says_only_what_was_said(tmp_path) -> None:  # type: ignore[no-untyped-def]
    said = "The shed roof leaks. Buy tar on Saturday."
    assert summary_ok(said, ["The shed roof leaks."]) == (True, "")
    assert not summary_ok(said, ["Tar costs 900 pounds."])[0]
    ollama = FakeOllama()
    try:
        db = Database(str(tmp_path / "t.db"))
        vn = VoiceNotes(NoteStore(db), TagRepo(db), LocalAI(ollama.url, model="gemma4:e4b"), mode=lambda: "local",
                        vocabulary=list, topics=list)
        sentence = "The blue shed needs a new roof before the rain comes. "
        points, why = vn.summarize(sentence * (PART_CHARS // len(sentence) * 2 + 5))
        assert why == "" and points == ["The blue shed needs a new roof before the rain comes."] * 6  # two a part, merged
        assert len(ollama.chats) == 4  # three parts, then their points merged
        ollama.reply = {"points": ["Tar costs 900 pounds."]}
        assert vn.summarize(said) == ([], "summary not used (the number 900 was never said)")
        off = VoiceNotes(NoteStore(db), TagRepo(db), None, mode=lambda: "off", vocabulary=list, topics=list)
        assert off.summarize(said) == ([], "local AI is off for voice notes")
    finally:
        ollama.close()


def test_an_upload_the_pc_stopped_in_the_middle_of_is_finished_the_same_way(tmp_path) -> None:  # type: ignore[no-untyped-def]
    folder = tmp_path / "notes_audio"
    folder.mkdir()
    left = folder / "rec-20261208-101500-upload.wav"
    left.write_bytes(wav_header(SR * 2 * 3) + bytes(SR * 2 * 3))
    left.with_suffix(".json").write_text(json.dumps({"source": "upload", "folder_id": "fld_1", "summarize": True,
                                                     "name": "Memo"}), encoding="utf-8")
    calls: list[dict[str, Any]] = []

    def make(text: str, progress: Any, **kw: Any) -> dict[str, Any]:
        calls.append({"text": text, **kw})
        return {"id": "note_9", "title": "Memo"}
    rec = NoteRecorder(folder, _Pieces(["The ladder is in the garage."]), make, lambda k, p: None)
    rec.recover()
    _until(lambda: rec.status["state"] == "saved")
    assert calls == [{"text": "The ladder is in the garage.", "source": "upload", "folder_id": "fld_1", "summarize": True}]
    assert rec.status["source"] == "upload" and not left.with_suffix(".json").exists()


def test_notes_import_api(tmp_path) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"),
                 pip_tutorial=False)
    with TestClient(create_app(s)) as c:
        services = c.app.state.services  # type: ignore[attr-defined]
        services.note_recorder.stt = _Pieces(["Ask the vet about the cat's jab."])
        wav = _audio_file(tmp_path / "vet.wav", 1.5, 48000, 1).read_bytes()
        assert c.post("/api/v1/notes/import?filename=vet.wav", content=b"").status_code == 422
        bad = c.post("/api/v1/notes/import?filename=vet.mp3", content=b"this is not audio at all" * 40)
        assert bad.status_code == 422 and "Couldn't read" in bad.json()["detail"]
        assert c.post("/api/v1/notes/import?filename=vet.wav&folder_id=nope", content=wav).status_code == 404
        r = c.post("/api/v1/notes/import?filename=vet.wav", content=wav)
        assert r.status_code == 200 and r.json()["source"] == "upload" and r.json()["name"] == "vet"
        _until(lambda: services.note_recorder.status["state"] == "saved")
        st = c.get("/api/v1/notes/record").json()
        # the tests' local AI is a closed port: the note is made from the words, with no summary, never by Kimi
        assert st["state"] == "saved" and "no summary" in st["engine_note"]
        note = c.get(f"/api/v1/notes/{st['note_id']}").json()
        assert note["source"] == "upload" and "jab" in note["body_md"] and note["recording_seconds"] == 2


def test_note_streams_go_to_the_recorder(manager) -> None:  # type: ignore[no-untyped-def]
    calls: list[tuple[str, int]] = []

    class Rec:
        def owns(self, sid: int) -> bool:
            return sid == 12

        def start(self, sid: int) -> None:
            calls.append(("start", sid))

        def data(self, sid: int, pcm: bytes, seq: int | None = None) -> None:
            calls.append(("data", len(pcm)))

        def end(self, sid: int) -> None:
            calls.append(("end", sid))

    voice = VoicePipeline(manager, object(), lambda: None, lambda k, p: None)  # type: ignore[arg-type]
    voice.note_recorder = Rec()
    voice.start(12, int(Activity.NOTE))
    voice.data(12, bytes(640), 0)
    voice.end(12, 320)
    assert calls == [("start", 12), ("data", 640), ("end", 12)] and voice.streams == {}


def test_recording_from_the_app_needs_firmware_1_13(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    monkeypatch.setattr(routes_desk, "list_sources", lambda: {"microphones": []})  # this PC has no microphone
    with TestClient(create_app(s)) as c:
        services = c.app.state.services  # type: ignore[attr-defined]
        r = c.get("/api/v1/notes/record").json()
        assert r["state"] == "idle" and not r["can_start"] and r["mic"]["kind"] == "none"
        assert r["pip_why"] == "PIP isn't connected."
        assert c.post("/api/v1/notes/record/start").status_code == 409
        sent: list[tuple[int, bytes]] = []

        async def request(ftype: int, payload: bytes = b"", timeout: float = 5.0) -> int:
            sent.append((int(ftype), payload))
            return int(AckStatus.OK)

        monkeypatch.setattr(services.link, "linked", True)
        monkeypatch.setattr(services.link, "telemetry", {"fw_ver": "1.12.0"})
        monkeypatch.setattr(services.link, "request", request)
        assert "1.13.0" in c.get("/api/v1/notes/record").json()["pip_why"]
        r = c.post("/api/v1/notes/record/start")
        assert r.status_code == 409 and sent == []  # never LISTEN 7 to old firmware
        services.link.telemetry = {"fw_ver": "1.13.0"}
        assert c.get("/api/v1/notes/record").json()["can_start"]
        services.manager.timer.load(60_000, state="RUNNING")  # a focus step is running
        assert c.post("/api/v1/notes/record/start").status_code == 200
        assert sent[-1] == (int(FrameType.LISTEN), struct.pack("<HHHH", 0, 0, 0, 7))  # no limit, activity NOTE
        assert services.manager.timer.state == "PAUSED"  # paused for the note, as PIP does
        assert c.post("/api/v1/notes/record/stop").status_code == 200
        assert sent[-1] == (routes_desk.RECORD_STOP, struct.pack("<I", 0)) and routes_desk.RECORD_STOP == 0x25

        async def busy(ftype: int, payload: bytes = b"", timeout: float = 5.0) -> int:
            return int(AckStatus.DENIED)

        monkeypatch.setattr(services.link, "request", busy)
        assert c.post("/api/v1/notes/record/start").status_code == 409
        assert c.post("/api/v1/notes/record/stop").json()["detail"] == "PIP isn't recording."


MICS = [{"id": "usb-1", "name": "USB Mic", "default": False, "bluetooth": False},
        {"id": "built-in", "name": "Built-in Mic", "default": True, "bluetooth": False}]


def test_the_default_microphone_is_pip_then_this_pcs() -> None:
    assert choose_mic("pip", True, MICS) == {"kind": "pip", "name": "PIP"}
    assert choose_mic("pip", False, MICS) == {"kind": "pc", "id": "built-in", "name": "Built-in Mic"}  # system default
    assert choose_mic("usb-1", True, MICS)["id"] == "usb-1"  # a PC mic chosen as the default beats a connected PIP
    assert choose_mic("gone", False, MICS)["id"] == "built-in"  # unplugged: the system default
    assert choose_mic("", False, MICS[:1])["id"] == "usb-1"  # no system default: the first one
    assert choose_mic("pip", False, [])["kind"] == "none"


def test_without_pip_a_note_records_on_this_pcs_microphone(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    s = Settings(pip_db_path=str(tmp_path / "t.db"), pip_transport="none", pip_use_keyring=False,
                 pip_stt_preload=False, pip_weather=False, pip_prefs_path=str(tmp_path / "prefs.json"))
    monkeypatch.setattr(routes_desk, "list_sources", lambda: {"microphones": MICS})
    with TestClient(create_app(s)) as c:
        services = c.app.state.services  # type: ignore[attr-defined]
        r = c.get("/api/v1/notes/record").json()
        assert r["can_start"] and r["mic"] == {"kind": "pc", "id": "built-in", "name": "Built-in Mic"}
        calls: list[tuple[Any, ...]] = []
        monkeypatch.setattr(services.pc_recorder, "start", lambda *a: calls.append(("start", *a)) or "x")
        assert c.post("/api/v1/notes/record/start").status_code == 200
        assert calls == [("start", "built-in", False, "", services.note_recorder)]  # mic only, into the note recorder
        page = services.notes.create(title="Garden")
        assert c.post("/api/v1/notes/record/start?into=nope").status_code == 404
        assert c.post(f"/api/v1/notes/record/start?into={page['id']}").status_code == 200
        assert services.note_recorder._next_into[0] == page["id"]  # dictation: the next recording goes into the page
        assert services._dictated(page["id"], "um, buy the seeds")["blocks"][-1]["body"] == "buy the seeds"
        monkeypatch.setattr(type(services.pc_recorder), "active", property(lambda self: True))
        services.pc_recorder.kind = "note"
        monkeypatch.setattr(services.pc_recorder, "stop", lambda: calls.append(("stop",)) or "x")
        assert c.post("/api/v1/notes/record/stop").status_code == 200 and calls[-1] == ("stop",)
        services.pc_recorder.kind = "meeting"  # a meeting holds this PC's microphone
        assert c.get("/api/v1/notes/record").json()["why"] == "A meeting is recording on this computer."
        assert c.put("/api/v1/recording/default-mic", json={"mic": "usb-1"}).status_code == 200
        assert services.settings.prefs()["default_mic"] == "usb-1"


class _Mic:  # TEST DOUBLE: a soundcard microphone that hears silence
    id, name = "built-in", "Built-in Mic"

    def recorder(self, **_: Any) -> Any:
        class Rec:
            def __enter__(self) -> Any:
                return self

            def __exit__(self, *a: object) -> None:
                return None

            def record(self, numframes: int) -> np.ndarray:
                time.sleep(numframes / SR)
                return np.zeros((numframes, 1), dtype=np.float32)
        return Rec()


class _Sc:  # TEST DOUBLE: soundcard's module API
    def get_microphone(self, mid: str, include_loopback: bool = False) -> _Mic:
        assert not include_loopback, "a voice note never records the PC's sound"
        return _Mic()

    def default_microphone(self) -> _Mic:
        return _Mic()


def test_pc_recorder_feeds_a_note(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(pc, "_sc", lambda: _Sc())
    got: list[tuple[str, Any]] = []

    class Sink:
        def start(self, sid: int, source: str = "", title: str = "") -> str:
            got.append(("start", source))
            return "rec-1"

        def data(self, sid: int, pcm: bytes) -> None:
            got.append(("data", len(pcm)))

        def end(self, sid: int) -> None:
            got.append(("end", sid))

    class NoMeetings:
        dir = "."

        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"a note must not touch the meetings ({name})")

    r = pc.PcRecorder(NoMeetings(), lambda k, p: None)
    assert r.start("built-in", True, "", sink=Sink()) == "rec-1"
    assert r.status()["kind"] == "note" and not r.status()["pc_sound"]["on"]  # microphone only
    time.sleep(0.8)
    r.stop()
    assert got[0] == ("start", "PC") and got[-1][0] == "end" and any(k == "data" for k, _ in got)
    assert r.kind == "note" and not r.active
