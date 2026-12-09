"""Long voice notes recorded on PIP's microphone, or on this PC's when PIP isn't the app's microphone (ADR-054).

The app asks PIP to record a note (LISTEN with activity NOTE, firmware 1.13+): PIP records with no time limit and no
pause cut-off until the app's Stop (RECORD_STOP) or a KEY hold on PIP. A note picked in PIP's voice menu comes here too.
The audio goes straight to disk (`<data>/notes_audio/`, the meetings' WAV writer: lost chunks are filled with silence
so the timeline stays true) instead of memory, so an hour costs ~115 MB of disk and nothing is lost if the PC stops:
an unfinished recording is picked up at the next start.

Transcription runs on the light voice model (faster-whisper, speech/stt.py) in 2-minute pieces cut at the quietest
moment, so a voice command spoken meanwhile waits at most one piece and the meeting model is never loaded for this.
The words then become a note (notes/voice.py: the local AI tidies them part by part, each part checked against what
was said). The WAV is kept beside the note as `<note id>.wav`."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from ..meetings.service import _Recording, wav_header
from ..speech import spoken_activity

log = logging.getLogger("pip.notes")
SR = 16000
WINDOW_S = 120.0  # transcribe 2 minutes at a time...
CUT_SEARCH_S = 10.0  # ...cut at the quietest 100 ms of the last 10 s, so no word is split
Notify = Callable[[str, dict[str, Any]], None]


def quiet_cut(audio: np.ndarray, at_s: float) -> float:
    """The quietest 100 ms in the CUT_SEARCH_S before `at_s` (seconds into `audio`)."""
    lo = max(0, int((at_s - CUT_SEARCH_S) * SR))
    seg = audio[lo:min(len(audio), int(at_s * SR))]
    n = len(seg) // 1600
    if n < 2:
        return at_s
    rms = (seg[: n * 1600].reshape(n, 1600) ** 2).mean(axis=1)
    return (lo + int(np.argmin(rms)) * 1600 + 800) / SR


def read(path: Path, start_s: float, end_s: float) -> np.ndarray:
    a, b = int(start_s * SR), int(end_s * SR)
    raw = np.fromfile(path, dtype="<i2", count=max(0, b - a), offset=44 + 2 * a)
    return raw.astype(np.float32) / 32768.0


def seconds(path: Path) -> float:
    return max(0.0, (path.stat().st_size - 44) / (SR * 2)) if path.exists() else 0.0


class NoteRecorder:
    def __init__(self, folder: Path, stt: Any, make: Callable[[str, Callable[[str, float], None]], dict[str, Any]],
                 notify: Notify, on_saved: Callable[[dict[str, Any]], None] | None = None,
                 on_error: Callable[[str, Exception], None] | None = None) -> None:
        self.folder = folder
        self.stt = stt  # SpeechToText: transcribe_segments(float32 audio) -> [(start, end, text)]
        self.make = make  # (words as heard, progress(stage, 0..1)) -> the saved note (VoiceNotes.make)
        self.notify = notify
        self.on_saved = on_saved
        self.on_error = on_error
        self._recs: dict[int, _Recording] = {}
        self._since: dict[int, float] = {}
        self._source: dict[int, str] = {}  # "pip" | "pc"
        self._lock = threading.Lock()
        self._work = threading.Lock()  # one recording is turned into a note at a time
        self.status: dict[str, Any] = {"state": "idle"}

    # ---- recording (called from the device link, like MeetingService) ---------------------------------------
    def owns(self, stream_id: int) -> bool:
        return stream_id in self._recs

    def start(self, stream_id: int, source: str = "DEVICE", title: str = "") -> str:
        """A recording begins: PIP's stream (source DEVICE) or this PC's microphone (source PC, capture/pc.py)."""
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"rec-{datetime.now():%Y%m%d-%H%M%S}-{stream_id}.wav"
        with self._lock:
            self._recs[stream_id] = _Recording(path.stem, path)
            self._since[stream_id] = time.time()
            self._source[stream_id] = "pc" if source == "PC" else "pip"
        log.info("note recording started (stream %d, %s)", stream_id, self._source[stream_id])
        self._set({"state": "recording", "stream_id": stream_id, "started": self._since[stream_id],
                   "source": self._source[stream_id]})
        return path.stem

    def data(self, stream_id: int, pcm: bytes, seq: int | None = None) -> None:
        rec = self._recs.get(stream_id)
        if rec is not None:
            rec.write(seq, pcm)

    def end(self, stream_id: int) -> None:
        with self._lock:
            rec = self._recs.pop(stream_id, None)
            self._since.pop(stream_id, None)
            self._source.pop(stream_id, None)
        if rec is None:
            return
        secs = rec.close()
        log.info("note recording ended: %.1f s", secs)
        threading.Thread(target=self._finish, args=(rec.path,), daemon=True, name="pip-note-recording").start()

    def recording(self) -> dict[str, Any]:
        """The app's view: idle / recording (with seconds) / transcribing / tidying / saved / empty / failed."""
        st = dict(self.status)
        with self._lock:
            for sid, rec in self._recs.items():
                st = {"state": "recording", "stream_id": sid, "started": self._since.get(sid),
                      "seconds": round(rec.bytes / (SR * 2), 1), "source": self._source.get(sid, "pip")}
        return st

    def recover(self) -> None:
        """Recordings the PC stopped in the middle of (crash, restart) become notes now."""
        if not self.folder.exists():
            return
        for path in sorted(self.folder.glob("rec-*.wav")):
            size = path.stat().st_size
            with path.open("r+b") as f:  # the header still says 0 bytes: write the real length
                f.write(wav_header(max(0, size - 44)))
            log.info("recovering an unfinished note recording: %s", path.name)
            threading.Thread(target=self._finish, args=(path,), daemon=True, name="pip-note-recover").start()

    # ---- recording -> note ----------------------------------------------------------------------------------
    def _set(self, status: dict[str, Any]) -> None:
        self.status = status
        self.notify("note_recording", status)

    def transcribe(self, path: Path, progress: Callable[[float], None] | None = None) -> str:
        """The words as heard (no cleanup: VoiceNotes does that), 2 minutes at a time."""
        total = seconds(path)
        pos, out = 0.0, []
        while pos < total - 0.3:
            end = min(total, pos + WINDOW_S)
            audio = read(path, pos, min(total, end + 1.0))
            if end < total:
                end = pos + quiet_cut(audio, end - pos)
                audio = audio[: int((end - pos) * SR)]
            out += [t for _, _, t in self.stt.transcribe_segments(audio)]
            pos = end
            if progress:
                progress(min(1.0, pos / total) if total else 1.0)
        return " ".join(t.strip() for t in out if t.strip()).strip()

    def _finish(self, path: Path) -> None:
        with self._work:
            secs = seconds(path)
            try:
                self._set({"state": "transcribing", "progress": 0.0, "seconds": round(secs, 1)})
                text = self.transcribe(path, lambda p: self._set({"state": "transcribing", "progress": round(p, 3),
                                                                  "seconds": round(secs, 1)}))
                named, rest = spoken_activity.parse(text)
                if named == "NOTE" and rest:  # "Note: ..." - the name is not part of the note
                    text = rest
                if not text:
                    path.unlink(missing_ok=True)
                    self._set({"state": "empty", "seconds": round(secs, 1)})
                    return
                note = self.make(text, lambda stage, p: self._set({"state": stage, "progress": round(p, 3),
                                                                   "seconds": round(secs, 1)}))
                keep = path.with_name(f"{note['id']}.wav")
                path.replace(keep)
                self._set({"state": "saved", "note_id": note["id"], "title": note.get("title", ""),
                           "seconds": round(secs, 1), "engine": note.get("engine", "")})
                self.notify("notes_updated", {"id": note["id"], "source": "pip"})
                if self.on_saved:
                    self.on_saved(note)
            except Exception as e:  # the WAV stays in the folder: the next start tries again
                log.exception("note recording failed")
                self._set({"state": "failed", "error": str(e)[:200], "seconds": round(secs, 1)})
                if self.on_error:
                    self.on_error(str(e), e)
