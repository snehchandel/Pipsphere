"""Spoken wake-up alarms: pre-render the ~30 s script with Piper, then at ring time play
  1. the device's own alarm chime, 2. the spoken script on PIP's speaker, 3. chimes for 1 minute,
stopping the moment the alarm is dismissed (on PIP or in the app).
Without a PIP board connected the same happens on this computer's speakers, and Pipsphere's window comes up so it can be
dismissed (ADR-081). While this computer records a meeting it is one chime and no window: the alarm must not talk over it."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from .. import errors
from ..daily import pc_audio
from ..device.voice_out import speak_on_device

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger("pip.alarm_audio")
CHIME_ALARM = 4
CHIME_PERIOD_S = 2.5
CHIME_FOR_S = 60.0
WAKE_PACE = 1.12  # slightly slower, softer delivery for wake-ups
RING_LEAD_S = 1.5  # let the device's own alarm chime finish before speaking
AFTER_SPEECH_S = 0.6
RATE = 16000


def pc_chime(gain: float) -> np.ndarray:
    """Three soft rising bells and silence, CHIME_PERIOD_S long."""
    t = np.arange(int(RATE * 1.4)) / RATE
    out = np.zeros(int(RATE * max(CHIME_PERIOD_S, 0.5)) + t.size, dtype=np.float64)
    for i, hz in enumerate((659.3, 830.6, 987.8)):
        bell = (np.sin(2 * np.pi * hz * t) + 0.3 * np.sin(4 * np.pi * hz * t)) * np.exp(-4 * t) * np.minimum(1, t / 0.008)
        at = int(RATE * 0.22 * i)
        out[at: at + bell.size] += bell
    out = out[: int(RATE * CHIME_PERIOD_S)] / max(1e-9, float(np.abs(out).max()))
    return (out * gain * 32767).astype(np.int16)


class AlarmAudio:
    def __init__(self, svc: Services, cache_dir: Path) -> None:
        self.svc = svc
        self.cache_dir = cache_dir

    def _script(self, a: dict[str, Any]) -> str:
        return str(a.get("tts_script") or f"It's {a['local_hhmm']}. {a['title']}. Time to get up.")

    def _path(self, a: dict[str, Any]) -> Path:
        key = hashlib.sha1(f"{a.get('voice')}|{self._script(a)}".encode()).hexdigest()[:10]
        return self.cache_dir / f"{a['id']}-{key}.pcm"

    def render(self, a: dict[str, Any]) -> Path | None:
        """Synthesize once at creation time (Piper runs ~4x faster than real time on this PC)."""
        if not self.svc.tts.enabled:
            return None
        p = self._path(a)
        if not p.exists():
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            pcm = self.svc.tts.synthesize_pcm(self._script(a), a.get("voice"), WAKE_PACE)
            p.write_bytes(pcm.astype("<i2").tobytes())
            log.info("rendered wake-up speech for %s (%.1f s)", a["id"], pcm.size / 16000)
        return p

    def load(self, a: dict[str, Any]) -> np.ndarray:
        p = self.render(a)
        if p is None:
            return np.zeros(0, dtype=np.int16)
        return np.frombuffer(p.read_bytes(), dtype="<i2")

    def _ringing(self, aid: str) -> bool:
        r = self.svc.manager.ringing
        return bool(r and r["id"] == aid)

    async def _ring_here(self, aid: str) -> None:
        """No board connected: ring on this computer."""
        ring = self.svc.manager.ringing
        if not ring or ring["id"] != aid:
            return

        def on() -> bool:  # this very ring: the same alarm rung again has its own sequence
            return self.svc.manager.ringing is ring

        async def play(pcm: np.ndarray) -> None:
            await asyncio.to_thread(pc_audio.play, pcm, RATE, on)

        if self.svc.pc_recorder.active:
            await play(pc_chime(0.3))
            return
        if self.svc.show_window and not ring.get("test"):
            self.svc.show_window()
        await play(pc_chime(0.3))
        a = self.svc.manager.alarms.get(aid)
        if a and a.get("audio_mode") == "TTS" and self.svc.tts.enabled and on():
            try:
                await play(await asyncio.to_thread(self.load, a))
            except Exception as e:  # the voice failed: the chimes below still wake you
                log.warning("spoken alarm failed, chiming instead: %s", e)
            await asyncio.sleep(AFTER_SPEECH_S)
        loop = asyncio.get_running_loop()
        end, gain = loop.time() + CHIME_FOR_S, 0.3
        while on() and loop.time() < end:
            gain = min(0.8, gain + 0.05)  # gently louder
            await play(pc_chime(gain))

    async def ring_sequence(self, aid: str) -> None:
        link = self.svc.link
        try:
            if not link.linked:
                await self._ring_here(aid)
                return
            await asyncio.sleep(RING_LEAD_S)  # the device plays its own alarm chime on ALARM_TRIGGER
            a = self.svc.manager.alarms.get(aid)
            if a and a.get("audio_mode") == "TTS" and self.svc.tts.enabled and link.linked and self._ringing(aid):
                pcm = await asyncio.to_thread(self.load, a)
                await speak_on_device(link, pcm, keep_going=lambda: self._ringing(aid))
                await asyncio.sleep(AFTER_SPEECH_S)
            loop = asyncio.get_running_loop()
            end = loop.time() + CHIME_FOR_S
            while self._ringing(aid) and link.linked and loop.time() < end:
                link.play_chime(CHIME_ALARM)
                await asyncio.sleep(CHIME_PERIOD_S)
        except Exception as e:  # never let audio problems block dismissal; log for diagnosis
            errors.report(self.svc.db, "alarm", "Alarm audio failed", str(e), e, alarm_id=aid)
