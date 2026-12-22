"""Record a meeting on this PC (ADR-043): any microphone Windows knows (built-in, USB, a headset, a conference
speakerphone) and, on its own track, the PC's own sound (WASAPI loopback: the other side of a Teams/Zoom/Meet
call).

How:
- one thread per source reads 20 ms blocks at 16 kHz mono (`soundcard`, WASAPI shared mode converts the rate);
- a mixer thread runs on the wall clock (loopback hands out silence faster than real time when nothing plays, so
  the sample count can't be the clock): every 100 ms it takes what is due from each source, padding a late one
  with silence and dropping the oldest audio of one that ran ahead;
- the mix (mic + PC sound, scaled down only if it would clip) goes into the meeting's normal WAV, so storage,
  crash recovery, transcription and summaries are the same as for PIP's own recordings;
- both tracks also go side by side into `<meeting>.tracks.raw` (int16 stereo: mic, PC sound), so speaker detection
  can keep the people in the room and the people on the call apart (meetings/service.py `_assign_speakers`).

Pause drops the audio (the recording is shorter, not silent). A source that disappears (unplugged headset) is
reopened every 2 s - first the same device, then the Windows default.

macOS: CoreAudio has no loopback in `soundcard`. When a virtual loopback device is installed (BlackHole, Rogue
Amoeba's Loopback, Soundflower, Background Music - `MAC_LOOPBACK_WORDS`), it is the PC-sound track: the user sends
the Mac's output to it (a Multi-Output Device with the speakers + BlackHole) and PIP records it beside the microphone
(ADR-060). Without one, microphones only."""
from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger("pip.capture")
SR = 16000
BLOCK = 320               # 20 ms
TICK_S = 0.1
LAG_S = 0.3               # the mixer stays this far behind real time so late blocks still make it
MAX_AHEAD_S = 0.6         # a source this far ahead (loopback silence) loses its oldest audio
SILENT_RMS = 0.0008       # below this the microphone counts as silent
SILENT_WARN_S = 12.0
STREAM_BASE = 1_000_000   # stream ids for MeetingService (PIP's own are u16)
BT_WORDS = ("hands-free", "handsfree", "headset", "bluetooth", "airpods", "buds", "bt ")
PC_SOUND_SUPPORTED = sys.platform != "darwin"  # soundcard's loopback: WASAPI (Windows), PulseAudio monitors (Linux)
MAC_LOOPBACK_WORDS = ("blackhole", "loopback audio", "soundflower", "background music", "pip sound")


def _sc() -> Any:
    import soundcard

    return soundcard


def mac_loopback(sc: Any) -> Any | None:
    """macOS: an installed virtual loopback input (BlackHole & co.) to record the Mac's own sound from, else None.
    Always None on other systems (they have real loopback)."""
    if sys.platform != "darwin":
        return None
    try:
        return next((m for m in sc.all_microphones() if any(w in m.name.lower() for w in MAC_LOOPBACK_WORDS)), None)
    except Exception as e:  # CoreAudio hiccup: as if there were none
        log.warning("looking for a loopback device failed: %s", e)
        return None


def pc_sound_available() -> bool:
    """Can a recording on this PC take the PC's own sound as its second track?"""
    if PC_SOUND_SUPPORTED:
        return True
    if sys.platform != "darwin":
        return False
    try:
        return mac_loopback(_sc()) is not None
    except Exception:  # soundcard missing
        return False


def looks_bluetooth(name: str) -> bool:
    n = name.lower()
    return any(w in n for w in BT_WORDS)


def list_sources() -> dict[str, Any]:
    """Microphones and the PC's sound, for the app's picker. Never raises (no audio stack = empty lists)."""
    try:
        sc = _sc()
        default = sc.default_microphone()
        mics = [{"id": m.id, "name": m.name, "default": m.id == default.id, "bluetooth": looks_bluetooth(m.name)}
                for m in sc.all_microphones()]
        spk = sc.default_speaker()
        loop = None if PC_SOUND_SUPPORTED else mac_loopback(sc)
        return {"microphones": mics, "pc_sound": {"available": PC_SOUND_SUPPORTED or loop is not None,
                                                  "name": loop.name if loop is not None else spk.name,
                                                  "bluetooth": looks_bluetooth(spk.name)}}
    except Exception as e:  # no sound card, COM failure, missing package
        log.warning("listing audio devices failed: %s", e)
        return {"microphones": [], "pc_sound": {"available": False, "name": "", "bluetooth": False}, "error": str(e)}


def choose_mic(pref: str, pip_ok: bool, mics: list[dict[str, Any]]) -> dict[str, Any]:
    """The app's microphone (prefs `default_mic`: "pip", a microphone id, or "" = the system default): PIP while it
    is the default and can record, else the chosen microphone if it is still there, else the system default, else
    the first one. {"kind": "pip"} | {"kind": "pc", "id", "name"} | {"kind": "none"}."""
    if pref == "pip" and pip_ok:
        return {"kind": "pip", "name": "PIP"}
    pick = (next((m for m in mics if pref and m["id"] == pref), None) or next((m for m in mics if m.get("default")), None)
            or (mics[0] if mics else None))
    return {"kind": "pc", "id": pick["id"], "name": pick["name"]} if pick else {"kind": "none", "name": ""}


class _Source:
    """One capture thread. `buf` holds float32 samples not yet mixed."""

    def __init__(self, kind: str, device_id: str | None) -> None:
        self.kind = kind            # "mic" | "pc"
        self.device_id = device_id
        self.name = ""
        self.buf = np.zeros(0, dtype=np.float32)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.error = ""
        self.level = 0.0
        self.thread = threading.Thread(target=self._run, name=f"pip-capture-{kind}", daemon=True)

    def _open(self) -> Any:
        sc = _sc()
        if self.kind == "pc":
            if not PC_SOUND_SUPPORTED:  # macOS: the virtual loopback device, when there is one
                loop = mac_loopback(sc)
                if loop is None:
                    raise RuntimeError("no loopback device (install BlackHole to record this Mac's sound)")
                return loop
            spk = sc.default_speaker()
            return sc.get_microphone(spk.id, include_loopback=True)
        if self.device_id:
            try:
                return sc.get_microphone(self.device_id)
            except Exception:  # the chosen one is gone: fall back to the Windows default
                log.warning("microphone %s not found, using the default", self.device_id)
        return sc.default_microphone()

    def _run(self) -> None:
        while not self.stop.is_set():
            try:
                dev = self._open()
                self.name, self.error = dev.name, ""
                with dev.recorder(samplerate=SR, channels=1, blocksize=BLOCK) as rec:
                    while not self.stop.is_set():
                        d = rec.record(numframes=BLOCK)
                        x = np.ascontiguousarray(d[:, 0] if d.ndim == 2 else d, dtype=np.float32)
                        with self.lock:
                            self.buf = np.concatenate((self.buf, x))
            except Exception as e:  # unplugged, device in use, driver hiccup: try again shortly
                self.error = str(e)[:160] or type(e).__name__
                log.warning("%s capture stopped (%s), retrying", self.kind, self.error)
                self.stop.wait(2.0)

    def take(self, n: int) -> np.ndarray:
        with self.lock:
            ahead = len(self.buf) - n
            if ahead > MAX_AHEAD_S * SR:  # ran ahead (silent loopback): keep only the newest audio
                self.buf = self.buf[ahead - int(LAG_S * SR):]
            out, self.buf = self.buf[:n], self.buf[n:]
        if len(out) < n:
            out = np.concatenate((out, np.zeros(n - len(out), dtype=np.float32)))
        return out


class PcRecorder:
    """At most one PC recording at a time."""

    def __init__(self, meetings: Any, notify: Callable[[str, dict[str, Any]], None]) -> None:
        self.meetings = meetings
        self.notify = notify
        self._lock = threading.Lock()
        self._sources: list[_Source] = []
        self._mixer: threading.Thread | None = None
        self._stop = threading.Event()
        self._sid = STREAM_BASE
        self.mid: str | None = None
        self.paused = False
        self.started = 0.0
        self.recorded = 0       # samples written (pauses excluded)
        self._silent_s = 0.0
        self._warning = ""
        self._tracks: Any = None
        self._mic_name = ""
        self._sink: Any = meetings  # where the audio goes: the meetings, or the note recorder for a voice note
        self.kind = "meeting"

    @property
    def active(self) -> bool:
        return self.mid is not None

    def start(self, mic: str | None = None, system_audio: bool = True, title: str = "", sink: Any = None) -> str:
        """Record a meeting, or with `sink` (the note recorder: start/data/end like the meetings) a voice note -
        the microphone only."""
        system_audio = system_audio and sink is None and pc_sound_available()
        with self._lock:
            if self.mid is not None:
                raise RuntimeError("a recording is already running on this computer")
            self._sid += 1
            self._stop.clear()
            self._sink, self.kind = (sink, "note") if sink is not None else (self.meetings, "meeting")
            self._sources = [_Source("mic", mic)] + ([_Source("pc", None)] if system_audio else [])
            mid = self._sink.start(self._sid, source="PC", title=title)
            self.mid, self.paused, self.recorded, self._silent_s, self._warning = mid, False, 0, 0.0, ""
            tracks = Path(self.meetings.dir) / f"{mid}.tracks.raw"
            self._tracks = open(tracks, "wb") if system_audio else None  # noqa: SIM115 - closed in stop()
            for s in self._sources:
                s.thread.start()
            self.started = time.monotonic()
            self._mixer = threading.Thread(target=self._mix, name="pip-capture-mix", daemon=True)
            self._mixer.start()
        log.info("PC recording %s started (mic %s, PC sound %s)", mid, mic or "default", system_audio)
        self.notify("recording_updated", self.status())
        return mid

    def _mix(self) -> None:
        t0 = time.monotonic()
        done = 0
        told = 0.0
        while not self._stop.is_set():
            time.sleep(TICK_S)
            due = int((time.monotonic() - t0 - LAG_S) * SR) - done
            if due < BLOCK:
                continue
            done += due
            parts = [s.take(due) for s in self._sources]
            for s, x in zip(self._sources, parts, strict=True):
                s.level = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
            mic = parts[0]
            pc = parts[1] if len(parts) > 1 else None
            self._watch_mic(mic, due)
            if self.paused:
                continue
            mix = mic + pc if pc is not None else mic
            peak = float(np.max(np.abs(mix))) if len(mix) else 0.0
            if peak > 1.0:
                mix = mix / peak
            pcm = (np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes()
            self._sink.data(self._sid, pcm)
            if self._tracks is not None and pc is not None:
                st = np.empty(due * 2, dtype="<i2")
                st[0::2] = (np.clip(mic, -1, 1) * 32767).astype("<i2")
                st[1::2] = (np.clip(pc, -1, 1) * 32767).astype("<i2")
                self._tracks.write(st.tobytes())
            self.recorded += due
            if time.monotonic() - told >= 0.25:  # elapsed time and levels for the app, 4 times a second
                told = time.monotonic()
                self.notify("recording_updated", self.status())

    def _watch_mic(self, mic: np.ndarray, n: int) -> None:
        src = self._sources[0]
        if src.error:
            self._warning = f"The microphone stopped ({src.error}). Pipsphere keeps trying to reopen it."
            return
        quiet = float(np.sqrt(np.mean(mic * mic))) < SILENT_RMS if len(mic) else True
        self._silent_s = self._silent_s + n / SR if quiet else 0.0
        if self._silent_s >= SILENT_WARN_S:
            self._warning = (f"No sound from '{src.name}' for {int(self._silent_s)} s. Check it isn't muted, or pick "
                             "another microphone.")
        elif not quiet:
            self._warning = ""

    def pause(self, paused: bool = True) -> dict[str, Any]:
        if self.mid is None:
            raise RuntimeError("nothing is recording on this computer")
        self.paused = paused
        self.notify("recording_updated", self.status())
        return self.status()

    def stop(self) -> str | None:
        with self._lock:
            mid = self.mid
            if mid is None:
                return None
            self._stop.set()
            if self._mixer:
                self._mixer.join(timeout=2)
            for s in self._sources:
                s.stop.set()
            for s in self._sources:
                s.thread.join(timeout=2)
            if self._tracks is not None:
                self._tracks.close()
                self._tracks = None
            self.mid = None
            self._sources = []
        self._sink.end(self._sid)
        log.info("PC recording %s stopped after %.0f s", mid, self.recorded / SR)
        self.notify("recording_updated", self.status())
        return mid

    def status(self) -> dict[str, Any]:
        if self.mid is None:
            return {"active": False}
        srcs = {s.kind: s for s in self._sources}
        mic, pc = srcs.get("mic"), srcs.get("pc")
        return {"active": True, "kind": self.kind, "meeting_id": self.mid, "paused": self.paused,
                "seconds": round(self.recorded / SR, 1),
                "mic": {"name": mic.name if mic else "", "level": round(mic.level, 4) if mic else 0.0,
                        "bluetooth": looks_bluetooth(mic.name) if mic else False, "error": mic.error if mic else ""},
                "pc_sound": {"on": pc is not None, "level": round(pc.level, 4) if pc else 0.0,
                             "error": pc.error if pc else ""},
                "warning": self._warning}


def channel_of(tracks: Path, start_s: float, end_s: float) -> str | None:
    """"room" (the microphone is louder) or "call" (the PC's sound is louder) for one stretch of a recording made
    with both tracks, or None without a tracks file. The call side must be clearly louder: with speakers instead of
    headphones the microphone also hears the call, only quieter."""
    if not tracks.exists():
        return None
    a, b = max(0, int(start_s * SR)), int(end_s * SR)
    raw = np.fromfile(tracks, dtype="<i2", count=max(0, b - a) * 2, offset=4 * a)
    if len(raw) < 2:
        return None
    st = raw.reshape(-1, 2).astype(np.float32) / 32768
    mic, pc = np.sqrt(np.mean(st[:, 0] ** 2)), np.sqrt(np.mean(st[:, 1] ** 2))
    return "call" if pc > mic * 1.2 else "room"


def level_check(mic: str | None = None, seconds: float = 1.5) -> dict[str, Any]:
    """Listen to a microphone for a moment (nothing is stored): its name and loudness, so the app can show whether
    the right one is live before a meeting starts."""
    sc = _sc()
    dev = None
    if mic:
        try:
            dev = sc.get_microphone(mic)
        except Exception:
            dev = None
    dev = dev or sc.default_microphone()
    with dev.recorder(samplerate=SR, channels=1, blocksize=BLOCK) as rec:
        x = rec.record(numframes=int(SR * max(0.3, min(seconds, 5.0))))
    x = x[:, 0] if x.ndim == 2 else x
    rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    verdict = "silent" if rms < SILENT_RMS else "quiet" if rms < 0.01 else "good"
    return {"name": dev.name, "rms": round(rms, 5), "peak": round(peak, 4), "verdict": verdict,
            "bluetooth": looks_bluetooth(dev.name)}
