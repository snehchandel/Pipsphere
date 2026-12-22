"""GPU speech add-on (ADR-034): the CUDA 12 cuBLAS + cuDNN 9 DLLs faster-whisper needs for the NVIDIA GPU.

The packaged app ships without them (~2 GB unpacked). On request (Settings -> Voice, or the installer's "GPU speech"
box) PIP downloads NVIDIA's official wheels from PyPI - pinned versions, each checked against its pinned SHA-256 -
and unpacks only their DLLs into <data>/gpu/<part>/bin, where speech/stt.py looks for them. Takes effect after PIP
restarts (CTranslate2 binds CUDA once per process).
"""
from __future__ import annotations

import json
import shutil
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from .pack import Pack


@dataclass(frozen=True)
class Wheel:
    name: str  # PyPI project
    version: str
    sha256: str  # of the win_amd64 wheel file
    size: int
    part: str  # folder under nvidia/ inside the wheel (cublas, cudnn, cuda_nvrtc)


# Same versions as the development venv (requirements-gpu.txt): CTranslate2 4.x (Whisper) needs cuBLAS + cuDNN (+ NVRTC);
# onnxruntime-gpu 1.24 (Parakeet, ADR-040) also needs the CUDA runtime and cuFFT (which references nvJitLink).
WHEELS: tuple[Wheel, ...] = (
    Wheel("nvidia-cuda-nvrtc-cu12", "12.9.86", "72972ebdcf504d69462d3bcd67e7b81edd25d0fb85a2c46d3ea3517666636349",
          76_408_187, "cuda_nvrtc"),
    Wheel("nvidia-cublas-cu12", "12.9.2.10", "623f43027d40d44ceadf0043f002bd25cf353e8f13ce90b9a87057019f560661",
          553_162_896, "cublas"),
    Wheel("nvidia-cudnn-cu12", "9.28.1.4", "3467aafa9b260e6adf5fbbfc0e21d180133305b42032aa1160be2d3142bb8b09",
          696_300_805, "cudnn"),
    Wheel("nvidia-cuda-runtime-cu12", "12.9.79", "8e018af8fa02363876860388bd10ccb89eb9ab8fb0aa749aaf58430a9f7c4891",
          3_591_604, "cuda_runtime"),
    Wheel("nvidia-cufft-cu12", "11.4.1.4", "8e5bfaac795e93f80611f807d42844e8e27e340e0cde270dcb6c65386d795b80",
          200_067_309, "cufft"),
    Wheel("nvidia-nvjitlink-cu12", "12.9.86", "cc6fcec260ca843c10e34c936921a1c426b351753587fdd638e8cff7b16bb9db",
          35_584_936, "nvjitlink"),
)
MARKER = "pack.json"


class GpuPack(Pack):
    title = "GPU speech pack"

    def __init__(self, target: Path, wheels: tuple[Wheel, ...] = WHEELS, index_url: str = "https://pypi.org/pypi",
                 client: Callable[[], httpx.Client] | None = None) -> None:
        super().__init__(target, index_url, client)
        self.wheels = wheels

    @property
    def total_bytes(self) -> int:
        return sum(w.size for w in self.wheels)

    def installed(self) -> bool:
        if not (self.target / MARKER).exists():
            return False
        return all(any((self.target / w.part / "bin").glob("*.dll")) for w in self.wheels)

    def _install(self, client: httpx.Client, tmp: Path) -> None:
        files = [self._fetch(client, self._pypi_url(client, w.name, w.version, w.sha256), w.sha256,
                             tmp / f"{w.name}-{w.version}.whl") for w in self.wheels]
        self.state = "unpacking"
        for w, f in zip(self.wheels, files, strict=True):
            self._unpack(w, f)
        (self.target / MARKER).write_text(json.dumps({w.name: w.version for w in self.wheels}, indent=2),
                                          encoding="utf-8")

    def _unpack(self, w: Wheel, wheel: Path) -> None:
        prefix = f"nvidia/{w.part}/bin/"
        dest = self.target / w.part / "bin"
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True)
        with zipfile.ZipFile(wheel) as z:
            for name in z.namelist():
                base = name[len(prefix):]
                if name.startswith(prefix) and base.lower().endswith(".dll") and "/" not in base:
                    with z.open(name) as src, (dest / base).open("wb") as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)
        if not any(dest.glob("*.dll")):
            raise RuntimeError(f"{w.name}: no DLLs found in the wheel")
