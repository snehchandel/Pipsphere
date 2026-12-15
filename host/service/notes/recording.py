"""Long voice notes recorded on PIP's microphone, or on this PC's when PIP isn't the app's microphone (ADR-054).

The app asks PIP to record a note (LISTEN with activity NOTE, firmware 1.13+): PIP records with no time limit and no
pause cut-off until the app's Stop (RECORD_STOP) or a KEY hold on PIP. A note picked in PIP's voice menu comes here too.
The audio goes straight to disk (`<data>/notes_audio/`, the meetings' WAV writer: lost chunks are filled with silence
so the timeline stays true) instead of memory, so an hour costs ~115 MB of disk and nothing is lost if the PC stops:
an unfinished recording is picked up at the next start.

Transcription runs on the light voice model (faster-whisper, speech/stt.py) in 2-minute pieces cut at the quietest
moment, so a voice command spoken meanwhile waits at most one piece and the meeting model is never loaded for this.
The words then become a note (notes/voice.py: the local AI tidies them part by part, each part checked against what
was said). The WAV is kept beside the note as `<note id>.wav`.

An audio file uploaded in Notes (`import_file`: wav, mp3, m4a, ogg... through the meetings' decoder) is turned into
the same 16 kHz WAV and goes the same way, plus a summary on top. Its options ride in a `<stem>.json` beside the WAV,
so an upload the PC stopped in the middle of is still finished the same way at the next start."""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from ..meetings.service import _Recording, decode_to_pcm16, wav_header
from ..speech import spoken_activity

log = logging.getLogger("pip.notes")
SR = 16000
WINDOW_S = 120.0  # transcribe 2 minutes at a time...
CUT_SEARCH_S = 10.0  # ...cut at the quietest 100 ms of the last 10 s, so no word is split
INTO_WAIT_S = 15.0  # dictation: PIP's AUDIO_START follows the app's LISTEN within this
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
    def __init__(self, folder: Path, stt: Any, make: Callable[..., dict[str, Any]],
                 notify: Notify, on_saved: Callable[[dict[str, Any]], None] | None = None,
                 on_error: Callable[[str, Exception], None] | None = None,
                 append: Callable[[str, str], dict[str, Any] | None] | None = None) -> None:
        self.folder = folder
        self.stt = stt  # SpeechToText: transcribe_segments(float32 audio) -> [(start, end, text)]
        self.make = make  # (words as heard, progress(stage, 0..1), **upload options) -> the saved note (VoiceNotes.make)
        self.append = append  # (page id, words as heard) -> the page with them added, None when it is gone
        self.notify = notify
        self.on_saved = on_saved
        self.on_error = on_error
        self._recs: dict[int, _Recording] = {}
        self._since: dict[int, float] = {}
        self._source: dict[int, str] = {}  # "pip" | "pc"
        self._into: dict[int, str] = {}  # dictation: the page the words go into
        self._next_into: tuple[str, float] | None = None  # set by into() just before the recording starts
        self._lock = threading.Lock()
        self._work = threading.Lock()  # one recording is turned into a note at a time
        self.status: dict[str, Any] = {"state": "idle"}

    # ---- recording (called from the device link, like MeetingService) ---------------------------------------
    def owns(self, stream_id: int) -> bool:
        return stream_id in self._recs

    def into(self, note_id: str | None) -> None:
        """Dictation: the recording the app starts next (within INTO_WAIT_S) writes its words into this page instead
        of making a new note. None clears it (the start failed)."""
        with self._lock:
            self._next_into = (note_id, time.time()) if note_id else None

    def start(self, stream_id: int, source: str = "DEVICE", title: str = "") -> str:
        """A recording begins: PIP's stream (source DEVICE) or this PC's microphone (source PC, capture/pc.py)."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._lock:
            nxt, self._next_into = self._next_into, None
            into = nxt[0] if nxt and time.time() - nxt[1] < INTO_WAIT_S else ""
            # the page rides in the file name, so a recording picked up after a crash still goes to it
            path = self.folder / f"rec-{datetime.now():%Y%m%d-%H%M%S}-{stream_id}{f'@{into}' if into else ''}.wav"
            self._recs[stream_id] = _Recording(path.stem, path)
            self._since[stream_id] = time.time()
            self._source[stream_id] = "pc" if source == "PC" else "pip"
            if into:
                self._into[stream_id] = into
        log.info("note recording started (stream %d, %s%s)", stream_id, self._source[stream_id],
                 ", dictation" if into else "")
        self._set({"state": "recording", "stream_id": stream_id, "started": self._since[stream_id],
                   "source": self._source[stream_id], "into": into or None})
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
            self._into.pop(stream_id, None)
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
                      "seconds": round(rec.bytes / (SR * 2), 1), "source": self._source.get(sid, "pip"),
                      "into": self._into.get(sid)}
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

    def busy(self) -> bool:
        """A note is recording or being made (one at a time: the status shows one)."""
        return bool(self._recs) or self.status.get("state") in ("transcribing", "tidying", "summarizing")

    def import_file(self, src: Path, name: str = "", folder_id: str | None = None,
                    summarize: bool = True) -> dict[str, Any]:
        """An uploaded audio file becomes a note: decoded here (ValueError and the like when it isn't audio), then
        transcribed, tidied and summarised in the background like a recording. Returns the status."""
        pcm = decode_to_pcm16(src)
        if len(pcm) < SR * 2 // 2:  # under half a second
            raise ValueError("the file has no sound in it")
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"rec-{datetime.now():%Y%m%d-%H%M%S}-upload.wav"
        n = 1
        while path.exists():
            path = self.folder / f"rec-{datetime.now():%Y%m%d-%H%M%S}-upload{n}.wav"
            n += 1
        opts = {"source": "upload", "folder_id": folder_id, "summarize": summarize, "name": name[:120]}
        path.with_suffix(".json").write_text(json.dumps(opts), encoding="utf-8")
        with path.open("wb") as f:
            f.write(wav_header(len(pcm)))
            f.write(pcm)
        log.info("note from an uploaded file: %.1f s", len(pcm) / (SR * 2))
        self._set({"state": "transcribing", "progress": 0.0, "seconds": round(len(pcm) / (SR * 2), 1),
                   "source": "upload", "name": opts["name"]})
        threading.Thread(target=self._finish, args=(path,), daemon=True, name="pip-note-upload").start()
        return dict(self.status)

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
            into = path.stem.partition("@")[2] or None
            side = path.with_suffix(".json")  # an upload's options (import_file)
            try:
                opts: dict[str, Any] = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
            except ValueError:
                opts = {}
            name = str(opts.pop("name", "") or "")
            extra = {"source": "upload", "name": name} if opts.get("source") == "upload" else {}
            try:
                self._set({"state": "transcribing", "progress": 0.0, "seconds": round(secs, 1), "into": into, **extra})
                text = self.transcribe(path, lambda p: self._set({"state": "transcribing", "progress": round(p, 3),
                                                                  "seconds": round(secs, 1), "into": into, **extra}))
                named, rest = spoken_activity.parse(text)
                if named == "NOTE" and rest:  # "Note: ..." - the name is not part of the note
                    text = rest
                if not text:
                    path.unlink(missing_ok=True)
                    side.unlink(missing_ok=True)
                    self._set({"state": "empty", "seconds": round(secs, 1), "into": into, **extra})
                    return
                page = self.append(into, text) if into and self.append else None
                if page is not None:  # dictation: the words went into the open page; no new note, no WAV kept
                    path.unlink(missing_ok=True)
                    added = (page.get("blocks") or [{}])[-1].get("body", text)  # the open page adds it in place
                    self._set({"state": "saved", "note_id": page["id"], "title": page.get("title", ""),
                               "seconds": round(secs, 1), "into": into, "text": added})
                    self.notify("notes_updated", {"id": page["id"], "source": "dictation"})
                    if self.on_saved:
                        self.on_saved(page)
                    return
                # not dictation, or the page was deleted meanwhile: the words become a note of their own
                def progress(stage: str, p: float) -> None:
                    self._set({"state": stage, "progress": round(p, 3), "seconds": round(secs, 1), **extra})
                note = self.make(text, progress, **opts) if opts else self.make(text, progress)
                keep = path.with_name(f"{note['id']}.wav")
                path.replace(keep)
                side.unlink(missing_ok=True)
                self._set({"state": "saved", "note_id": note["id"], "title": note.get("title", ""),
                           "seconds": round(secs, 1), "engine": note.get("engine", ""),
                           "engine_note": note.get("engine_note", ""), **extra})
                self.notify("notes_updated", {"id": note["id"], "source": str(opts.get("source") or "pip")})
                if self.on_saved:
                    self.on_saved(note)
            except Exception as e:  # the WAV stays in the folder: the next start tries again
                log.exception("note recording failed")
                self._set({"state": "failed", "error": str(e)[:200], "seconds": round(secs, 1), **extra})
                if self.on_error:
                    self.on_error(str(e), e)
