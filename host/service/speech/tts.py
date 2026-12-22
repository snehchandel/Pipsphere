"""Text-to-speech with Piper (offline neural TTS), an optional download that runs as its own program (voice_pack.py,
piper_engine.py, ADR-080). Without it PIP's alarms and reminders are chimes.

Voices are .onnx models (+ .onnx.json) in data/voices/ or a path set in Settings. A voice named "kokoro:<name>" is
spoken by Kokoro-82M instead (speech/kokoro.py, optional); if Kokoro is not set up, Piper's default voice speaks."""
from __future__ import annotations

import io
import logging
import threading
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .kokoro import KokoroVoice
from .piper_engine import PiperEngine

log = logging.getLogger("pip.tts")
DEVICE_RATE = 16000
NO_VOICE = "No voice yet. Add one in Settings > Voice & speech."


def find_voice(configured: str, voices_dir: Path) -> Path | None:
    if configured and Path(configured).exists():
        return Path(configured)
    found = sorted(voices_dir.glob("*.onnx")) if voices_dir.exists() else []
    return found[0] if found else None


def _lowpass(x: np.ndarray, cutoff: float, taps: int = 63) -> np.ndarray:
    """Windowed-sinc low-pass; cutoff as a fraction of the sample rate (0..0.5)."""
    n = np.arange(taps) - (taps - 1) / 2
    h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(taps)
    return np.convolve(x, h / h.sum(), mode="same")


def resample(pcm: np.ndarray, src_rate: int, dst_rate: int = DEVICE_RATE) -> np.ndarray:
    """Resample int16 mono audio (good enough for speech on a small speaker). Going down, everything above the new
    Nyquist frequency is filtered out first - Kokoro's 24 kHz audio otherwise folds 8-12 kHz hiss into the voice."""
    if src_rate == dst_rate or pcm.size == 0:
        return pcm.astype(np.int16)
    if dst_rate < src_rate:
        pcm = np.clip(_lowpass(pcm.astype(np.float32), 0.45 * dst_rate / src_rate), -32768, 32767)
    n_out = int(round(pcm.size * dst_rate / src_rate))
    x_old = np.linspace(0.0, 1.0, num=pcm.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
    return np.interp(x_new, x_old, pcm.astype(np.float32)).astype(np.int16)


class TextToSpeech:
    def __init__(self, voice_path: str = "", voices_dir: Path | None = None, default_voice: str = "",
                 engine: PiperEngine | None = None) -> None:
        self.voices_dir = voices_dir or Path("data/voices")
        self.voice_path = find_voice(voice_path, self.voices_dir)
        # PIP's voice for everything said without naming one ("kokoro:bf_emma"); "" = the Piper voice above
        self.default_voice = default_voice if default_voice.startswith("kokoro:") else ""
        # a local AI job runs (meeting transcription/summary, a question): Kokoro steps aside for Piper (light.py)
        self.ai_busy: Callable[[], bool] = lambda: False
        self.engine = engine or PiperEngine()
        self._lock = threading.Lock()
        self.error = ""
        self.kokoro = KokoroVoice(self.voices_dir / "kokoro")

    @property
    def installed(self) -> bool:
        return self.engine.where() is not None

    @property
    def enabled(self) -> bool:
        return self.installed and self.voice_path is not None

    @property
    def mode(self) -> str:
        return "PIPER" if self.enabled else "CHIME"

    @property
    def status(self) -> str:
        if not self.enabled:
            return "Chimes only (no voice added)"
        if self.error:
            return f"Piper error: {self.error}"
        if self.default_voice:
            name = self.default_voice.split(":", 1)[1]
            return f"Kokoro ({name}, CPU)" if self.kokoro.ready else f"Piper ({self._stem}) - Kokoro is not set up"
        return f"Piper ({self._stem})"

    @property
    def _stem(self) -> str:
        return self.voice_path.stem if self.voice_path else ""

    def set_voice(self, path: str) -> None:
        with self._lock:
            self.voice_path = find_voice(path, self.voices_dir)
            self.error = ""

    def voices(self) -> list[str]:
        return [p.stem for p in sorted(self.voices_dir.glob("*.onnx"))] if self.voices_dir.exists() else []

    def voice_file(self, name: str | None) -> Path | None:
        if name:
            p = self.voices_dir / f"{name}.onnx"
            if p.exists():
                return p
        return self.voice_path

    def _use_kokoro(self, voice: str) -> bool:
        if not self.kokoro.ready:
            return False
        if self.enabled and self.ai_busy():
            log.info("a local AI job runs: Piper speaks instead of Kokoro")
            return False
        return True

    def can_speak(self, voice: str | None = None) -> bool:
        if voice and voice.startswith("kokoro:") and self.kokoro.ready:
            return True
        return self.enabled

    def synthesize_native(self, text: str, voice: str | None = None, length_scale: float | None = None
                          ) -> tuple[np.ndarray, int]:
        """Mono int16 PCM at the engine's own rate (PC speakers play it as it is)."""
        if voice and voice.startswith("kokoro:"):
            if self._use_kokoro(voice):
                try:
                    return self.kokoro.synthesize(text, voice.split(":", 1)[1], 1.0 / (length_scale or 1.0))
                except Exception:  # noqa: S110 - logged in kokoro.py; Piper speaks instead
                    pass
            return self._piper(text, None, length_scale), DEVICE_RATE
        if not voice and self.default_voice:
            return self.synthesize_native(text, self.default_voice, length_scale)
        return self._piper(text, voice, length_scale), DEVICE_RATE

    def synthesize_pcm(self, text: str, voice: str | None = None, length_scale: float | None = None) -> np.ndarray:
        """Mono int16 PCM at 16 kHz, ready for the device speaker. `voice` = a voice name in data/voices (or
        "kokoro:<name>"; none = PIP's voice from Settings); length_scale > 1 speaks slower (calm wake-up messages)."""
        voice = voice or self.default_voice or None
        if voice and voice.startswith("kokoro:"):
            pcm, rate = self.synthesize_native(text, voice, length_scale)
            return resample(pcm, rate)
        return self._piper(text, voice, length_scale)

    def _piper(self, text: str, voice: str | None, length_scale: float | None) -> np.ndarray:
        if not self.enabled:
            raise RuntimeError(NO_VOICE)
        with self._lock:
            path = self.voice_file(voice)
            assert path is not None
            try:
                pcm, rate = self.engine.synthesize(text, path, length_scale)
                self.error = ""
            except Exception as e:  # the voice file or the voice program failed
                self.error = str(e)[:120]
                log.warning("piper synthesis failed: %s", e)
                raise
        return resample(pcm, rate)

    def synthesize_wav(self, text: str, voice: str | None = None, length_scale: float | None = None) -> bytes:
        pcm = self.synthesize_pcm(text, voice, length_scale)
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(DEVICE_RATE)
            w.writeframes(pcm.tobytes())
        return out.getvalue()
