"""Kokoro-82M (Apache-2.0): a second offline voice engine, clearly more natural than Piper. Used for the spoken day
summary (daily/), PIP's own voice when Settings picks one, and any voice named "kokoro:<voice>".

Optional, not the recommended voice: on the CPU it still slows Ollama's text generation while it speaks
(speech/light.py has the measurements), so Piper is recommended and Kokoro steps aside for Piper while a local AI job
runs. Runs on the CPU only (2 threads, lowest priority): the GPU's 8 GB belong to meeting speech (Parakeet) and the
local summary model (Ollama), and a CUDA session held 0.7-1.2 GB. The full-precision model is the fast one on the
CPU (~2x real time on 2 threads; the int8 model was slower than real time - its quantized convolutions are slow in
onnxruntime). The model is dropped from RAM after IDLE_UNLOAD_S without speech and reloads in about a second.

Optional: needs the `kokoro-onnx` package (install it with --no-deps: its CPU "onnxruntime" would replace the GPU build
that Parakeet uses; then espeakng-loader + phonemizer) and two files in <voices>/kokoro/ - the model (~325 MB) and the
voice pack (~28 MB). Settings -> Voice downloads them on request from the kokoro-onnx project's GitHub release. If
anything is missing, PIP keeps speaking with Piper."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from ..webclient import download_client
from .light import low_priority, session_options

log = logging.getLogger("pip.kokoro")
RATE = 24000
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL = "kokoro-v1.0.onnx"
VOICES = "voices-v1.0.bin"
MIN_SIZE = {MODEL: 300_000_000, VOICES: 20_000_000}  # a cut-off download is never used
IDLE_UNLOAD_S = 600.0
# English voices worth offering (the pack has more languages); best first
ENGLISH = ["af_heart", "af_bella", "af_nicole", "bf_emma", "bf_isabella", "am_michael", "am_fenrir",
           "bm_george", "bm_fable"]
DEFAULT_VOICE = "af_heart"


class KokoroVoice:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._tts: Any = None
        self._lock = threading.Lock()
        self.error = ""
        self.downloading = False
        self.progress = 0.0
        self._idle: threading.Timer | None = None
        try:
            import kokoro_onnx  # noqa: F401
            self.installed = True
        except ImportError:
            self.installed = False

    @property
    def files_ok(self) -> bool:
        return all((self.folder / f).exists() and (self.folder / f).stat().st_size >= n for f, n in MIN_SIZE.items())

    @property
    def ready(self) -> bool:
        return self.installed and self.files_ok

    def status(self) -> dict[str, Any]:
        return {"installed": self.installed, "files": self.files_ok, "ready": self.ready, "error": self.error,
                "downloading": self.downloading, "progress": round(self.progress, 3),
                "voices": ENGLISH, "default": DEFAULT_VOICE,
                "size_mb": 355, "loaded": self._tts is not None}

    def _load(self) -> Any:
        if self._tts is None:
            import onnxruntime as ort
            from kokoro_onnx import Kokoro

            sess = ort.InferenceSession(str(self.folder / MODEL), session_options(),
                                       providers=["CPUExecutionProvider"])  # no VRAM
            self._tts = Kokoro.from_session(sess, str(self.folder / VOICES))
            log.info("kokoro loaded (CPU)")
        return self._tts

    def unload(self) -> None:
        with self._lock:
            if self._tts is not None:
                self._tts = None
                log.info("kokoro unloaded after %d s without speech", IDLE_UNLOAD_S)

    def _touch(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
        self._idle = threading.Timer(IDLE_UNLOAD_S, self.unload)
        self._idle.daemon = True
        self._idle.start()

    def synthesize(self, text: str, voice: str = DEFAULT_VOICE, speed: float = 1.0) -> tuple[np.ndarray, int]:
        """Mono int16 PCM at Kokoro's own 24 kHz."""
        if not self.ready:
            raise RuntimeError("Kokoro is not set up")
        with self._lock, low_priority():
            try:
                tts = self._load()
                lang = "en-gb" if voice.startswith("b") else "en-us"
                samples, rate = tts.create(text, voice=voice if voice in ENGLISH else DEFAULT_VOICE, speed=speed,
                                           lang=lang)
            except Exception as e:
                self.error = str(e)[:160]
                log.warning("kokoro synthesis failed: %s", e)
                raise
        self.error = ""
        self._touch()
        pcm = np.clip(np.asarray(samples, dtype=np.float32) * 32767.0, -32768, 32767).astype(np.int16)
        return pcm, int(rate)

    def download(self, on_done: Callable[[str], None] | None = None) -> bool:
        """Fetch the two model files in the background (False if a download already runs)."""
        if self.downloading:
            return False
        self.downloading, self.progress, self.error = True, 0.0, ""

        def run() -> None:
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                total = sum(MIN_SIZE.values()) * 1.5
                got = 0
                with download_client() as client:
                    for name in (VOICES, MODEL):
                        part = self.folder / (name + ".part")
                        with client.stream("GET", RELEASE + name) as r, part.open("wb") as f:
                            r.raise_for_status()
                            for chunk in r.iter_bytes(1 << 20):
                                f.write(chunk)
                                got += len(chunk)
                                self.progress = min(0.99, got / total)
                        if part.stat().st_size < MIN_SIZE[name]:
                            part.unlink(missing_ok=True)
                            raise RuntimeError(f"{name} download was cut short")
                        part.replace(self.folder / name)
                self.progress = 1.0
                log.info("kokoro model files downloaded")
            except Exception as e:
                self.error = str(e)[:160]
                log.warning("kokoro download failed: %s", e)
            finally:
                self.downloading = False
                if on_done:
                    on_done(self.error)

        threading.Thread(target=run, daemon=True, name="pip-kokoro-dl").start()
        return True
