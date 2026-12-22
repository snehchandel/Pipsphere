"""Talks to Piper, which runs as a separate program (piper_launch.py, ADR-080): one line of text in, one WAV file out.

A process stays open per voice and pace (loading a voice takes a second or two) and closes after a few quiet minutes.
It also ends by itself when Pipsphere does: its stdin closes."""
from __future__ import annotations

import importlib.util
import logging
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from collections import OrderedDict
from pathlib import Path

import numpy as np

from .. import paths

log = logging.getLogger("pip.piper")
MAX_OPEN = 2  # the everyday voice and a slower wake-up one
IDLE_S = 300.0
TIMEOUT_S = 120.0


def one_line(text: str) -> str:
    """Piper speaks one line at a time. A line break that ended a thought becomes a full stop, so the pause stays."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return " ".join(ln if ln[-1] in ".!?:;," or i == len(lines) - 1 else ln + "." for i, ln in enumerate(lines))


class _Process:
    def __init__(self, engine: str, voice: Path, length_scale: float | None) -> None:
        self.out = Path(tempfile.mkdtemp(prefix="pip-voice-"))
        entry = [sys.executable] if paths.FROZEN else [sys.executable, str(Path(__file__).parents[2] / "pip_app.py")]
        cmd = [*entry, "--piper", engine, "--model", str(voice), "--output-dir", str(self.out)]
        if length_scale:
            cmd += ["--length-scale", str(length_scale)]
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,  # noqa: S603
                                     stderr=subprocess.PIPE, creationflags=flags)
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.last = ""
        self.used = time.monotonic()
        threading.Thread(target=self._read, name="pip-piper", daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stderr is not None
        for raw in self.proc.stderr:
            self.lines.put(raw.decode("utf-8", "replace").strip())
        self.lines.put(None)

    def speak(self, text: str) -> tuple[np.ndarray, int]:
        assert self.proc.stdin is not None
        self.proc.stdin.write((text + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        end = time.monotonic() + TIMEOUT_S
        while True:
            try:
                line = self.lines.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                raise RuntimeError("the voice took too long") from None
            if line is None:
                raise RuntimeError(f"the voice program stopped: {self.last}"[:200])
            if "Wrote " in line:
                break
            self.last = line or self.last
        self.used = time.monotonic()
        files = sorted(self.out.glob("*.wav"))
        try:
            with wave.open(str(files[-1]), "rb") as w:
                return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.int16), w.getframerate()
        finally:
            for f in files:
                f.unlink(missing_ok=True)

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(2)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()
            self.proc.wait(5)
        shutil.rmtree(self.out, ignore_errors=True)


class PiperEngine:
    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder  # where voice_pack.py unpacks Piper
        self._open: OrderedDict[tuple[str, float | None], _Process] = OrderedDict()
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None

    def where(self) -> str | None:
        """The engine's folder, "" for the development venv's own copy, None = not installed."""
        if self.folder and (self.folder / "piper" / "__main__.py").exists():
            return str(self.folder)
        return "" if not paths.FROZEN and importlib.util.find_spec("piper") is not None else None

    def synthesize(self, text: str, voice: Path, length_scale: float | None = None) -> tuple[np.ndarray, int]:
        text = one_line(text)
        if not re.search(r"\w", text):
            return np.zeros(0, dtype=np.int16), 16000
        where = self.where()
        if where is None:
            raise RuntimeError("the voice isn't installed")
        key = (str(voice), length_scale)
        with self._lock:
            p = self._open.pop(key, None)
            if p is not None and p.proc.poll() is not None:
                p.close()
                p = None
            if p is None:
                while len(self._open) >= MAX_OPEN:
                    self._open.popitem(last=False)[1].close()
                p = _Process(where, voice, length_scale)
            try:
                out = p.speak(text)
            except Exception:
                p.close()
                raise
            self._open[key] = p
            self._sweep_later()
            return out

    def _sweep_later(self) -> None:
        if self._timer is None:
            self._timer = threading.Timer(IDLE_S, self._sweep)
            self._timer.daemon = True
            self._timer.start()

    def _sweep(self) -> None:
        with self._lock:
            self._timer = None
            for k in [k for k, p in self._open.items() if time.monotonic() - p.used >= IDLE_S - 1]:
                self._open.pop(k).close()
            if self._open:
                self._sweep_later()

    def close(self) -> None:
        with self._lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            while self._open:
                self._open.popitem()[1].close()
