"""Stream Piper speech to the PIP speaker as AUDIO_START_OUT / AUDIO_DATA_OUT / AUDIO_END_OUT frames.

The device buffers ~1 s (32 KB), so frames are paced at real time with a 0.5 s lead.

PIP has ONE playback buffer: a second stream sent while one plays interleaves the two sentences' chunks (and its
AUDIO_START_OUT resets the buffer mid-word), which plays as crackling static - e.g. several reminders due at 9:00.
So every stream to a link waits its turn (`speech_turn`)."""
from __future__ import annotations

import asyncio
import struct
import weakref
from collections.abc import Callable
from typing import TYPE_CHECKING

import numpy as np

from ..protocol import FrameType

if TYPE_CHECKING:
    from .link import DeviceLink

CHUNK_SAMPLES = 320          # 20 ms at 16 kHz, 640 bytes
LEAD_CHUNKS = 25             # 0.5 s pre-fill
_stream_id = 0
_turns: weakref.WeakKeyDictionary[DeviceLink, tuple[asyncio.AbstractEventLoop, asyncio.Lock]] =     weakref.WeakKeyDictionary()


def speech_turn(link: DeviceLink) -> asyncio.Lock:
    """The lock that keeps PIP's speaker to one stream at a time (one per link and event loop)."""
    loop = asyncio.get_running_loop()
    held = _turns.get(link)
    if held is None or held[0] is not loop:
        held = (loop, asyncio.Lock())
        _turns[link] = held
    return held[1]


async def speak_on_device(link: DeviceLink, pcm: np.ndarray, keep_going: Callable[[], bool] | None = None,
                          *, hold_turn: bool = True) -> bool:
    """Stream pcm to the speaker, after any stream already playing. keep_going() is polled per chunk; when it
    turns False the stream ends with the abort flag set, so the device drops whatever it still has buffered (e.g.
    alarm dismissed). hold_turn=False when the caller already holds speech_turn(link)."""
    if not hold_turn:
        return await _stream(link, pcm, keep_going)
    async with speech_turn(link):
        if keep_going is not None and not keep_going():  # e.g. the alarm was dismissed while waiting
            return False
        return await _stream(link, pcm, keep_going)


async def _stream(link: DeviceLink, pcm: np.ndarray, keep_going: Callable[[], bool] | None) -> bool:
    global _stream_id
    if not link.linked or pcm.size == 0:
        return False
    _stream_id = (_stream_id + 1) & 0xFFFFFFFF
    sid = _stream_id
    total = int(pcm.size) * 2
    if not link.send(FrameType.AUDIO_START_OUT, struct.pack("<IHBBI", sid, 16000, 1, 16, total), ack=True):
        return False
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    data = pcm.astype("<i2").tobytes()
    for i, off in enumerate(range(0, len(data), CHUNK_SAMPLES * 2)):
        due = t0 + max(0, i - LEAD_CHUNKS) * 0.02
        delay = due - loop.time()
        if delay > 0:
            await asyncio.sleep(delay)
        if keep_going is not None and not keep_going():
            link.send(FrameType.AUDIO_END_OUT, struct.pack("<IBBBB", sid, 1, 0, 0, 0), ack=True)  # 1 = abort
            return False
        if not link.send(FrameType.AUDIO_DATA_OUT, struct.pack("<IH", sid, i & 0xFFFF) + data[off: off + CHUNK_SAMPLES * 2]):
            return False
    link.send(FrameType.AUDIO_END_OUT, struct.pack("<IBBBB", sid, 0, 0, 0, 0), ack=True)
    return True
