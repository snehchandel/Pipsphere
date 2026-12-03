"""Kokoro-82M (Apache-2.0): a second offline voice engine, clearly more natural than Piper, still small enough for
this PC's CPU (the GPU when onnxruntime-gpu offers CUDA). Used for the spoken day summary (daily/) and any voice
named "kokoro:<voice>".

Optional: needs the `kokoro-onnx` package (install it with --no-deps: its CPU "onnxruntime" would replace the GPU build
that Parakeet uses) and two files in <voices>/kokoro/ - the int8 model (~88 MB) and the voice pack (~27 MB). Settings ->
Voice downloads them on request from the kokoro-onnx project's GitHub release. If anything is missing, PIP keeps
speaking with Piper."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from ..webclient import download_client

log = logging.getLogger("pip.kokoro")
RATE = 24000
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL = "kokoro-v1.0.int8.onnx"
VOICES = "voices-v1.0.bin"
MIN_SIZE = {MODEL: 50_000_000, VOICES: 20_000_000}  # a cut-off download is never used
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
                "size_mb": 115, "loaded": self._tts is not None}

    def _load(self) -> Any:
        if self._tts is None:
            import onnxruntime as ort
            from kokoro_onnx import Kokoro

            providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider")
                         if p in ort.get_available_providers()]
            try:
                sess = ort.InferenceSession(str(self.folder / MODEL), providers=providers)
            except Exception as e:  # CUDA libraries missing: the CPU is fast enough for 82M parameters
                log.info("kokoro on CUDA failed (%s); using the CPU", e)
                sess = ort.InferenceSession(str(self.folder / MODEL), providers=["CPUExecutionProvider"])
            self._tts = Kokoro.from_session(sess, str(self.folder / VOICES))
        return self._tts

    def synthesize(self, text: str, voice: str = DEFAULT_VOICE, speed: float = 1.0) -> tuple[np.ndarray, int]:
        """Mono int16 PCM at Kokoro's own 24 kHz."""
        if not self.ready:
            raise RuntimeError("Kokoro is not set up")
        with self._lock:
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
