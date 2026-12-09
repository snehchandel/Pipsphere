"""PIP's speaker plays one stream at a time: overlapping speech (several reminders due at 9:00) must queue, never
interleave - interleaved chunks and a mid-stream AUDIO_START_OUT played as crackling static."""
from __future__ import annotations

import asyncio
import struct
from typing import Any

import numpy as np
from service.device import voice_out
from service.protocol import FrameType


class RecordingLink:
    linked = True

    def __init__(self) -> None:
        self.frames: list[tuple[FrameType, int]] = []  # (type, stream id)

    def send(self, ftype: FrameType, payload: bytes, ack: bool = False) -> bool:
        self.frames.append((ftype, struct.unpack_from("<I", payload)[0]))
        return True


async def test_overlapping_speech_plays_one_stream_after_another(monkeypatch: Any) -> None:
    monkeypatch.setattr(voice_out, "LEAD_CHUNKS", 2)
    link = RecordingLink()
    pcm = np.ones(320 * 6, dtype=np.int16)  # 6 chunks, so unserialised streams would interleave
    results = await asyncio.gather(*(voice_out.speak_on_device(link, pcm) for _ in range(3)))  # type: ignore[arg-type]
    assert results == [True, True, True]
    order: list[int] = []
    for ftype, sid in link.frames:
        if ftype == FrameType.AUDIO_START_OUT:
            assert not order or order[-1] != sid
            order.append(sid)
        else:
            assert sid == order[-1], "a chunk of another stream arrived mid-sentence"
    assert len(order) == 3
    assert [f for f, _ in link.frames].count(FrameType.AUDIO_END_OUT) == 3


async def test_speech_given_up_while_waiting_is_not_sent(monkeypatch: Any) -> None:
    monkeypatch.setattr(voice_out, "LEAD_CHUNKS", 0)
    link = RecordingLink()
    pcm = np.ones(320 * 3, dtype=np.int16)
    ringing = {"on": True}
    first = asyncio.create_task(voice_out.speak_on_device(link, pcm))  # type: ignore[arg-type]
    await asyncio.sleep(0)
    second = asyncio.create_task(voice_out.speak_on_device(link, pcm, keep_going=lambda: ringing["on"]))  # type: ignore[arg-type]
    ringing["on"] = False  # e.g. the alarm was dismissed before its turn came
    assert await first is True
    assert await second is False
    assert [f for f, _ in link.frames].count(FrameType.AUDIO_START_OUT) == 1
