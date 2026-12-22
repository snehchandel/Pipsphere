"""Meeting recorder + transcriber.

Recording: PIP streams its mic (AUDIO_START activity 4 = MEETING) for as long as the meeting runs. Every chunk
is appended to data/meetings/<id>.wav as it arrives, so nothing is held in memory and a crash loses nothing
already received; chunks lost to a link drop are filled with silence (the timeline stays true).

Transcription runs on this PC in a background thread with its own faster-whisper instance (voice commands
never wait behind a long meeting): 10-minute windows cut at quiet moments -> timed segments -> voice features
-> speakers (diarize.py) -> remembered voices name the speakers they recognise; the rest are "Speaker 01..."
until the user names them in the app.

Then, by default, the summary is made on this PC too (local AI, summarize.py) and the meeting is written to the
Obsidian vault (obsidian.py). One worker thread runs both kinds of job, so they never compete for the GPU/CPU:
  - transcriptions always go first; a summary waits until no transcription is queued, and between two parts of a
    long meeting it steps aside (keeping the parts already done) when a new transcription arrives;
  - a voice command being captured or transcribed (Whisper on the same GPU) pauses summaries the same way;
  - the meeting's Whisper model is unloaded before a summary and the local AI model before a transcription, so
    only one big model holds memory at a time.
Kimi summaries (on request) are remote and run at once."""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import struct
import threading
import time
import wave
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from .. import errors
from ..calendar.agenda import day_items
from ..planner.step_templates import steps_for
from ..speech.cleanup import clean_text
from ..speech.parakeet import ParakeetSTT, default_folder, is_parakeet
from ..speech.stt import SpeechToText
from ..state.manager import DeviceStateManager
from ..tags import TagRepo
from . import actions as act_mod
from . import ask as ask_mod
from . import diarize
from . import links as links_mod
from . import templates as tpl
from .aliases import Aliases
from .export import FORMATS, filename, render
from .graph import topic_catalog
from .handoff import handoff_md, parse_summary_md
from .local_ai import LocalAI, LocalAIError
from .obsidian import ObsidianVault
from .store import MeetingRepo, speaker_label
from .summarize import Yielded, clean, transcript_lines
from .summarize import summarize as summarize_local
from .vectors import VectorIndex
from .voice_embed import MIN_S as VOICEPRINT_MIN_S
from .voice_embed import VoiceEmbedder

log = logging.getLogger("pip.meetings")
SR = 16000
CHUNK_BYTES = 640               # one 20 ms device audio chunk
WINDOW_S = 600.0                # transcribe in 10 minute windows...
CUT_SEARCH_S = 30.0             # ...cut at the quietest moment of the window's last 30 s
STALE_RECORDING_S = 180.0       # no audio for this long: the device is gone, keep what we have
SPEECH_MODELS = ("parakeet-tdt-0.6b-v3", "small.en", "medium.en", "large-v3-turbo", "large-v3")
_DEFAULT_NAME = re.compile(r"^Speaker \d+$")
DEVICE_STREAMS = 1_000_000   # stream ids below this are the PIP board's (u16); PC and phone recordings use higher ones
NO_FOLDER = "none"              # `folder`: the meetings that are in no folder (ADR-076)
UPGRADE_JOB = "~voiceprints"      # worker job: old MFCC voiceprints -> the speaker model
TRIM_JOB = "~trim:"               # worker job "~trim:<meeting id>": trim its recording to `_trims[id]`
# audio trimmed off a recording (PCM16, kept so it can be put back): before the meeting, after it, and the same for
# a PC recording's separate tracks
HEAD_SUFFIX, HEAD_TRACKS_SUFFIX = ".head.raw", ".head-tracks.raw"
TAIL_SUFFIX, TAIL_TRACKS_SUFFIX = ".cut.raw", ".cut-tracks.raw"
MIN_KEEP_S = 5.0                  # a trim keeps at least this much
COPY_CHUNK = 4 << 20
MAX_GAP_CHUNKS = 30000          # a seq jump larger than this (10 min) is a restart, not lost audio
VOICE_WAIT_S = 300.0            # a summary waits at most this long for a voice command to finish
IDLE_EXIT_S = 30.0              # the worker frees Whisper and exits after this long with nothing to do
Notify = Callable[[str, dict[str, Any]], None]


def _clock(sec: float) -> str:
    s = max(0, int(sec))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def short_title(text: str, limit: int) -> str:
    """Shorten an action item to a title without cutting a word in half (the full text stays in the note)."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    if " " in cut[limit // 2:]:
        cut = cut[:cut.rindex(" ")]
    return cut.rstrip(" ,;:-") + "…"


def wav_header(data_bytes: int) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, SR, SR * 2, 2, 16) + b"data" + struct.pack("<I", data_bytes))


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class _Recording:
    def __init__(self, mid: str, path: Path) -> None:
        self.mid = mid
        self.path = path
        self.f = path.open("wb")
        self.f.write(wav_header(0))
        self.bytes = 0
        self.next_seq: int | None = None
        self.gap_chunks = 0
        self.last_rx = time.monotonic()
        self.lock = threading.Lock()

    def write(self, seq: int | None, pcm: bytes) -> None:
        with self.lock:
            if self.f.closed:
                return
            if seq is not None and self.next_seq is not None:
                gap = (seq - self.next_seq) & 0xFFFF
                if 0 < gap <= MAX_GAP_CHUNKS:  # chunks lost while the link was down: keep the timeline true
                    self.f.write(bytes(gap * CHUNK_BYTES))
                    self.bytes += gap * CHUNK_BYTES
                    self.gap_chunks += gap
            if seq is not None:
                self.next_seq = (seq + 1) & 0xFFFF
            self.f.write(pcm)
            self.bytes += len(pcm)
            self.last_rx = time.monotonic()

    def close(self) -> float:
        with self.lock:
            if not self.f.closed:
                self.f.seek(0)
                self.f.write(wav_header(self.bytes))
                self.f.close()
            return self.bytes / (SR * 2)


def _resample(x: np.ndarray, rate: int) -> np.ndarray:
    if rate == SR or not len(x):
        return x
    n = int(round(len(x) * SR / rate))
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)


def decode_to_pcm16(src: Path) -> bytes:
    """Any audio file -> mono 16 kHz PCM16 bytes. Plain WAV is read directly; other formats go through PyAV."""
    try:
        with wave.open(str(src), "rb") as w:
            width, ch, rate = w.getsampwidth(), w.getnchannels(), w.getframerate()
            raw = w.readframes(w.getnframes())
        if width != 2:
            raise wave.Error("only 16-bit WAV is read directly")
        x = np.frombuffer(raw, dtype="<i2").astype(np.float64).reshape(-1, ch).mean(axis=1)
        return np.clip(_resample(x, rate), -32768, 32767).astype("<i2").tobytes()
    except (wave.Error, EOFError):
        pass
    import av  # faster-whisper's own dependency

    out: list[np.ndarray] = []
    with av.open(str(src)) as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("the file has no audio track")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SR)
        for frame in container.decode(stream):
            for f in resampler.resample(frame):
                out.append(f.to_ndarray().reshape(-1))
        for f in resampler.resample(None):
            out.append(f.to_ndarray().reshape(-1))
    return np.concatenate(out).astype("<i2").tobytes() if out else b""


def finalize_wav(path: Path) -> float:
    """Repair the header of a WAV whose recording never finished (host crash); returns its duration."""
    size = path.stat().st_size if path.exists() else 0
    data = max(0, size - 44)
    data -= data % 2
    if path.exists():
        with path.open("r+b") as f:
            f.write(wav_header(data))
    return data / (SR * 2)


def _copy_even(src: Any, out: Any) -> int:
    """Copy the rest of src to out in whole PCM16 samples (an odd trailing byte from a cut-off write is dropped,
    so the next recording appended after it stays aligned). Returns the bytes written."""
    n = 0
    carry = b""
    while chunk := src.read(1 << 20):
        chunk = carry + chunk
        cut = len(chunk) - len(chunk) % 2
        out.write(chunk[:cut])
        carry = chunk[cut:]
        n += cut
    return n


def side_files(audio: Path) -> list[Path]:
    """The files that belong to a recording besides its WAV: a PC recording's separate tracks and what was trimmed off."""
    return [audio.with_suffix(s) for s in (".tracks.raw", HEAD_SUFFIX, HEAD_TRACKS_SUFFIX, TAIL_SUFFIX, TAIL_TRACKS_SUFFIX)]


def _cut_tail(src: Path, at_byte: int, tail: Path) -> None:
    """Move everything from `at_byte` on out of `src` to the front of `tail` (which may hold an earlier trim)."""
    if not src.exists() or src.stat().st_size <= at_byte:
        return
    tmp = tail.with_name(tail.name + ".tmp")
    with src.open("rb") as f, tmp.open("wb") as out:
        f.seek(at_byte)
        shutil.copyfileobj(f, out)
        if tail.exists():
            with tail.open("rb") as old:
                shutil.copyfileobj(old, out)
    os.replace(tmp, tail)
    with src.open("r+b") as f:  # in place: the app may be playing the file
        f.truncate(at_byte)


def _cut_head(src: Path, hdr: int, n: int, head: Path) -> None:
    """Move bytes [hdr, hdr + n) of `src` to the end of `head` (earlier trims came before them) and close the gap in
    place - shifting the rest forward rather than writing a new file, which Windows refuses while it is open."""
    size = src.stat().st_size if src.exists() else 0
    n = min(n, max(0, size - hdr))
    if n <= 0:
        return
    with src.open("r+b") as f:
        f.seek(hdr)
        with head.open("ab") as out:
            left = n
            while left:
                buf = f.read(min(COPY_CHUNK, left))
                out.write(buf)
                left -= len(buf)
        pos = hdr + n
        while pos < size:
            f.seek(pos)
            buf = f.read(COPY_CHUNK)
            f.seek(pos - n)
            f.write(buf)
            pos += len(buf)
        f.truncate(size - n)


def _put_head_back(src: Path, hdr: int, head: Path) -> None:
    """Insert `head` at byte `hdr` of `src` (the reverse of `_cut_head`), in place."""
    n = head.stat().st_size
    size = src.stat().st_size
    with src.open("r+b") as f:
        f.truncate(size + n)
        end = size
        while end > hdr:  # shift the data back by n, from the end, so nothing is overwritten before it is moved
            start = max(hdr, end - COPY_CHUNK)
            f.seek(start)
            buf = f.read(end - start)
            f.seek(start + n)
            f.write(buf)
            end = start
        f.seek(hdr)
        with head.open("rb") as h:
            shutil.copyfileobj(h, f)
    head.unlink()


def trim_audio(path: Path, start_s: float, end_s: float | None) -> tuple[float, float]:
    """Keep only `start_s`..`end_s` of the recording (and of a PC recording's tracks); `end_s` None keeps the end.
    What was trimmed off is kept beside it, so `untrim_audio` can put it back. Returns (seconds trimmed off the
    start, new length in seconds)."""
    tracks = path.with_suffix(".tracks.raw")
    if end_s is not None:
        frames = int(end_s * SR)
        _cut_tail(path, 44 + frames * 2, path.with_suffix(TAIL_SUFFIX))
        if tracks.exists():
            _cut_tail(tracks, frames * 4, path.with_suffix(TAIL_TRACKS_SUFFIX))
    head = int(start_s * SR)
    if head > 0:
        _cut_head(path, 44, head * 2, path.with_suffix(HEAD_SUFFIX))
        if tracks.exists():
            _cut_head(tracks, 0, head * 4, path.with_suffix(HEAD_TRACKS_SUFFIX))
    return head / SR, finalize_wav(path)


def untrim_audio(path: Path) -> float:
    """Put everything `trim_audio` took off back where it was. Returns the new length in seconds."""
    tracks = path.with_suffix(".tracks.raw")
    for src, hdr, head in ((path, 44, path.with_suffix(HEAD_SUFFIX)), (tracks, 0, path.with_suffix(HEAD_TRACKS_SUFFIX))):
        if head.exists():
            if src.exists():
                _put_head_back(src, hdr, head)
            else:
                head.unlink()
    for src, tail in ((path, path.with_suffix(TAIL_SUFFIX)), (tracks, path.with_suffix(TAIL_TRACKS_SUFFIX))):
        if tail.exists():
            if src.exists():
                with src.open("ab") as out, tail.open("rb") as f:
                    shutil.copyfileobj(f, out)
            tail.unlink()
    return finalize_wav(path)


def trimmed(path: Path) -> tuple[float, float]:
    """Seconds trimmed off the start and off the end of this recording ((0, 0) = none)."""
    def secs(p: Path) -> float:
        return round(p.stat().st_size / (SR * 2), 2) if p.exists() else 0.0
    return secs(path.with_suffix(HEAD_SUFFIX)), secs(path.with_suffix(TAIL_SUFFIX))


def _needs_voiceprint(seg: dict[str, Any], dim: int) -> bool:
    """A line whose voiceprint is from the old features, or missing although the speaker model could make one. Lines
    too short for the model (under MIN_S) never get one - without this they made the upgrade redo their meeting at
    every start."""
    e = seg["embedding"]
    return len(e) != dim if e else seg["end_s"] - seg["start_s"] >= VOICEPRINT_MIN_S + 0.1


def end_sentences(segments: list[dict[str, Any]]) -> None:
    """large-v3-turbo often leaves the full stop off a line ("...no form for OCLC" / "Well, maybe..."). Add it when the next
    line starts a new sentence (capital letter) or it is the last line; a line that runs on stays open."""
    for i, s in enumerate(segments):
        text = s["text"].rstrip()
        nxt = segments[i + 1]["text"].lstrip() if i + 1 < len(segments) else ""
        if text and text[-1].isalnum() and (not nxt or nxt[:1].isupper()):
            s["text"] = text + "."


class MeetingService:
    def __init__(self, manager: DeviceStateManager, data_dir: Path, model_name: str, notify: Notify,
                 summarizer: Callable[[], Any] | None = None, stt: SpeechToText | None = None,
                 local_ai: LocalAI | None = None,
                 vault: Callable[[], ObsidianVault | None] = lambda: None,
                 vocabulary: Callable[[], list[str]] | None = None,
                 voice_busy: Callable[[], bool] = lambda: False,
                 summary_quality: Callable[[], str] = lambda: "careful",
                 my_name: Callable[[], str] = lambda: "",
                 refine_task: Callable[[str, str], None] = lambda tid, title: None,
                 cleanup: Callable[[], bool] = lambda: True,
                 voiceprints: VoiceEmbedder | None = None,
                 whisper_model: Callable[[], str] = lambda: "small.en",
                 parakeet_dir: Path | None = None,
                 default_template: Callable[[], str] = lambda: tpl.DEFAULT,
                 aliases: Callable[[], Aliases] = Aliases,
                 vectors: VectorIndex | None = None) -> None:
        self.m = manager
        self.repo = MeetingRepo(manager.db)
        self.dir = data_dir / "meetings"
        self.data_dir = data_dir
        self.whisper_model = whisper_model  # Whisper for meetings when Parakeet is not chosen or can't run
        self.parakeet_dir = parakeet_dir    # a fine-tuned Parakeet export to use instead of the stock model
        self._fallback_stt: SpeechToText | None = None
        self._want_model = ""
        self.stt: Any = stt or self._make_stt(model_name)
        self.notify = notify
        self.summarizer = summarizer  # -> a planner with summarize_meeting(text) (Kimi, budget-checked)
        self.local_ai = local_ai      # Ollama on this PC: the default summariser
        self.vault = vault            # the Obsidian vault to write meetings into, or None
        self.vocabulary = vocabulary or (lambda: list(getattr(self.stt, "vocabulary", [])))
        self.voice_busy = voice_busy  # a voice command is being captured / transcribed right now
        self.summary_quality = summary_quality  # "careful" (default: think + check + write-up) | "fast"
        self.my_name = my_name        # the user's name as a speaker: whose action items are "mine"
        self.refine_task = refine_task  # a task made from an action item gets Kimi's steps (like any new task)
        self.cleanup = cleanup        # drop fillers and stutters from transcript lines (raw text is kept)
        self.voiceprints = voiceprints  # neural speaker model (ADR-038); None or missing file = MFCC features
        self._vp_checked = False
        self._rec: dict[int, _Recording] = {}
        self._q: queue.Queue[tuple[str, int | None]] = queue.Queue()  # transcriptions (always first)
        self._sq: list[str] = []      # local summaries waiting for the transcriptions to finish
        self._partial: dict[str, dict[int, dict[str, Any]]] = {}  # parts of long meetings already summarised
        self._sum_progress: dict[str, tuple[int, int]] = {}
        self._wake = threading.Event()
        self._worker: threading.Thread | None = None
        self._busy = ""
        self._busy_kind = ""
        self._asking = 0  # questions being answered (Ollama) right now
        self.aliases = aliases        # search aliases ("PO" = "purchase order"), aliases.py
        self.vectors = vectors        # search by meaning (vectors.py); None = FTS5 only
        self._vq: list[str] = []      # meetings to (re)embed: lowest priority, after summaries
        self._vectors_backfilled = False
        self._links: tuple[tuple[Any, ...], links_mod.Links] | None = None
        self._llm_warm = False        # the local AI model may still be in (V)RAM
        self._lock = threading.RLock()
        self._vault_lock = threading.Lock()
        self.templates = tpl.Templates(data_dir / "templates")
        self.default_template = default_template  # the user's default summary format (Settings)
        self._restyle: set[str] = set()  # meetings whose summary only needs its format redone
        self._redo: dict[str, dict[str, Any]] = {}  # re-transcriptions: speech model + the old names to carry over
        self._trims: dict[str, tuple[float, float | None]] = {}  # recordings to trim: meeting id -> (start, end)

    # ---- recording (device link thread) -------------------------------------------------------------
    def set_recordings_dir(self, folder: Path) -> Path:
        """Where new recordings go (Settings > Meetings). Raises OSError if the folder can't be written."""
        folder = Path(folder).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".pip-write-test"
        probe.write_bytes(b"ok")
        probe.unlink()
        self.dir = folder
        return folder

    def move_recordings(self, folder: Path) -> int:
        """Move every finished meeting's audio (and its separate tracks) into `folder`. Returns how many moved."""
        folder = self.set_recordings_dir(folder)
        moved = 0
        busy = {r.mid for r in self._rec.values()}
        for m in self.repo.list():
            src = Path(m.get("audio_path") or "")
            if m["id"] in busy or not src.is_file() or src.parent.resolve() == folder.resolve():
                continue
            dst = folder / src.name
            shutil.move(str(src), dst)
            for side in side_files(src):  # its separate tracks, the part cut off
                if side.is_file():
                    shutil.move(str(side), folder / side.name)
            self.repo.update(m["id"], audio_path=str(dst))
            moved += 1
        return moved

    def default_title(self, start: datetime) -> str:
        """The calendar item around the start time names the meeting; else "Meeting · Tue Nov 24, 14:32"."""
        local = start.astimezone(self.m.tz)
        try:
            items = day_items(self.m.tasks.list_tasks(local.date().isoformat(), local.date().isoformat()),
                              self.m.tasks.reminders(), [], local.date(), self.m.tz)
            mins = local.hour * 60 + local.minute
            near = [(abs(int(i["hhmm"][:2]) * 60 + int(i["hhmm"][3:]) - mins), i["title"]) for i in items
                    if i["hhmm"] and i["kind"] in (0, 1)
                    and -20 <= mins - (int(i["hhmm"][:2]) * 60 + int(i["hhmm"][3:])) <= 45]
            if near:
                return str(min(near)[1])[:80]
        except Exception:  # a calendar hiccup must never stop a recording
            log.exception("calendar lookup for the meeting title failed")
        return f"Meeting · {local.strftime('%a %b')} {local.day}, {local.strftime('%H:%M')}"

    def start(self, stream_id: int, started: datetime | None = None, source: str = "DEVICE", title: str = "") -> str:
        """A recording begins. `source`: DEVICE (the PIP board), PC (this PC's microphone, capture/pc.py), PHONE or
        APP (streamed by a connected phone or app, capture/stream.py)."""
        started = started or datetime.now(UTC)
        self.dir.mkdir(parents=True, exist_ok=True)
        name = " ".join(title.split())[:80] or self.default_title(started)
        mid = self.repo.create(name, utc_iso(started), self.m.tz.key, "", source=source)
        path = self.dir / f"{mid}.wav"
        self.repo.update(mid, audio_path=str(path))
        with self._lock:
            for old_sid, old in list(self._rec.items()):  # PIP starts a new meeting while one is "open": it ended
                if source == "DEVICE" and old_sid < DEVICE_STREAMS:
                    self._finish(old_sid, old)
            self._rec[stream_id] = _Recording(mid, path)
        with self.m.lock:  # a focus step waits while the meeting runs
            if self.m.timer.state == "RUNNING":
                self.m.timer_pause()
        log.info("meeting %s recording (stream %d)", mid, stream_id)
        self.notify("meeting_updated", {"id": mid, "status": "RECORDING"})
        return mid

    def owns(self, stream_id: int) -> bool:
        return stream_id in self._rec

    def data(self, stream_id: int, pcm: bytes, seq: int | None = None) -> None:
        rec = self._rec.get(stream_id)
        if rec is not None:
            rec.write(seq, pcm)

    def end(self, stream_id: int) -> str | None:
        with self._lock:
            rec = self._rec.get(stream_id)
            if rec is None:
                return None
            return self._finish(stream_id, rec)

    def _finish(self, stream_id: int, rec: _Recording) -> str:
        self._rec.pop(stream_id, None)
        dur = rec.close()
        started = self.repo.get(rec.mid)
        ended = datetime.now(UTC)
        if started:  # wall-clock end = start + audio length (gaps included), robust to late END frames
            ended = datetime.fromisoformat(started["started_at"].replace("Z", "+00:00")) + timedelta(seconds=dur)
        self.repo.update(rec.mid, status="QUEUED", duration_s=round(dur, 2), ended_at=utc_iso(ended),
                         gaps_s=round(rec.gap_chunks * 0.02, 2))
        log.info("meeting %s recorded: %.0f s (%.1f s lost to link drops)", rec.mid, dur, rec.gap_chunks * 0.02)
        self.notify("meeting_updated", {"id": rec.mid, "status": "QUEUED"})
        self.enqueue(rec.mid)
        return rec.mid

    def recording(self) -> list[dict[str, Any]]:
        out = []
        for rec in list(self._rec.values()):
            m = self.repo.get(rec.mid)
            if m:
                m["recorded_s"] = round(rec.bytes / (SR * 2), 1)
                out.append(m)
        return out

    def tick(self) -> None:
        """~1 Hz: a recording whose device went silent for minutes is closed and transcribed."""
        with self._lock:
            for sid, rec in list(self._rec.items()):
                if time.monotonic() - rec.last_rx > STALE_RECORDING_S:
                    log.warning("meeting %s: no audio for %.0f s, closing it", rec.mid, STALE_RECORDING_S)
                    self._finish(sid, rec)

    def recover(self) -> None:
        """At startup: finish recordings interrupted by a host restart, resume unfinished transcriptions."""
        for m in self.repo.with_status("RECORDING"):
            dur = finalize_wav(Path(m["audio_path"]))
            start = datetime.fromisoformat(m["started_at"].replace("Z", "+00:00"))
            self.repo.update(m["id"], status="QUEUED", duration_s=round(dur, 2),
                             ended_at=utc_iso(start + timedelta(seconds=dur)))
        for m in self.repo.with_status("QUEUED", "TRANSCRIBING"):
            self.enqueue(m["id"])
        for m in self.repo.with_status("READY"):
            if m.get("summary_status") in ("QUEUED", "SUMMARIZING"):  # asked for, interrupted by a restart: do it again
                if self.local_ai is not None:
                    self.enqueue_summary(m["id"])
                else:
                    self.repo.update(m["id"], summary_status="NONE")
        if self.repo.index_is_empty():  # meetings from before search existed
            for m in self.repo.with_status("READY"):
                self.repo.reindex(m["id"])

    # ---- import ---------------------------------------------------------------------------------------
    def import_audio(self, src: Path, title: str, started: datetime | None = None) -> str:
        """Transcribe an existing recording (WAV, or anything PyAV reads: mp3, m4a...) as 16 kHz mono WAV."""
        pcm = decode_to_pcm16(src)
        if not pcm:
            raise ValueError("no audio in that file")
        started = started or datetime.now(UTC)
        self.dir.mkdir(parents=True, exist_ok=True)
        mid = self.repo.create(title or self.default_title(started), utc_iso(started), self.m.tz.key, "",
                               source="IMPORT", status="QUEUED")
        path = self.dir / f"{mid}.wav"
        path.write_bytes(wav_header(len(pcm)) + pcm)
        dur = len(pcm) / (SR * 2)
        self.repo.update(mid, audio_path=str(path), duration_s=round(dur, 2),
                         ended_at=utc_iso(started + timedelta(seconds=dur)))
        self.enqueue(mid)
        return mid

    # ---- transcription worker -------------------------------------------------------------------------
    def enqueue(self, mid: str, num_speakers: int | None = None) -> None:
        self._q.put((mid, num_speakers))
        self._kick()

    def enqueue_summary(self, mid: str) -> None:
        """Summarise on this PC once no transcription is waiting (re-queuing a queued meeting is a no-op)."""
        with self._lock:
            if mid not in self._sq:
                self._sq.append(mid)
        self.repo.update(mid, summary_status="QUEUED", summary_error=None)
        self.notify("meeting_updated", {"id": mid, "status": "READY", "summary_status": "QUEUED"})
        self._kick()

    def _kick(self) -> None:
        with self._lock:
            self._wake.set()
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name="pip-meetings", daemon=True)
                self._worker.start()

    def wait_idle(self, timeout: float = 600.0) -> bool:
        """Tests: block until every transcription and summary is processed."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self._lock:
                if self._q.unfinished_tasks == 0 and not self._sq and not self._vq and not self._busy:
                    return True
            time.sleep(0.05)
        return False

    def _run(self) -> None:
        failures = 0
        while True:
            try:
                if not self._run_one():
                    return
                failures = 0
            except Exception:  # a failing failure path (database busy) must not end the worker: the jobs behind
                failures += 1  # it would wait until something new is queued
                log.exception("meetings worker job failed")
                if failures >= 3:  # still failing (database closed at shutdown): stop; the next _kick restarts it
                    with self._lock:
                        self._worker = None
                    return
                time.sleep(1.0)

    def _run_one(self) -> bool:
        """One pass of the worker: run the next job, or wait for one. False = idle long enough, the worker ends."""
        try:
            mid, n = self._q.get_nowait()
        except queue.Empty:
            mid = ""
        if mid == UPGRADE_JOB:
            self._run_upgrade()
            return True
        if mid.startswith(TRIM_JOB):
            self._run_trim(mid.removeprefix(TRIM_JOB))
            return True
        if mid:
            self._run_transcription(mid, n)
            return True
        with self._lock:
            smid = self._sq[0] if self._sq else ""
        if smid:
            self._run_summary(smid)
            return True
        with self._lock:
            vmid = self._vq[0] if self._vq else ""
        if vmid:
            self._run_vectors(vmid)
            return True
        if not self._wake.wait(IDLE_EXIT_S):
            with self._lock:
                if self._q.empty() and not self._sq and not self._vq:
                    self.stt.unload()  # give the memory back until the next meeting
                    self._worker = None
                    return False
        self._wake.clear()
        return True

    def _run_transcription(self, mid: str, n: int | None) -> None:
        with self._lock:
            redo = self._redo.pop(mid, None)
        usual = None
        try:
            self._switch_model()
            self._busy, self._busy_kind = mid, "transcribe"
            if self._llm_warm and self.local_ai is not None:
                self.local_ai.unload()  # Whisper gets the GPU memory the summariser held
                self._llm_warm = False
            model = (redo or {}).get("model")
            if model and getattr(self.stt, "model_name", None) != model:  # this meeting only: another model
                usual, self.stt = self.stt, self._make_stt(model)
                self.stt.vocabulary = list(getattr(usual, "vocabulary", []))
                usual.unload()
            self.transcribe(mid, n, carry=redo)
        except Exception as e:
            errors.report(self.m.db, "meetings", "Meeting transcription failed", str(e), e, meeting=mid)
            self.repo.update(mid, status="FAILED", error=str(e)[:300])
            self.notify("meeting_updated", {"id": mid, "status": "FAILED"})
        finally:
            if usual is not None:
                self.stt.unload()
                self.stt = usual
            self._busy = self._busy_kind = ""
            self._q.task_done()

    # ---- search by meaning (vectors.py): background, lowest priority --------------------------------------
    def enqueue_vectors(self, mid: str) -> None:
        if self.vectors is None or not self.vectors.enabled():
            return
        with self._lock:
            if mid not in self._vq:
                self._vq.append(mid)
        self._kick()

    def backfill_vectors(self) -> int:
        """Queue every finished meeting without vectors from the current model (after the model is downloaded)."""
        if self.vectors is None or not self.vectors.ready():
            return 0
        self._vectors_backfilled = True
        todo = self.vectors.missing([m["id"] for m in self.repo.with_status("READY")])
        for mid in todo:
            self.enqueue_vectors(mid)
        return len(todo)

    def _run_vectors(self, mid: str) -> None:
        def drop() -> None:
            with self._lock:
                if mid in self._vq:
                    self._vq.remove(mid)

        def urgent() -> bool:  # transcriptions, summaries and voice commands always go first
            with self._lock:
                return not self._q.empty() or bool(self._sq) or self.voice_busy()

        v = self.vectors
        m = self.repo.get(mid)
        if v is None or m is None or m["status"] != "READY" or not v.ready():
            drop()
            if v is not None and not v.ready():
                with self._lock:
                    self._vq.clear()  # no model: backfill_vectors() queues them again once it is there
            return
        if urgent():
            if self.voice_busy() and self._q.empty() and not self._sq:
                time.sleep(0.5)  # only a voice command is waiting: don't spin
            return
        self._busy, self._busy_kind = mid, "embed"
        try:
            if v.index(m, self.repo.segments(mid), urgent):
                drop()
        except LocalAIError as e:
            log.info("meeting %s: embedding skipped: %s", mid, e)
            v.forget_ready()
            drop()
        except Exception as e:
            errors.report(self.m.db, "meetings", "Indexing a meeting for search failed", str(e), e, meeting=mid)
            drop()
        finally:
            self._busy = self._busy_kind = ""

    def links(self) -> links_mod.Links:
        """Series, subjects and replaced items across meetings (links.py), rebuilt when a meeting changed."""
        row = self.m.db.one("SELECT COUNT(*), MAX(updated_at) FROM meetings")
        key = (tuple(row) if row else (), tuple(self.vocabulary()))
        if self._links is None or self._links[0] != key:
            people = [p["name"] for p in self.repo.profiles()]
            self._links = (key, links_mod.build(self.repo.all_with_summaries(), self.vocabulary(), people))
        return self._links[1]

    def folder_ids(self, folder: str | None) -> set[str] | None:
        """The meetings in a folder (its id or name; NO_FOLDER = those in none); None = no folder asked for.
        KeyError when there is no such folder: a question kept to a folder never falls back to every meeting."""
        if not folder:
            return None
        fid: str | None = None
        if folder != NO_FOLDER:
            row = self.m.db.one("SELECT id FROM note_folders WHERE id=? OR name=? COLLATE NOCASE "
                                "ORDER BY id=? DESC", (folder, folder.strip(), folder))
            if row is None:
                raise KeyError(folder)
            fid = str(row["id"])
        return {m["id"] for m in self.repo.list() if (m.get("folder_id") or None) == fid}

    def move_to_folder(self, ids: list[str], folder_id: str | None) -> int:
        """Put meetings in a folder (None = in no folder). Returns how many were moved."""
        if folder_id and self.m.db.one("SELECT 1 FROM note_folders WHERE id=?", (folder_id,)) is None:
            raise KeyError(folder_id)
        n = 0
        for mid in dict.fromkeys(ids):
            m = self.repo.get(mid)
            if m is not None and self.repo.update(mid, folder_id=folder_id or None):
                n += 1
                self.notify("meeting_updated", {"id": mid, "status": m["status"]})
        return n

    def scope_ids(self, topic: str = "", person: str = "", series: str = "") -> set[str] | None:
        """The meetings of a topic, a person or a series (picked in the graph); None = no scope given."""
        if not (topic or person or series):
            return None
        ids: set[str] = set()
        lk = self.links()
        if topic:
            ids |= set(lk.with_subject(topic))
        if series:
            ids |= set(lk.in_series(series))
        if person:
            who = person.strip().lower()
            for m in lk.meetings.values():
                if any(str(sp.get("name") or "").strip().lower() == who for sp in m.get("speakers") or []):
                    ids.add(m["id"])
        return ids

    def _run_summary(self, mid: str) -> None:
        """One local summary job. Leaves it queued (Yielded) when a transcription or a voice command needs the
        machine; the parts already summarised are kept in `_partial`."""
        waited = 0.0
        while self.voice_busy() and self._q.empty() and waited < VOICE_WAIT_S:
            time.sleep(0.25)
            waited += 0.25
        if not self._q.empty():
            return  # transcription first; this summary stays at the head of its queue
        patient = waited < VOICE_WAIT_S  # a voice capture that never ends must not stall summaries forever

        def done() -> None:
            with self._lock:
                if mid in self._sq:
                    self._sq.remove(mid)
            self._partial.pop(mid, None)
            self._sum_progress.pop(mid, None)
            self._restyle.discard(mid)

        m = self.repo.get(mid)
        if m is None or m["status"] != "READY" or self.local_ai is None:
            if m is not None and m["status"] == "READY":
                self.repo.update(mid, summary_status="FAILED", summary_error="local AI is not set up")
                self.notify("meeting_updated", {"id": mid, "status": "READY", "summary_status": "FAILED"})
            done()
            return
        self._busy, self._busy_kind = mid, "summarize"
        try:  # the job leaves the queue only once its result is stored (wait_idle / status stay truthful)
            self._summary_job(mid, m, patient)
        except Yielded:
            log.info("meeting %s: summary paused after %d part(s) for more urgent work", mid,
                     len(self._partial.get(mid, {})))
            self.repo.update(mid, summary_status="QUEUED")
            self.notify("meeting_updated", {"id": mid, "status": "READY", "summary_status": "QUEUED"})
            return
        except Exception as e:
            if isinstance(e, LocalAIError):
                log.warning("meeting %s: local summary failed: %s", mid, e)
            else:
                errors.report(self.m.db, "meetings", "Meeting summary failed", str(e), e, meeting=mid)
            self.repo.update(mid, summary_status="FAILED", summary_error=str(e)[:300])
            self.notify("meeting_updated", {"id": mid, "status": "READY", "summary_status": "FAILED"})
            self.touched(mid)  # the vault still gets the meeting, without a summary
            done()
            return
        finally:
            self._busy = self._busy_kind = ""
        done()

    def _summary_job(self, mid: str, m: dict[str, Any], patient: bool) -> None:
        assert self.local_ai is not None
        self.local_ai.check_ready()
        self.stt.unload()  # the meeting Whisper model is reloaded for the next transcription
        self.repo.update(mid, summary_status="SUMMARIZING", summary_error=None)
        self.notify("meeting_updated", {"id": mid, "status": "READY", "summary_status": "SUMMARIZING"})

        def progress(i: int, n: int) -> None:
            self._sum_progress[mid] = (i, n)
            self.notify("meeting_updated", {"id": mid, "status": "READY", "summary_status": "SUMMARIZING",
                                            "summary_part": i, "summary_parts": n})

        self._llm_warm = True
        if mid in self._restyle and m.get("summary"):  # only the format changed: redo just the template step
            self._save_summary(mid, self._apply_template(self.local_ai, m, dict(m["summary"])), m.get("summary_engine")
                               or self.local_ai.engine)
            return
        data = summarize_local(self.local_ai, m, self.repo.segments(mid), self._context(m),
                               notes=self._partial.setdefault(mid, {}),
                               should_yield=lambda: not self._q.empty() or (patient and self.voice_busy()),
                               on_progress=progress, careful=self.summary_quality() != "fast",
                               user_name=self.my_name())
        self._save_summary(mid, self._apply_template(self.local_ai, m, data), self.local_ai.engine)
        log.info("meeting %s summarised on this PC (%s)", mid, self.local_ai.engine)

    def _context(self, m: dict[str, Any]) -> str:
        people = [sp["name"] for sp in m.get("speakers", [])]
        words = self.vocabulary()
        day = act_mod.meeting_day(m)
        notes = " ".join(str(m.get("notes") or "").split())[:1500]
        return "\n".join(x for x in (f"Speakers: {', '.join(people)}" if people else "",
                                     f"Context from the user (who, what, why - use it, don't quote it): {notes}" if notes else "",
                                     f"Spellings of names and terms: {', '.join(words)}" if words else "",
                                     f"Meeting date: {day.strftime('%A %Y-%m-%d')}",
                                     self._known_topics(m), self._series_before(m)) if x)

    def _series_before(self, m: dict[str, Any]) -> str:
        """The previous summarised meeting of the same series (links.py), as background for this summary
        (ADR-064): names, open threads and earlier decisions read right, and a changed decision can be seen as one.
        The prompts still take every item from THIS transcript only; the check pass drops anything copied."""
        try:
            lk = self.links()
            name = lk.series.get(m["id"])
            if not name:
                return ""
            before = [lk.meetings[i] for i in lk.in_series(name)
                      if i != m["id"] and lk.meetings[i].get("summary")
                      and str(lk.meetings[i].get("started_at") or "") < str(m.get("started_at") or "")]
        except Exception as e:  # never let the hint stop a summary
            log.warning("series context failed: %s", e)
            return ""
        if not before:
            return ""
        prev = before[0]
        sm = prev.get("summary") or {}
        parts = [f"Outcome: {sm['outcome']}" if sm.get("outcome") else "",
                 "Decisions: " + "; ".join(str(d) for d in (sm.get("decisions") or [])[:6]) if sm.get("decisions") else "",
                 "Changes: " + "; ".join(str(c.get("change")) for c in (sm.get("changes") or [])[:6] if isinstance(c, dict))
                 if sm.get("changes") else "",
                 "Open action items: " + "; ".join(
                     f"{a.get('task')}" + (f" ({a['owner']})" if a.get("owner") else "")
                     for a in (sm.get("action_items") or [])[:8] if isinstance(a, dict) and not a.get("done"))
                 if any(isinstance(a, dict) and not a.get("done") for a in sm.get("action_items") or []) else ""]
        body = " ".join(x for x in parts if x)[:1200]
        if not body:
            return ""
        return (f"Previous meeting in this series \"{name}\" ({str(prev.get('started_at') or '')[:10]}) - background "
                f"only, not part of this transcript; list an item only if it is said again here: {body}")

    def _known_topics(self, m: dict[str, Any]) -> str:
        """The topic names earlier summaries used (graph.topic_catalog), so this summary joins them (ADR-037)."""
        try:
            others = [x for x in self.repo.all_with_summaries() if x["id"] != m["id"]]
            names = topic_catalog(others, [p["name"] for p in self.repo.profiles()])
        except Exception as e:  # never let the hint stop a summary
            log.warning("topic catalog failed: %s", e)
            return ""
        return f"Topics already used in earlier meetings: {'; '.join(names)}" if names else ""

    def _read(self, path: Path, start_s: float, end_s: float) -> np.ndarray:
        a, b = int(start_s * SR), int(end_s * SR)
        raw = np.fromfile(path, dtype="<i2", count=max(0, b - a), offset=44 + 2 * a)
        return raw.astype(np.float32) / 32768.0

    @staticmethod
    def _quiet_cut(audio: np.ndarray, at_s: float) -> float:
        """The quietest 100 ms in the CUT_SEARCH_S before `at_s` (relative to `audio`), so no word is cut."""
        lo = max(0, int((at_s - CUT_SEARCH_S) * SR))
        hi = min(len(audio), int(at_s * SR))
        seg = audio[lo:hi]
        n = len(seg) // 1600
        if n < 2:
            return at_s
        rms = (seg[: n * 1600].reshape(n, 1600) ** 2).mean(axis=1)
        return (lo + int(np.argmin(rms)) * 1600 + 800) / SR

    def transcribe(self, mid: str, num_speakers: int | None = None, carry: dict[str, Any] | None = None) -> None:
        m = self.repo.get(mid)
        if m is None:
            return
        path = Path(m["audio_path"])
        total = max(0.0, (path.stat().st_size - 44) / (SR * 2)) if path.exists() else 0.0
        if total <= 0:
            raise RuntimeError("the recording is empty")
        self.repo.update(mid, status="TRANSCRIBING", progress=0.0, error=None)
        self.notify("meeting_updated", {"id": mid, "status": "TRANSCRIBING", "progress": 0.0})
        segments: list[dict[str, Any]] = []
        pos = 0.0
        last_note = 0.0
        while pos < total - 0.3:
            end = min(total, pos + WINDOW_S)
            audio = self._read(path, pos, min(total, end + 1.0))
            if end < total:
                end = pos + self._quiet_cut(audio, end - pos)
                audio = audio[: int((end - pos) * SR)]

            def progress(seg_end: float, base: float = pos) -> None:
                nonlocal last_note
                frac = min(0.99, (base + seg_end) / total)
                if frac - last_note >= 0.02:
                    last_note = frac
                    self.repo.update(mid, progress=round(frac, 3))
                    self.notify("meeting_updated", {"id": mid, "status": "TRANSCRIBING", "progress": round(frac, 3)})

            tidy = self.cleanup()
            vocab = self.vocabulary()
            for s0, s1, raw in self.stt.transcribe_segments(audio, progress):
                text = clean_text(raw, vocab) if tidy else raw
                if not text:  # nothing but "um" / "mm-hmm"
                    continue
                feats = self.voiceprint(audio[int(s0 * SR): int(s1 * SR)])
                segments.append({"start_s": round(pos + s0, 2), "end_s": round(pos + s1, 2), "text": text,
                                 "raw_text": raw if text != raw else None,
                                 "embedding": [round(float(x), 5) for x in feats] if feats is not None else None})
            pos = end
        end_sentences(segments)
        self._assign_speakers(mid, segments, num_speakers)
        if carry:
            self._carry_names(mid, carry.get("segments") or [], carry.get("speakers") or [])
        self._partial.pop(mid, None)  # a new transcript: parts summarised from an old one are stale
        self.repo.update(mid, status="READY", progress=1.0, duration_s=round(total, 2), speech_model=self.engine_label())
        log.info("meeting %s transcribed: %d segments", mid, len(segments))
        self.notify("meeting_updated", {"id": mid, "status": "READY", "progress": 1.0})
        self.touched(mid)  # no summary yet: the user asks for one on the meeting's page

    # ---- speech engine (ADR-039) -----------------------------------------------------------------------
    def _make_stt(self, name: str) -> Any:
        if is_parakeet(name):
            if self.parakeet_dir is not None:
                return ParakeetSTT(self.parakeet_dir, fallback=self._whisper_fallback, custom=True)
            return ParakeetSTT(default_folder(self.data_dir), fallback=self._whisper_fallback)
        return SpeechToText(name)

    def _whisper_fallback(self) -> SpeechToText:
        """Whisper for a meeting when Parakeet can't be fetched or loaded (offline on first use, broken file)."""
        name = self.whisper_model()
        if self._fallback_stt is None or self._fallback_stt.model_name != name:
            self._fallback_stt = SpeechToText(name)
        self._fallback_stt.vocabulary = list(getattr(self.stt, "vocabulary", []))
        return self._fallback_stt

    def engine_label(self) -> str:
        """The speech model that actually made the last transcript (Whisper when Parakeet fell back)."""
        if getattr(self.stt, "using_fallback", False):
            return str(getattr(self.stt.fallback(), "model_name", "") or "whisper")
        return str(getattr(self.stt, "label", None) or getattr(self.stt, "model_name", "") or "")

    def set_speech_model(self, name: str) -> None:
        """Use another meeting speech model from the next transcription on (never in the middle of one)."""
        self._want_model = name
        if not self._busy:
            self._switch_model()

    def _switch_model(self) -> None:
        name, self._want_model = self._want_model, ""
        if not name or getattr(self.stt, "model_name", None) == name:
            return
        vocab = list(getattr(self.stt, "vocabulary", []))
        self.stt.unload()
        self.stt = self._make_stt(name)
        self.stt.vocabulary = vocab
        log.info("meeting speech model: %s", name)

    # ---- voiceprints (ADR-038) ------------------------------------------------------------------------
    def neural_ready(self) -> bool:
        """The speaker model is on disk (fetched once, on the worker thread, before the first use)."""
        if self.voiceprints is None:
            return False
        if not self._vp_checked:
            self._vp_checked = True
            self.voiceprints.fetch()
        return self.voiceprints.available()

    def voiceprint(self, audio: np.ndarray) -> np.ndarray | None:
        if self.neural_ready():
            try:
                return self.voiceprints.embed(audio)  # type: ignore[union-attr]
            except Exception as e:  # a broken model file must not lose the transcript
                log.warning("speaker model failed (%s) - using MFCC features", e)
                self.voiceprints = None
        return diarize.voice_features(audio)

    def upgrade_voiceprints(self) -> None:
        """Queue the one-time upgrade of old (MFCC) voiceprints to the speaker model's, after transcriptions."""
        if self.voiceprints is not None:
            self._q.put((UPGRADE_JOB, None))
            self._kick()

    def _run_upgrade(self) -> None:
        try:
            self._busy, self._busy_kind = UPGRADE_JOB, "voiceprints"
            n = self.reembed_all()
            if n:
                log.info("voiceprints upgraded for %d meetings", n)
        except Exception as e:
            errors.report(self.m.db, "meetings", "Voiceprint upgrade failed", str(e), e)
        finally:
            self._busy = self._busy_kind = ""
            self._q.task_done()

    def reembed_all(self) -> int:
        """Recompute every stored line's voiceprint from the recording with the speaker model, keeping the
        transcript, the speakers and the names the user gave; then rebuild each remembered voice from the lines
        of the speakers it names. Meetings already done (or whose audio is gone) are skipped. Returns how many
        meetings changed."""
        if not self.neural_ready():
            return 0
        dim = self.voiceprints.dim  # type: ignore[union-attr]
        done = 0
        for m in self.repo.list():
            segs = self.repo.segments(m["id"], with_embeddings=True)
            path = Path(m.get("audio_path") or "")
            if not segs or not path.exists() or not any(_needs_voiceprint(s, dim) for s in segs):
                continue
            total = max(0.0, (path.stat().st_size - 44) / (SR * 2))
            audio = self._read(path, 0.0, total)
            rows = []
            for s in segs:
                v = self.voiceprint(audio[int(s["start_s"] * SR): int(s["end_s"] * SR)])
                rows.append((s["id"], [round(float(x), 5) for x in v] if v is not None else None))
            self.repo.set_embeddings(rows)
            done += 1
        if done:
            for p in self.repo.profiles():
                lines = [s for s in self.repo.profile_segments(p["id"]) if len(s["embedding"]) == dim]
                if lines:
                    w = np.array([max(0.1, s["end_s"] - s["start_s"]) for s in lines])
                    emb = (np.array([s["embedding"] for s in lines]) * w[:, None]).sum(0) / w.sum()
                    self.repo.set_profile_embedding(p["id"], [round(float(x), 5) for x in emb], len(lines))
        return done

    def _assign_speakers(self, mid: str, segments: list[dict[str, Any]], num_speakers: int | None) -> None:
        """Who said each line. A PC recording with both tracks (capture/pc.py) is split first: lines louder on the
        microphone are the room, lines louder in the PC's sound are the call, and the two sides are clustered
        separately, so a voice on the call never merges with one in the room. Forcing the number of people
        (Detect again) clusters everything together."""
        profiles = self.repo.profiles(with_embeddings=True)
        sides = self._sides(mid, segments) if num_speakers is None else None
        groups = [["room", "call"], sides] if sides and len(set(sides)) == 2 else [["all"], ["all"] * len(segments)]
        labels = [0] * len(segments)
        known: dict[int, dict[str, Any]] = {}
        side_of: dict[int, str] = {}
        offset = 0
        for g in groups[0]:
            idx = [i for i, x in enumerate(groups[1]) if x == g]
            if not idx:
                continue
            feats = [np.array(segments[i]["embedding"]) if segments[i].get("embedding") else None for i in idx]
            d = diarize.diarize(feats, [segments[i]["end_s"] - segments[i]["start_s"] for i in idx], num_speakers,
                                known=[p["embedding"] for p in profiles])
            for c, prof in diarize.match_profiles(d, profiles).items():
                known[c + offset] = prof
            for i, lab in zip(idx, d.labels, strict=True):
                labels[i] = lab + offset
            n_g = max(d.labels) + 1 if d.labels else 0
            side_of.update({c + offset: g for c in range(n_g)})
            offset += n_g
        for s, lab in zip(segments, labels, strict=True):
            s["speaker_key"] = f"S{lab + 1}"
        speakers = [{"key": f"S{i + 1}", "name": known[i]["name"] if i in known else speaker_label(i + 1),
                     "profile_id": known[i]["id"] if i in known else None, "auto": i in known} for i in range(offset)]
        room = [i for i in range(offset) if side_of.get(i) == "room"]
        me = self.my_name()
        if len(room) == 1 and room[0] not in known and me:  # one voice on this PC's microphone: the user
            speakers[room[0]]["name"] = me
        self.repo.replace_transcript(mid, segments, speakers)

    def _sides(self, mid: str, segments: list[dict[str, Any]]) -> list[str] | None:
        """"room" / "call" per line for a PC recording that kept both tracks, else None."""
        from ..capture.pc import channel_of

        m = self.repo.get(mid)
        tracks = Path(m["audio_path"]).with_suffix(".tracks.raw") if m and m.get("audio_path") else self.dir / f"{mid}.tracks.raw"
        if not tracks.exists():
            return None
        out = [channel_of(tracks, s["start_s"], s["end_s"]) for s in segments]
        return None if any(x is None for x in out) else [str(x) for x in out]

    def retranscribe(self, mid: str, model: str | None = None, num_speakers: int | None = None,
                     shift_s: float = 0.0) -> dict[str, Any]:
        """Transcribe a meeting again, optionally with another speech model (this meeting only). Names the user
        gave carry over to the new lines that overlap the old ones (`shift_s`: how much later the old lines sit in
        the recording now, after a trimmed start was put back); the summary is redone as after any transcription,
        and what the user did with its action items is kept."""
        m = self.repo.get(mid)
        if m is None:
            raise KeyError(mid)
        if m["status"] in ("RECORDING", "QUEUED", "TRANSCRIBING"):
            raise RuntimeError(f"the meeting is {m['status'].lower()} - wait for it to finish")
        if model and model not in SPEECH_MODELS:
            raise ValueError(f"unknown speech model {model!r}")
        old = {"segments": [{"start_s": s["start_s"] + shift_s, "end_s": s["end_s"] + shift_s, "speaker_key": s["speaker_key"]}
                            for s in self.repo.segments(mid)],
               "speakers": self.repo.speakers(mid), "model": model}
        with self._lock:
            self._redo[mid] = old
        self.repo.update(mid, status="QUEUED", progress=0.0, error=None)
        self.notify("meeting_updated", {"id": mid, "status": "QUEUED"})
        self.enqueue(mid, num_speakers)
        return {"queued": True, "model": model or getattr(self.stt, "model_name", "")}

    def trim(self, mid: str, start_s: float = 0.0, end_s: float | None = None) -> dict[str, Any]:
        """Keep only the part of the recording the meeting took: from `start_s` (it started late into the recording)
        to `end_s` (the recording ran on after it; None = to the end). The audio and lines outside go, the lines
        kept move to the new start, and the summary is made again. No new transcription - the lines kept stay as
        they are, with their speakers and names. The trimmed audio is kept, so `untrim` can put it back."""
        m = self.repo.get(mid)
        if m is None:
            raise KeyError(mid)
        if m["status"] not in ("READY", "FAILED"):
            raise RuntimeError(f"the meeting is {m['status'].lower()} - wait for it to finish")
        path = Path(m["audio_path"])
        total = max(0.0, (path.stat().st_size - 44) / (SR * 2)) if path.exists() else 0.0
        start = max(0.0, float(start_s))
        end = total if end_s is None or end_s >= total - 0.05 else float(end_s)
        if end > total + 0.05:
            raise ValueError(f"the recording is only {_clock(total)} long")
        if end - start < MIN_KEEP_S:
            raise ValueError(f"keep at least {MIN_KEEP_S:.0f} seconds: the start must come before the end")
        if start < 0.05 and end >= total:
            raise ValueError("nothing to trim: pick a later start or an earlier end")
        with self._lock:
            self._trims[mid] = (start, end if end < total else None)
        self.repo.update(mid, status="QUEUED", error=None)
        self.notify("meeting_updated", {"id": mid, "status": "QUEUED"})
        self._q.put((TRIM_JOB + mid, None))  # through the worker: a summary in progress steps aside first
        self._kick()
        return {"queued": True, "start_s": round(start, 2), "end_s": round(end, 2),
                "cut_off_s": round(start + total - end, 2)}

    def trimming(self, mid: str) -> bool:
        return mid in self._trims or (self._busy == mid and self._busy_kind == "trim")

    def _run_trim(self, mid: str) -> None:
        with self._lock:
            job = self._trims.get(mid)
        m = self.repo.get(mid)
        try:
            if m is None or job is None:
                return
            self._busy, self._busy_kind = mid, "trim"
            with self._lock:
                self._trims.pop(mid, None)
            had_lines = bool(self.repo.segments(mid))
            head_s, dur = trim_audio(Path(m["audio_path"]), *job)
            self.repo.trim_transcript(mid, head_s, job[1])
            self._partial.pop(mid, None)  # parts summarised from the longer transcript are stale
            # whole seconds (times are stored to the second), the same as `untrim`, so undoing lands on the old start
            start = datetime.fromisoformat(m["started_at"].replace("Z", "+00:00")) + timedelta(seconds=round(head_s))
            status = "READY" if had_lines else "QUEUED"  # never transcribed (it failed): transcribe what is left
            self.repo.update(mid, status=status, progress=1.0 if had_lines else 0.0, duration_s=round(dur, 2),
                             started_at=utc_iso(start), ended_at=utc_iso(start + timedelta(seconds=dur)))
            log.info("meeting %s trimmed: %.0f s off the start, now %.0f s", mid, head_s, dur)
            self.notify("meeting_updated", {"id": mid, "status": status})
            if had_lines:
                self.touched(mid)
            else:
                self.enqueue(mid)
        except Exception as e:
            errors.report(self.m.db, "meetings", "Trimming the recording failed", str(e), e, meeting=mid)
            if m is not None:
                self.repo.update(mid, status=m["status"], error=f"Trimming the recording failed: {e}"[:300])
                self.notify("meeting_updated", {"id": mid, "status": m["status"]})
        finally:
            with self._lock:
                self._trims.pop(mid, None)
            self._busy = self._busy_kind = ""
            self._q.task_done()

    def untrim(self, mid: str) -> dict[str, Any]:
        """Put the audio a trim removed back and transcribe the whole recording again (names carry over)."""
        m = self.repo.get(mid)
        if m is None:
            raise KeyError(mid)
        if m["status"] not in ("READY", "FAILED"):
            raise RuntimeError(f"the meeting is {m['status'].lower()} - wait for it to finish")
        path = Path(m["audio_path"])
        head_s, tail_s = trimmed(path)
        if head_s <= 0 and tail_s <= 0:
            raise ValueError("nothing was trimmed off this recording")
        dur = untrim_audio(path)
        start = datetime.fromisoformat(m["started_at"].replace("Z", "+00:00")) - timedelta(seconds=round(head_s))
        self.repo.update(mid, duration_s=round(dur, 2), started_at=utc_iso(start),
                         ended_at=utc_iso(start + timedelta(seconds=dur)))
        return self.retranscribe(mid, shift_s=head_s)

    def merge(self, ids: list[str]) -> dict[str, Any]:
        """Join recordings of one meeting that was recorded in parts (the recording stopped and was started again):
        the audio is put end to end in time order, the lines move to their place in the joined recording, speakers
        are detected again over the whole meeting (names the user gave carry over) and the meeting's notes say it
        was merged, when the recording stopped and how long was not recorded. The earliest part is kept; the others
        are deleted. A summary is cleared (make it again); parts whose action items were already turned into tasks,
        reminders or parked notes are refused, since those items point at a part's summary."""
        ids = list(dict.fromkeys(ids))
        if len(ids) < 2:
            raise ValueError("pick at least two recordings to merge")
        parts = []
        for mid in ids:
            m = self.repo.get(mid)
            if m is None:
                raise KeyError(mid)
            parts.append(m)
        busy = {r.mid for r in self._rec.values()} | ({self._busy} if self._busy else set())
        for m in parts:
            if m["id"] in busy or m["status"] != "READY" or self.trimming(m["id"]):
                raise RuntimeError(f"\"{m['title']}\" is {m['status'].lower()} - wait for it to finish")
            if m.get("summary_status") in ("QUEUED", "SUMMARIZING"):
                raise RuntimeError(f"\"{m['title']}\" is being summarised - wait for it to finish")
            if any(trimmed(Path(m["audio_path"]))):
                raise ValueError(f"\"{m['title']}\" was trimmed: undo the trim first")
            if not Path(m["audio_path"]).exists():
                raise ValueError(f"the recording of \"{m['title']}\" is missing")
        used = {v["meeting_id"] for v in self.item_sources().values()}
        for m in parts:
            if m["id"] in used:
                raise ValueError(f"action items of \"{m['title']}\" are already tasks, reminders or parked notes")

        parts.sort(key=lambda m: m["started_at"])
        keep = parts[0]
        path = Path(keep["audio_path"])
        tracks = [Path(m["audio_path"]).with_suffix(".tracks.raw") for m in parts]
        tmp = path.with_name(path.name + ".merge")
        offsets: list[float] = []
        total = 0
        with tmp.open("wb") as out:
            out.write(wav_header(0))
            for m in parts:
                offsets.append(total / (SR * 2))
                with Path(m["audio_path"]).open("rb") as f:
                    f.seek(44)
                    total += _copy_even(f, out)
            out.seek(0)
            out.write(wav_header(total))
        segs: list[dict[str, Any]] = []
        old_segs: list[dict[str, Any]] = []
        old_speakers: list[dict[str, Any]] = []
        for n, (m, off) in enumerate(zip(parts, offsets, strict=True)):
            for s in self.repo.segments(m["id"], with_embeddings=True):
                moved = {**s, "start_s": round(s["start_s"] + off, 2), "end_s": round(s["end_s"] + off, 2)}
                segs.append(moved)
                old_segs.append({**moved, "speaker_key": f"{n}:{s['speaker_key']}"})
            old_speakers += [{**sp, "key": f"{n}:{sp['key']}"} for sp in self.repo.speakers(m["id"])]

        def clock(iso: str) -> str:
            return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(self.m.tz).strftime("%H:%M")

        lines, missing = [], 0.0
        for prev, nxt, off in zip(parts, parts[1:], offsets[1:], strict=False):
            gap = 0.0
            if prev.get("ended_at"):
                gap = max(0.0, (datetime.fromisoformat(nxt["started_at"].replace("Z", "+00:00"))
                                - datetime.fromisoformat(prev["ended_at"].replace("Z", "+00:00"))).total_seconds())
            missing += gap
            lines.append(f"the recording stopped at {clock(prev['ended_at'] or prev['started_at'])} and started again "
                         f"at {clock(nxt['started_at'])} ({_clock(off)} into this recording); about {_clock(gap)} "
                         f"in between was not recorded")
        note = (f"Merged from {len(parts)} recordings, since the recording was stopped partway through: "  # private-ok
                + "; ".join(lines) + ".")
        notes = "\n\n".join([note] + [str(m["notes"]).strip() for m in parts if (m.get("notes") or "").strip()])
        default = re.compile(r"^Meeting\W+\w{3} \w{3} \d+, \d+:\d+$")
        title = next((m["title"] for m in parts if m.get("title") and not default.match(m["title"])), keep["title"])

        os.replace(tmp, path)
        if all(t.exists() for t in tracks):  # a PC recording's room/call tracks, end to end like the audio
            with path.with_suffix(".tracks.merge").open("wb") as out:
                for t in tracks:
                    with t.open("rb") as f:
                        shutil.copyfileobj(f, out)
            os.replace(path.with_suffix(".tracks.merge"), tracks[0])
        else:
            tracks[0].unlink(missing_ok=True)  # tracks that no longer line up with the audio would mislead speakers
        dur = total / (SR * 2)
        last = parts[-1]
        self.repo.update(keep["id"], title=title, duration_s=round(dur, 2), ended_at=last.get("ended_at"),
                         gaps_s=round(sum(float(m.get("gaps_s") or 0) for m in parts) + missing, 2), notes=notes,
                         summary_json=None, summary_status="NONE", summary_engine=None, summary_error=None)
        self._partial.pop(keep["id"], None)
        self._assign_speakers(keep["id"], segs, None)
        self._carry_names(keep["id"], old_segs, old_speakers)
        for m in parts[1:]:
            with self.m.tasks.db.tx() as c:  # tasks made from a part now come from the merged meeting
                c.execute("UPDATE tasks SET source_ref=? WHERE source='meeting' AND source_ref=?", (keep["id"], m["id"]))
            self.delete(m["id"])
        log.info("meetings %s merged into %s: %.0f s, %.0f s not recorded", [m["id"] for m in parts[1:]],
                 keep["id"], dur, missing)
        self.notify("meeting_updated", {"id": keep["id"], "status": "READY"})
        self.touched(keep["id"])
        self.m.changed()
        return {"id": keep["id"], "merged": [m["id"] for m in parts[1:]], "duration_s": round(dur, 2),
                "not_recorded_s": round(missing, 2), "notes": notes}

    def _carry_names(self, mid: str, old_segs: list[dict[str, Any]], old_speakers: list[dict[str, Any]]) -> None:
        """After a re-transcription: each new speaker without a recognised voice takes the name the user gave
        the old speaker it overlaps most (by talk time)."""
        named = {sp["key"]: sp for sp in old_speakers if not _DEFAULT_NAME.match(sp["name"] or "")}
        if not named or not old_segs:
            return
        old_segs = sorted(old_segs, key=lambda o: o["start_s"])
        votes: dict[str, Counter[str]] = defaultdict(Counter)
        j = 0
        for seg in self.repo.segments(mid):
            while j < len(old_segs) and old_segs[j]["end_s"] <= seg["start_s"]:
                j += 1
            k = j
            while k < len(old_segs) and old_segs[k]["start_s"] < seg["end_s"]:
                o = old_segs[k]
                ov = min(seg["end_s"], o["end_s"]) - max(seg["start_s"], o["start_s"])
                if ov > 0 and o["speaker_key"] in named:
                    votes[seg["speaker_key"]][o["speaker_key"]] += ov
                k += 1
        taken = {sp["name"] for sp in self.repo.speakers(mid) if sp.get("auto")}
        for sp in self.repo.speakers(mid):
            if sp.get("auto") or not votes[sp["key"]]:
                continue
            okey = votes[sp["key"]].most_common(1)[0][0]
            name = named[okey]["name"]
            if name in taken:
                continue
            taken.add(name)
            self.repo.rename_speaker(mid, sp["key"], name, named[okey].get("profile_id"))

    def rediarize(self, mid: str, num_speakers: int | None) -> None:
        """Re-run speaker detection (e.g. with the number of people the user knows were there) - no new
        transcription; names the user gave are kept where a remembered voice matches again."""
        segs = self.repo.segments(mid, with_embeddings=True)
        if not segs:
            raise ValueError("this meeting has no transcript yet")
        self._assign_speakers(mid, segs, num_speakers)
        self.notify("meeting_updated", {"id": mid, "status": "READY"})
        self.touched(mid)

    # ---- review ---------------------------------------------------------------------------------------------
    def speaker_centroid(self, mid: str, key: str) -> tuple[list[float], int] | None:
        rows = [s for s in self.repo.segments(mid, with_embeddings=True) if s["speaker_key"] == key and s["embedding"]]
        if not rows:
            return None
        dims = [len(s["embedding"]) for s in rows]
        dim = max(set(dims), key=dims.count)
        rows = [s for s in rows if len(s["embedding"]) == dim]
        w = np.array([max(0.1, s["end_s"] - s["start_s"]) for s in rows])
        emb = np.array([s["embedding"] for s in rows])
        return ((emb * w[:, None]).sum(0) / w.sum()).tolist(), len(rows)

    def rename_speaker(self, mid: str, key: str, name: str, remember: bool = True) -> dict[str, Any]:
        name = " ".join(name.split())[:60]
        if not name:
            raise ValueError("name is empty")
        profile_id = None
        if remember:
            cen = self.speaker_centroid(mid, key)
            if cen is not None:
                profile_id = self.repo.learn_profile(name, cen[0], cen[1])
        if not self.repo.rename_speaker(mid, key, name, profile_id):
            raise KeyError(key)
        self.notify("meeting_updated", {"id": mid, "status": "READY"})
        self.touched(mid)
        return {"key": key, "name": name, "profile_id": profile_id}

    def summarize(self, mid: str, engine: str = "local") -> dict[str, Any]:
        """engine "local": queue it for the worker (returns at once); "kimi": ask Kimi now (returns the summary)."""
        m = self.repo.get(mid)
        if m is None:
            raise KeyError(mid)
        if not self.repo.segments(mid):
            raise ValueError("this meeting has no transcript yet")
        if engine == "local":
            if self.local_ai is None:
                raise RuntimeError("local AI is not set up")
            with self._lock:
                self._restyle.discard(mid)  # a full summary, not just a new format
            self.enqueue_summary(mid)
            return {"queued": True, "summary_status": "QUEUED"}
        if self.summarizer is None:
            raise RuntimeError("no AI configured")
        planner = self.summarizer()
        text = render({**m, "summary": None, "notes": ""}, self.repo.segments(mid), "txt")
        self.repo.update(mid, summary_status="SUMMARIZING", summary_error=None)
        self.notify("meeting_updated", {"id": mid, "status": m["status"], "summary_status": "SUMMARIZING"})
        try:
            topics = self._known_topics(m)
            summary = planner.summarize_meeting((topics + "\n\n" if topics else "") + text[-120_000:])
        except Exception as e:
            self.repo.update(mid, summary_status="FAILED", summary_error=str(e)[:300])
            self.notify("meeting_updated", {"id": mid, "status": m["status"], "summary_status": "FAILED"})
            raise
        data = summary.model_dump() if hasattr(summary, "model_dump") else dict(summary)
        data = self._apply_template(tpl.KimiJson(planner), m, clean(data, m["title"]))
        return self._save_summary(mid, data, str(getattr(planner, "model", "kimi")))

    # ---- summary formats (templates.py) ----------------------------------------------------------------
    def template_of(self, m: dict[str, Any]) -> tpl.Template:
        return self.templates.get(m.get("summary_template") or self.default_template())

    def _apply_template(self, llm: Any, m: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
        """The standard summary plus the meeting's format. A failed template step keeps the standard format."""
        t = self.template_of(m)
        lines = transcript_lines(m, self.repo.segments(m["id"]))
        who = f"{self.my_name()} (one of the speakers)" if self.my_name() else "the participants"
        try:
            return tpl.apply(llm, t, data, "\n".join(lines), who)
        except Exception as e:
            log.warning("meeting %s: %s format failed, keeping the standard one: %s", m["id"], t.name, e)
            return {**tpl.apply(llm, self.templates.get(tpl.DEFAULT), data, ""), "template_error": str(e)[:200]}

    def set_template(self, mid: str, tid: str) -> dict[str, Any]:
        """Choose a meeting's summary format. With a summary already there, only the format step reruns."""
        m = self.repo.get(mid)
        if m is None:
            raise KeyError(mid)
        t = self.templates.get(tid)
        if t.id != tid:
            raise ValueError(f"no summary format called {tid!r}")
        self.repo.update(mid, summary_template=t.id)
        if m["status"] != "READY" or not m.get("summary"):
            return {"template": t.id, "queued": False}
        if self.local_ai is None:
            raise RuntimeError("changing the format needs the AI on this computer (Settings > Meetings)")
        with self._lock:
            self._restyle.add(mid)
        self.enqueue_summary(mid)
        return {"template": t.id, "queued": True}

    def upload_summary(self, mid: str, text: str, source: str = "") -> dict[str, Any]:
        """A summary written by another AI agent from the "ai" export (handoff.py) becomes this meeting's summary,
        exactly like one made here: action items keep what the user did with them, dates, calendar, Obsidian."""
        m = self.repo.get(mid)
        if m is None:
            raise KeyError(mid)
        if m["status"] != "READY":
            raise RuntimeError("the meeting isn't transcribed yet")
        with self._lock:
            if m.get("summary_status") == "SUMMARIZING":
                raise RuntimeError("Pipsphere is summarising this meeting right now - wait for it to finish, then upload")
            if mid in self._sq:  # a queued local summary would overwrite the uploaded one
                self._sq.remove(mid)
        data = clean(parse_summary_md(text), m["title"], [sp["name"] for sp in m.get("speakers", [])])
        source = " ".join(source.split())[:40]
        return self._save_summary(mid, data, f"upload/{source}" if source else "upload")

    def _save_summary(self, mid: str, data: dict[str, Any], engine: str) -> dict[str, Any]:
        m = self.repo.get(mid)
        if m is None:
            return data
        old = (m.get("summary") or {}).get("action_items") or []
        for a in data.get("action_items") or []:  # a redone summary keeps what the user did with an item
            prev = next((o for o in old if o["task"].strip().lower() == a["task"].strip().lower()), None)
            if prev:
                for k in ("done", "parked", "status", "ref_id"):
                    if prev.get(k) is not None:
                        a[k] = prev[k]
                if prev.get("due_user"):
                    a.update(due_user=True, due_date=prev.get("due_date"), due_time=prev.get("due_time"))
        deleted = (m.get("summary") or {}).get("deleted_actions") or []
        if deleted:  # nor does it bring back an item the user deleted
            data["deleted_actions"] = deleted
            data["action_items"] = [a for a in data.get("action_items") or []
                                    if a.get("ref_id") or not act_mod.was_deleted(a["task"], deleted)]
        act_mod.enrich(data, m, self.my_name())
        self.repo.update(mid, summary_json=json.dumps(data), summary_status="READY", summary_engine=engine,
                         summary_error=None)
        if data.get("title") and m["title"].startswith("Meeting · "):
            self.repo.update(mid, title=str(data["title"])[:80])
        self.notify("meeting_updated", {"id": mid, "status": m["status"], "summary_status": "READY"})
        self.touched(mid)
        if any(a.get("due_date") for a in data.get("action_items") or []):
            self.m.changed()  # its dated items join the calendar: PIP's board and the app's day lists refresh
        return data

    # ---- search index + Obsidian vault ------------------------------------------------------------------
    def touched(self, mid: str) -> None:
        """A meeting's transcript, speakers, title, notes or summary changed: refresh search and its vault note."""
        try:
            self.repo.reindex(mid)
        except Exception as e:
            errors.report(self.m.db, "meetings", "Search index update failed", str(e), e, meeting=mid)
        m = self.repo.get(mid)
        if m is not None and m["status"] == "READY" and m.get("summary_status") not in ("QUEUED", "SUMMARIZING"):
            self.enqueue_vectors(mid)
        self.sync_vault(mid)

    def sync_vault(self, mid: str, overview: bool = True) -> str | None:
        """Write the meeting into the Obsidian vault (if one is set). Waits while its summary is still coming, so
        the note is born with its final title. Never raises: the vault is a copy, not the source of truth."""
        vault = self.vault()
        if vault is None:
            return None
        m = self.repo.get(mid)
        if m is None or m["status"] != "READY" or m.get("summary_status") in ("QUEUED", "SUMMARIZING"):
            return None
        try:
            with self._vault_lock:
                rel, ticked = vault.write_meeting(m, self.repo.segments(mid), self.vocabulary(), self.links())
                updates: dict[str, Any] = {}
                if rel != m.get("vault_note"):
                    updates["vault_note"] = rel
                summary = m.get("summary")
                if summary and ticked:  # ticked in Obsidian -> done in PIP
                    updates["summary_json"] = json.dumps(summary)
                if updates:
                    self.repo.update(mid, **updates)
                if overview:
                    vault.write_overview(self.repo.all_with_summaries(), datetime.now(self.m.tz), self.links())
            return rel
        except Exception as e:
            errors.report(self.m.db, "meetings", "Writing the meeting to Obsidian failed", str(e), e, meeting=mid)
            return None

    def sync_vault_all(self) -> int:
        """Write every finished meeting (after the vault is chosen in Settings). Returns how many were written."""
        vault = self.vault()
        if vault is None:
            return 0
        n = sum(1 for m in self.repo.with_status("READY") if self.sync_vault(m["id"], overview=False))
        try:
            with self._vault_lock:
                vault.write_overview(self.repo.all_with_summaries(), datetime.now(self.m.tz), self.links())
        except Exception as e:
            errors.report(self.m.db, "meetings", "Writing the Obsidian index failed", str(e), e)
        return n

    # ---- questions + action items -----------------------------------------------------------------------
    def search(self, q: str, meeting_id: str | None = None, limit: int = 20,
               folder: str | None = None) -> list[dict[str, Any]]:
        return ask_mod.search(self.repo, q, limit, meeting_id, self.aliases(), self.folder_ids(folder))

    def mention_list(self, folder: str | None = None) -> dict[str, Any]:
        """What a question may @mention (ADR-067): people (speakers, most meetings first), meetings (newest first,
        each by title + date) and series (a title shared by several meetings). Archived meetings are left out, as
        questions leave them out; `folder`: only its meetings and the people in them."""
        ids = self.folder_ids(folder)
        pool = [m for m in self.repo.list() if not m.get("archived") and (ids is None or m["id"] in ids)]
        seen: dict[str, list[dict[str, Any]]] = {}
        for m in pool:
            seen.setdefault(" ".join(str(m.get("title") or "").split()), []).append(m)
        count = {n: sum(1 for m in pool if n in (m.get("speaker_names") or [])) for n in ask_mod.mention_people(pool)}
        return {
            "people": [{"name": n, "meetings": c} for n, c in count.items()],
            "meetings": [{"id": m["id"], "title": m["title"], "date": ask_mod._date_of(m),
                          "label": ask_mod.mention_label(m)} for m in pool],
            "series": [{"title": t, "meetings": len(ms), "last": ask_mod._date_of(ms[0])}
                       for t, ms in seen.items() if len(ms) > 1 and t],
        }

    def ai_busy(self) -> bool:
        """A local AI model is working right now (Parakeet/Whisper transcription, Ollama summary or question,
        voiceprints): speech uses the light voice meanwhile (speech/light.py)."""
        return self._busy_kind in ("transcribe", "summarize", "voiceprints") or self._asking > 0

    def ask(self, question: str, engine: str = "local", meeting_id: str | None = None,
            history: list[dict[str, str]] | None = None, scope: set[str] | None = None,
            folder: str | None = None) -> dict[str, Any]:
        """`folder`: only its meetings are searched, read and linked to (ADR-076)."""
        inside = self.folder_ids(folder)
        self._asking += 1
        try:
            return self._ask(question, engine, meeting_id, history, scope, inside)
        finally:
            self._asking -= 1

    def _find(self, scope: set[str] | None, inside: set[str] | None = None) -> dict[str, Any]:
        """retrieve()'s helpers: aliases, the cached links, and search by meaning when its model is there. `inside`
        (a folder's meetings): links are built from those alone, so "replaced later" never names another folder's."""
        links = self.links()
        if inside is not None:
            scope = inside if scope is None else scope & inside
            links = links_mod.build([m for mid, m in links.meetings.items() if mid in inside], self.vocabulary())
        vectors = None
        if self.vectors is not None and self.vectors.ready():
            if not self._vectors_backfilled:
                self.backfill_vectors()
            vectors = self.vectors.search
        return {"aliases": self.aliases(), "links": links, "vectors": vectors, "scope": scope, "me": self.my_name()}

    def _ask(self, question: str, engine: str = "local", meeting_id: str | None = None,
             history: list[dict[str, str]] | None = None, scope: set[str] | None = None,
             inside: set[str] | None = None) -> dict[str, Any]:
        """Every meeting is searched (ADR-053); `meeting_id` (connected apps) narrows it to one and `scope` (a topic,
        person or series from the graph, ADR-064) to a set. Local AI reads the passages that fit its context; Kimi
        reads the relevant meetings whole."""
        find = self._find(scope, inside)
        if engine == "kimi":
            if self.summarizer is None:
                raise RuntimeError("no AI configured")
            planner = self.summarizer()

            def llm(sys: str, user: str) -> str:
                return str(planner.chat_text(sys, user, "meeting_question"))
            out = ask_mod.ask_full(self.repo, llm, question, history, meeting_id, **find)
            out["engine"] = str(getattr(planner, "model", "kimi"))
            return out
        if self.local_ai is None:
            raise RuntimeError("local AI is not set up")
        local = self.local_ai

        def llm_local(sys: str, user: str, max_out: int = ask_mod.ANSWER_TOKENS) -> str:
            # one context size for every question: Ollama keeps the model (and the material's KV cache) loaded;
            # a detailed question only gets more room for the answer (ADR-070)
            return str(local.chat_text(sys, user, "meeting_question", max_out=max_out, num_ctx=ask_mod.ASK_CTX,
                                       steady=True))
        out = ask_mod.ask(self.repo, llm_local, question, history, meeting_id, **find)
        out["engine"] = local.engine
        return out

    def action_items(self, include_archived: bool = False) -> list[dict[str, Any]]:
        """Every action item of every meeting: undecided first, mine first, newest meeting first."""
        out = []
        for m in self.repo.all_with_summaries():
            if m.get("archived") and not include_archived:
                continue
            for i, a in enumerate((m.get("summary") or {}).get("action_items") or []):
                out.append({**a, "index": i, "meeting_id": m["id"], "meeting": m["title"],
                            "started_at": m["started_at"]})
        return sorted(out, key=lambda a: (bool(a.get("done")), a.get("status", "new") != "new", not a.get("mine")))

    def update_action(self, mid: str, index: int, **fields: Any) -> dict[str, Any]:
        """Edit one action item: task, owner, due_date/due_time (marks it as set by the user), status, done."""
        m = self.repo.get(mid)
        items = ((m or {}).get("summary") or {}).get("action_items") or []
        if m is None or not 0 <= index < len(items):
            raise KeyError(index)
        a = items[index]
        if "due_date" in fields or "due_time" in fields:
            a["due_user"] = True
        for k in ("task", "owner", "due_date", "due_time", "status", "done"):
            if k in fields:
                a[k] = fields[k]
        if "owner" in fields:
            a["mine"] = act_mod.is_mine(a.get("owner"), self.my_name())
        self.repo.update(mid, summary_json=json.dumps(m["summary"]))
        self.notify("meeting_updated", {"id": mid, "status": m["status"]})
        self.touched(mid)
        self.m.changed()  # the calendar shows dated items
        return a

    def delete_action(self, mid: str, index: int, task: str | None = None) -> None:
        """Remove an action item that isn't one. Items after it move up, so a caller that may hold an old list also
        passes the item's words: they decide, the index only breaks ties. An item that was made into something is
        kept (ValueError): what was made would lose its link to the meeting."""
        m = self.repo.get(mid)
        items = ((m or {}).get("summary") or {}).get("action_items") or []
        if m is None:
            raise KeyError(mid)
        if task is not None and not (0 <= index < len(items) and act_mod.same_task(items[index]["task"], task)):
            index = next((i for i, a in enumerate(items) if act_mod.same_task(a["task"], task)), -1)
        if not 0 <= index < len(items):
            raise KeyError(index)
        if items[index].get("ref_id") and items[index].get("status") in ("task", "reminder", "parked"):
            raise ValueError("this item was already made into something - delete that first")
        gone = items.pop(index)
        m["summary"].setdefault("deleted_actions", []).append(gone["task"])
        self.repo.update(mid, summary_json=json.dumps(m["summary"]))
        self.notify("meeting_updated", {"id": mid, "status": m["status"]})
        self.touched(mid)
        self.m.changed()  # the calendar and the plan show undecided items

    def convert_actions(self, mid: str, picks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Turn chosen action items into a task (on its date, else today), a reminder (date + time, 09:00 when no
        time was said) or a parked tangent. picks: {index, as: task|reminder|park, date?, time?}. Each item is
        converted once; returns what was made: index, as, id, title and when (date + time; a parked note has none)."""
        m = self.repo.get(mid)
        items = ((m or {}).get("summary") or {}).get("action_items") or []
        if m is None:
            raise KeyError(mid)
        tz = self.m.tz
        made = []
        for p in picks:
            i, kind = int(p["index"]), str(p["as"])
            if not 0 <= i < len(items) or items[i].get("status", "new") not in ("new", "dismissed"):
                continue
            a = items[i]
            day = str(p.get("date") or a.get("due_date") or datetime.now(tz).date().isoformat())
            hhmm = p.get("time") or a.get("due_time")
            note = f"From meeting '{m['title']}'" + (f" (owner: {a['owner']})" if a.get("owner") else "") + \
                (f" (due: {a['due']})" if a.get("due") else "")
            a["tags"] = act_mod.tags_for_item(a["task"], (m["summary"] or {}).get("topics") or [])
            if kind == "task":
                ref = self.m.tasks.create_task(short_title(a["task"], 120), steps_for(a["task"]), day, tz.key,
                                               start_hhmm=hhmm or None, source="meeting", source_ref=mid,
                                               if_then_cue=note)
                TagRepo(self.m.tasks.db).set_item("task", ref, a["tags"])
                self.refine_task(ref, a["task"])
            elif kind == "reminder":
                local = datetime.fromisoformat(f"{day}T{hhmm or '09:00'}").replace(tzinfo=tz)
                if not p.get("date") and not a.get("due_date") and local <= datetime.now(tz):
                    local += timedelta(days=1)  # no date given and 09:00 today has passed: the next 09:00
                    day = local.date().isoformat()
                ref = self.m.tasks.add_reminder(short_title(a["task"], 120), utc_iso(local), tz.key, note)
                TagRepo(self.m.tasks.db).set_item("reminder", ref, a["tags"])
            elif kind == "park":
                ref = self.m.tasks.park(short_title(a["task"], 64), f"{note}: {a['task']}")
                a["parked"] = True
            else:
                continue
            a.update(status={"park": "parked"}.get(kind, kind), ref_id=ref)
            if p.get("date"):
                a.update(due_date=day, due_user=True)
            made.append({"index": i, "as": kind, "id": ref, "title": short_title(a["task"], 120),
                         "date": None if kind == "park" else day,
                         "time": {"reminder": hhmm or "09:00", "task": hhmm or None}.get(kind)})
        if made:
            self.repo.update(mid, summary_json=json.dumps(m["summary"]))
            self.m.changed()
            self.notify("meeting_updated", {"id": mid, "status": m["status"]})
            self.touched(mid)
        return made

    def item_sources(self) -> dict[str, dict[str, str]]:
        """Item id -> the meeting it was made from: action items turned into tasks, reminders or parked notes
        (their ref_id), plus tasks stored with source "meeting" (ADR-071)."""
        out: dict[str, dict[str, str]] = {}
        titles: dict[str, str] = {}
        for m in self.repo.all_with_summaries():
            titles[m["id"]] = m.get("title") or "Meeting"
            for a in (m.get("summary") or {}).get("action_items") or []:
                ref, status = a.get("ref_id"), a.get("status", "new")
                if ref and status in ("task", "reminder", "parked"):
                    out[str(ref)] = {"meeting_id": m["id"], "title": titles[m["id"]], "kind": status}
        for r in self.m.tasks.db.query("SELECT id, source_ref FROM tasks WHERE source = 'meeting' AND source_ref IS NOT NULL"):
            mid = r["source_ref"]
            if mid in titles and r["id"] not in out:
                out[r["id"]] = {"meeting_id": mid, "title": titles[mid], "kind": "task"}
        return out

    def reopen_orphans(self, moved: dict[str, tuple[str, str]] | None = None) -> int:
        """An action item whose task, reminder or parked note was deleted is undecided again, so it can be made
        into something new (Meetings, the day summary). moved: old ref id -> (status, new ref id) when the thing
        became something else (a reminder dragged onto Parked). Done reminders/tasks still exist: kept as they are.
        Returns how many items changed."""
        moved = moved or {}
        t = self.m.tasks
        reminders = {r["id"] for r in t.reminders(include_done=True)}

        def gone(status: str, ref: str) -> bool:
            if status == "task":
                return t.get_task(ref) is None
            if status == "reminder":
                return ref not in reminders
            if status == "parked":
                p = t.get_parked(ref)
                return p is None or p.get("status") == "DISMISSED"
            return False

        n = 0
        for m in self.repo.all_with_summaries():
            items = (m.get("summary") or {}).get("action_items") or []
            hit = False
            for a in items:
                ref, status = a.get("ref_id"), a.get("status", "new")
                if not ref or status not in ("task", "reminder", "parked"):
                    continue
                if ref in moved:
                    a["status"], a["ref_id"] = moved[ref]
                    a["parked"] = a["status"] == "parked"
                elif gone(status, ref):
                    a.update(status="new", ref_id=None, parked=False)
                else:
                    continue
                hit = True
                n += 1
            if hit:
                self.repo.update(m["id"], summary_json=json.dumps(m["summary"]))
                self.notify("meeting_updated", {"id": m["id"], "status": m["status"]})
                self.touched(m["id"])
        if n:
            log.info("%d meeting action item(s) undecided again: what was made from them is gone", n)
            self.m.changed()  # dated undecided items show on the calendar again
        return n

    def link_made_items(self) -> int:
        """Tasks and reminders made from meetings know it: a task gets source "meeting" + the meeting's id (the app
        links it back), and both get the item's tags from the summary's topics when they have no tags yet. Runs at
        start (items made before this existed) and when a reminder became a task. Returns how many were linked."""
        tags = TagRepo(self.m.tasks.db)
        db = self.m.tasks.db
        n = 0
        for m in self.repo.all_with_summaries():
            summary = m.get("summary") or {}
            topics = summary.get("topics") or []
            changed = False
            for a in summary.get("action_items") or []:
                ref, status = a.get("ref_id"), a.get("status")
                if not ref or status not in ("task", "reminder"):
                    continue
                if not a.get("tags"):
                    a["tags"] = act_mod.tags_for_item(a.get("task") or "", topics)
                    changed = True
                if status == "task":
                    row = db.one("SELECT source, source_ref FROM tasks WHERE id=?", (ref,))
                    if row is None:
                        continue
                    if row["source_ref"] != m["id"]:
                        self.m.tasks.update_task(ref, source="meeting", source_ref=m["id"])
                        n += 1
                if a["tags"] and not tags.for_items(status, [ref]).get(ref):
                    tags.set_item(status, ref, a["tags"])
                    n += 1
            if changed:
                self.repo.update(m["id"], summary_json=json.dumps(summary))
        return n

    def reenrich_all(self) -> None:
        """"Your name" changed: recompute which action items are mine (dates the user set stay)."""
        for m in self.repo.all_with_summaries():
            if m.get("summary"):
                act_mod.enrich(m["summary"], m, self.my_name())
                self.repo.update(m["id"], summary_json=json.dumps(m["summary"]))
        self.m.changed()

    def clean_existing(self) -> dict[str, int]:
        """Apply filler/stutter clean-up and vocabulary spelling (including one-letter near-misses) to existing
        transcripts. First-time clean-ups keep the original in raw_text; already-cleaned lines only update text.
        Lines that were only "um" are removed."""
        vocab = self.vocabulary()
        changed = removed = 0
        for m in self.repo.all_with_summaries():
            n_changed, n_removed = self.repo.clean_segments(m["id"], lambda t: clean_text(t, vocab))
            if n_changed or n_removed:
                changed += n_changed
                removed += n_removed
                self.touched(m["id"])
        return {"lines_changed": changed, "lines_removed": removed}

    def archive(self, mid: str, archived: bool = True) -> None:
        """Archived meetings keep everything but leave search, questions, action lists and the calendar."""
        if self.repo.get(mid) is None:
            raise KeyError(mid)
        self.repo.update(mid, archived=int(archived), archived_at=utc_iso(datetime.now(UTC)) if archived else None)
        self.touched(mid)
        self.m.changed()
        self.notify("meeting_updated", {"id": mid, "status": "READY", "archived": archived})

    def mark_parked(self, mid: str, indexes: list[int]) -> None:
        m = self.repo.get(mid)
        if m is None or not m.get("summary"):
            return
        for i in indexes:
            m["summary"]["action_items"][i]["parked"] = True
        self.repo.update(mid, summary_json=json.dumps(m["summary"]))
        self.touched(mid)

    def export(self, mid: str, fmt: str) -> tuple[str, str, str]:
        if fmt not in FORMATS:
            raise ValueError(f"unknown format {fmt}")
        m = self.repo.get(mid)
        if m is None:
            raise KeyError(mid)
        if fmt == "ai":  # transcript + the prompt, for another AI agent to summarise
            name = filename(m, "md").removesuffix(".md") + "_for_AI.md"
            return handoff_md(m, self.repo.segments(mid), self.vocabulary()), FORMATS[fmt], name
        return render(m, self.repo.segments(mid), fmt, self.vocabulary()), FORMATS[fmt], filename(m, fmt)

    def delete(self, mid: str) -> bool:
        m = self.repo.get(mid)
        if m is None or any(r.mid == mid for r in self._rec.values()):
            return False
        self.repo.delete(mid)
        with self._lock:
            if mid in self._sq:
                self._sq.remove(mid)
        try:
            Path(m["audio_path"]).unlink(missing_ok=True)
            for side in side_files(Path(m["audio_path"])):  # a PC recording's separate tracks, the part cut off
                side.unlink(missing_ok=True)
        except OSError:
            log.warning("could not delete %s", m["audio_path"])
        vault = self.vault()
        if vault is not None:  # its note stays in the vault (it may hold the user's own notes); the index drops it
            try:
                with self._vault_lock:
                    vault.write_overview(self.repo.all_with_summaries(), datetime.now(self.m.tz), self.links())
            except Exception as e:
                errors.report(self.m.db, "meetings", "Writing the Obsidian index failed", str(e), e)
        self.notify("meeting_updated", {"id": mid, "status": "DELETED"})
        self.m.changed()  # its undecided dated items leave the calendar (PIP's board, the app's day lists)
        return True

    def status(self) -> dict[str, Any]:
        return {"stt": self.stt.status, "busy": self._busy, "busy_kind": self._busy_kind,
                "queued": max(0, self._q.qsize() - len(self._trims)),  # transcriptions waiting (a trim is quick)
                "summaries_queued": len(self._sq),
                "summary_progress": {k: {"part": v[0], "parts": v[1]} for k, v in self._sum_progress.items()},
                "recording": [{"id": r.mid, "recorded_s": round(r.bytes / (SR * 2), 1)} for r in self._rec.values()]}
