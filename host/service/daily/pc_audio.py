"""Speak through this PC's speakers and hear one short spoken answer from its microphone (soundcard, WASAPI).

Used when the day summary is read on the PC: question -> the default speaker; answer -> the default microphone,
which stops listening 1.2 s after the speech ends (simple energy gate: the noise floor is measured first, so a fan
or a quiet room both work), after 8 s with no speech, or after 12 s in all."""
from __future__ import annotations

import logging
from collections.abc import Callable

import numpy as np

log = logging.getLogger("pip.pc_audio")
SR = 16000
BLOCK = 320  # 20 ms


def play(pcm: np.ndarray, rate: int, keep_going: Callable[[], bool]) -> bool:
    """Blocking. Returns False if stopped part-way (or no speaker)."""
    import soundcard

    data = pcm.astype(np.float32) / 32768.0
    step = rate // 4
    try:
        with soundcard.default_speaker().player(samplerate=rate, channels=1) as p:
            for off in range(0, data.size, step):
                if not keep_going():
                    return False
                p.play(data[off: off + step])
    except Exception as e:
        log.warning("PC playback failed: %s", e)
        raise
    return True


def listen(keep_going: Callable[[], bool], max_s: float = 12.0, no_speech_s: float = 8.0, tail_s: float = 1.2,
           level: Callable[[float], None] | None = None) -> bytes:
    """Record one answer; returns PCM16 mono 16 kHz bytes (empty if nothing was said)."""
    import soundcard

    out: list[np.ndarray] = []
    floor, spoke, quiet, n = [], False, 0.0, 0
    with soundcard.default_microphone().recorder(samplerate=SR, channels=1, blocksize=BLOCK) as rec:
        while True:
            if not keep_going():
                return b""
            block = rec.record(numframes=BLOCK).reshape(-1)
            n += 1
            secs = n * BLOCK / SR
            rms = float(np.sqrt(np.mean(block * block))) if block.size else 0.0
            if level:
                level(rms)
            if n <= 15:  # the first 0.3 s: how loud is the room?
                floor.append(rms)
                continue
            gate = max(0.006, 3.0 * float(np.median(floor)))
            if rms > gate:
                spoke, quiet = True, 0.0
            elif spoke:
                quiet += BLOCK / SR
            if spoke:
                out.append(block)
            if (spoke and quiet >= tail_s) or secs >= max_s or (not spoke and secs >= no_speech_s):
                break
    if not out:
        return b""
    audio = np.concatenate(out)
    return (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
