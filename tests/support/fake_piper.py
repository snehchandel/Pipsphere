"""TEST SUPPORT ONLY: a stand-in for the downloaded Piper wheel. Same command line and output as the real program
(text lines in, `<n>.wav` files out, "Wrote <file>" on stderr), a tone instead of speech."""
from __future__ import annotations

import io
import zipfile

MAIN = '''
import argparse, logging, math, struct, sys, time, wave
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--model"); ap.add_argument("--output-dir"); ap.add_argument("--length-scale", type=float, default=1.0)
a = ap.parse_args()
logging.basicConfig(level=logging.INFO)
for line in sys.stdin:
    line = line.strip()
    if line == "crash.":
        raise ValueError("bad voice file")
    p = Path(a.output_dir) / f"{time.monotonic_ns()}.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        n = int(2205 * len(line.split()) * a.length_scale)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(i / 20))) for i in range(n)))
    logging.getLogger("__main__").info("Wrote %s", p)
'''


def wheel() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("piper/__init__.py", "")
        z.writestr("piper/__main__.py", MAIN)
        z.writestr("piper_tts-1.8.0.dist-info/licenses/COPYING", "GNU GENERAL PUBLIC LICENSE")
    return out.getvalue()
