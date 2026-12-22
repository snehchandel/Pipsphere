"""The optional voice (ADR-080): Piper from PyPI and one public-domain English voice from Hugging Face.

Neither is part of Pipsphere: Piper is GPL-3.0-or-later and Pipsphere is not. On the user's click both are fetched from
their publishers, checked against a pinned SHA-256 and kept in the data folder; Piper then runs as its own program
(piper_engine.py). A PC that already has a voice file (Pipsphere 1.4 shipped the engine) only fetches Piper."""
from __future__ import annotations

import platform
import shutil
import sys
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .pack import Pack
from .piper_engine import PiperEngine

PIPER_VERSION = "1.8.0"


@dataclass(frozen=True)
class File:
    sha256: str
    size: int


ENGINES: dict[str, File] = {  # the wheels of piper-tts 1.8.0 on PyPI
    "win_amd64": File("5da9bfdb05dfe15da3536859d422e605483ffa6d2b3ec2c5b9593bae6b5aa6a4", 34_119_688),
    "macosx_arm64": File("33e7425933e9290fe651ae127916ed1ca6104cfa3d94e9049295dd3a5c449382", 34_119_781),
    "macosx_x86_64": File("98c7dd791b2be0f8732e5c9cefd86c54200ac0360e43c643c937bf18ac0e941a", 34_111_822),
}
VOICE = "en_US-ljspeech-medium"  # trained from scratch on LJ Speech, a public-domain recording
VOICE_URL = ("https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e"
             f"/en/en_US/ljspeech/medium/{VOICE}")
VOICE_FILES = {".onnx": File("6f52a751e2349abe7a76735eb09dc1875298c77ea2342ffd2fef79ff81b87f22", 63_531_379),
               ".onnx.json": File("141d612cc0a95ed7efc1ca936b845c2364967f2e9217c5dbfcf69fc4d6c65860", 4_972)}


def this_platform() -> str:
    if sys.platform == "win32":
        return "win_amd64"  # also on Windows for Arm: Pipsphere itself is an x64 program there
    return f"macosx_{platform.machine()}" if sys.platform == "darwin" else ""


class VoicePack(Pack):
    title = "voice"

    def __init__(self, target: Path, voices_dir: Path, engine: PiperEngine, index_url: str = "https://pypi.org/pypi",
                 client: Callable[[], httpx.Client] | None = None, engine_file: File | None = None,
                 voice_url: str = VOICE_URL, voice_files: dict[str, File] | None = None) -> None:
        super().__init__(target, index_url, client)
        self.voices_dir = voices_dir
        self.engine = engine
        self.engine_file = engine_file or ENGINES.get(this_platform())
        self.voice_url = voice_url
        self.voice_files = voice_files or VOICE_FILES
        self.on_change: Callable[[], None] = lambda: None  # installed: the speech service picks the voice up

    def _has_voice(self) -> bool:
        return any(self.voices_dir.glob("*.onnx"))

    @property
    def total_bytes(self) -> int:
        engine = self.engine_file.size if self.engine_file and self.engine.where() is None else 0
        return engine + (0 if self._has_voice() else sum(f.size for f in self.voice_files.values()))

    def installed(self) -> bool:
        return self.engine.where() is not None and self._has_voice()

    def status(self) -> dict[str, Any]:
        if self.running:  # a finished part must not shrink the total while the rest downloads
            return {**super().status(), "total_mb": self._planned // 1_000_000, **self._more()}
        return {**super().status(), **self._more()}

    def _more(self) -> dict[str, Any]:
        return {"supported": self.engine_file is not None, "removable": self.target.exists() and not self.running}

    def start(self) -> bool:
        if not self.running:
            self._planned = self.total_bytes
        return super().start()

    def _install(self, client: httpx.Client, tmp: Path) -> None:
        wheel = None
        if self.engine.where() is None:
            if self.engine_file is None:
                raise RuntimeError("there is no voice for this system")
            url = self._pypi_url(client, "piper-tts", PIPER_VERSION, self.engine_file.sha256)
            wheel = self._fetch(client, url, self.engine_file.sha256, tmp / "piper.whl")
        voice = [] if self._has_voice() else [
            self._fetch(client, self.voice_url + ext, f.sha256, tmp / (VOICE + ext)) for ext, f in self.voice_files.items()]
        self.state = "unpacking"
        for f in reversed(voice):  # the .onnx last: it is what makes a voice count as installed
            self.voices_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(f, self.voices_dir / f.name)
        if wheel:
            with zipfile.ZipFile(wheel) as z:
                z.extractall(tmp / "engine")
            for part in sorted((tmp / "engine").iterdir(), key=lambda p: p.name == "piper"):  # its licence first
                shutil.rmtree(self.target / part.name, ignore_errors=True)
                shutil.move(part, self.target / part.name)
        self.on_change()

    def remove(self) -> None:
        """Piper and the voice that came with it; voice files the user added stay."""
        if self.running:
            raise RuntimeError("the voice is still downloading")
        self.engine.close()
        super().remove()
        for ext in self.voice_files:
            (self.voices_dir / (VOICE + ext)).unlink(missing_ok=True)
        self.on_change()
