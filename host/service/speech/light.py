"""Speech synthesis must not slow the local AI models (Ollama summaries, Parakeet/Whisper transcription).

Measured on this PC (Ryzen 7 5800H, 8 cores / 16 threads, RTX 3070 8 GB; gemma4:e4b 100 % on the GPU at 16k context,
text generation while a voice speaks nonstop - the worst case):

    Ollama alone                          155 tok/s
    + Piper, onnxruntime defaults         131 tok/s  (-16 %)   Piper 22x real time
    + Piper, 2 threads, lowest priority   145 tok/s  (-7 %)    Piper 18x real time
    + Kokoro, defaults                    111 tok/s  (-28 %)   Kokoro 2.7x real time
    + Kokoro, 2 threads, lowest priority  137 tok/s  (-11 %)   Kokoro 2.0x real time

Speaking like the day summary (synthesize a sentence, then wait while it plays), through PIP's own code:

    Ollama alone                          154-157 tok/s
    + Piper (2 threads, lowest priority)  150 tok/s  (~-3 %, near run-to-run noise)
    + Kokoro (2 threads, lowest priority) 145 tok/s  (~-6 %)

Real speech is bursts: Piper makes a 6 s sentence in ~0.3 s and then idles while it plays (well under 1 % of
Ollama's speed overall); Kokoro is busy ~40 % of the time it speaks. So: Piper is the recommended voice, every TTS
session gets SPEECH_THREADS threads and runs at the lowest thread priority, and Kokoro steps aside for Piper while
a local AI job runs (TextToSpeech.ai_busy). ADR-050."""
from __future__ import annotations

import contextlib
import sys
from collections.abc import Iterator
from typing import Any

SPEECH_THREADS = 2  # onnxruntime intra-op threads for a voice: still 18x (Piper) / 2x (Kokoro) real time


def session_options() -> Any:
    import onnxruntime as ort

    o = ort.SessionOptions()
    o.intra_op_num_threads = SPEECH_THREADS
    o.inter_op_num_threads = 1
    return o


@contextlib.contextmanager
def low_priority() -> Iterator[None]:
    """Run the block at the lowest thread priority (Windows), then restore it - synthesis runs on shared worker
    threads (asyncio.to_thread), so the old priority must come back."""
    if sys.platform != "win32":
        yield
        return
    import ctypes

    k32 = ctypes.windll.kernel32
    me = k32.GetCurrentThread()
    old = k32.GetThreadPriority(me)
    old = 0 if old == 0x7FFFFFFF else old  # THREAD_PRIORITY_ERROR_RETURN: back to normal
    k32.SetThreadPriority(me, -2)  # THREAD_PRIORITY_LOWEST
    try:
        yield
    finally:
        k32.SetThreadPriority(me, old)
