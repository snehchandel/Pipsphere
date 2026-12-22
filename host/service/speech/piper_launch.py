"""Starts Piper as its own program (ADR-080): `Pipsphere.exe --piper <engine folder> <Piper's own arguments>`.

Piper (GPL-3.0-or-later) is not part of Pipsphere. The user downloads it (voice_pack.py) and it runs here unmodified,
in a separate process, as `python -m piper` would: text lines on stdin, WAV files in --output-dir. The packaged app has
no other Python on the PC, so it lends its own interpreter. Nothing here imports or calls Piper's code."""
from __future__ import annotations

import io
import os
import runpy
import sys
from typing import Any


def _streams() -> None:
    """UTF-8 pipes; the windowed Pipsphere.exe may leave sys.stdin/stderr as None although it was given pipes."""
    sys.stdin = io.TextIOWrapper(io.BufferedReader(io.FileIO(0, "r", closefd=False)), encoding="utf-8")
    sys.stderr = io.TextIOWrapper(io.FileIO(2, "w", closefd=False), encoding="utf-8", write_through=True)  # type: ignore[type-var]
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 - open as long as the process


def main(argv: list[str]) -> None:
    engine, args = argv[0], argv[1:]
    _streams()
    import onnxruntime as ort

    from .light import low_priority, session_options

    make = ort.InferenceSession

    def light(path: Any, *_: Any, **__: Any) -> Any:  # 2 threads instead of every core (light.py)
        return make(path, session_options(), providers=["CPUExecutionProvider"])

    ort.InferenceSession = light
    if engine:  # "" = the development venv's own piper
        sys.path.insert(0, engine)
    sys.argv = ["piper", *args]
    with low_priority():
        runpy.run_module("piper", run_name="__main__")
