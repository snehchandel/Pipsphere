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
QOS_CLASS_UTILITY = 0x11  # macOS <sys/qos.h>: below the default (0x15) and user-initiated work, above background


def _libsystem() -> Any:
    import ctypes

    return ctypes.CDLL("/usr/lib/libSystem.B.dylib")


@contextlib.contextmanager
def mac_utility_qos() -> Iterator[None]:
    """macOS has no Windows-style thread priority; its scheduler goes by quality-of-service class. Speech runs as
    "utility" (prefers efficiency cores, yields to the local AI), then the thread gets its old class back."""
    try:
        import ctypes

        lib = _libsystem()
        lib.pthread_self.restype = ctypes.c_void_p  # a pointer: the default int return would cut it to 32 bits
        lib.pthread_get_qos_class_np.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint),
                                                 ctypes.POINTER(ctypes.c_int)]
        old, rel = ctypes.c_uint(0), ctypes.c_int(0)
        got = lib.pthread_get_qos_class_np(lib.pthread_self(), ctypes.byref(old), ctypes.byref(rel)) == 0
        lib.pthread_set_qos_class_self_np(QOS_CLASS_UTILITY, 0)
    except (OSError, AttributeError):  # not a Mac / no libSystem: run as is
        yield
        return
    try:
        yield
    finally:
        if got and old.value:
            lib.pthread_set_qos_class_self_np(old.value, rel.value)


def session_options() -> Any:
    import onnxruntime as ort

    o = ort.SessionOptions()
    o.intra_op_num_threads = SPEECH_THREADS
    o.inter_op_num_threads = 1
    return o


@contextlib.contextmanager
def low_priority() -> Iterator[None]:
    """Run the block at the lowest thread priority (Windows), then restore it - synthesis runs on shared worker
    threads (asyncio.to_thread), so the old priority must come back. macOS: the "utility" QoS class (ADR-060)."""
    if sys.platform == "darwin":
        with mac_utility_qos():
            yield
        return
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
