"""An optional add-on downloaded on request: pinned files, each checked against its SHA-256, fetched in the background
(the GPU speech libraries in gpu_pack.py, the spoken voice in voice_pack.py)."""
from __future__ import annotations

import hashlib
import logging
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from ..webclient import download_client

log = logging.getLogger("pip.pack")


class Pack:
    title = "add-on"

    def __init__(self, target: Path, index_url: str = "https://pypi.org/pypi",
                 client: Callable[[], httpx.Client] | None = None) -> None:
        self.target = target
        self.index_url = index_url.rstrip("/")
        self._client = client or download_client
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.state = "idle"  # idle | downloading | unpacking | done | error
        self.done_bytes = 0
        self.error = ""

    # ---- what each add-on fills in -----------------------------------------------------------------------
    @property
    def total_bytes(self) -> int:
        raise NotImplementedError

    def installed(self) -> bool:
        raise NotImplementedError

    def _install(self, client: httpx.Client, tmp: Path) -> None:
        """Download into tmp, then move the result into place."""
        raise NotImplementedError

    # ---- control -----------------------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        return {"installed": self.installed(), "state": self.state, "done_mb": self.done_bytes // 1_000_000,
                "total_mb": self.total_bytes // 1_000_000, "error": self.error, "folder": str(self.target)}

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        """Download + unpack in the background. False if already running."""
        with self._lock:
            if self.running:
                return False
            self.state, self.done_bytes, self.error = "downloading", 0, ""
            self._thread = threading.Thread(target=self._run, name="pip-pack", daemon=True)
            self._thread.start()
            return True

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def remove(self) -> None:
        if self.running:
            raise RuntimeError(f"the {self.title} is still downloading")
        shutil.rmtree(self.target, ignore_errors=True)
        self.state = "idle"

    # ---- worker ------------------------------------------------------------------------------------------
    def _run(self) -> None:
        tmp = self.target / "_download"
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            with self._client() as client:
                self._install(client, tmp)
            self.state = "done"
            log.info("%s installed in %s", self.title, self.target)
        except Exception as e:
            self.state, self.error = "error", str(e)[:200]
            log.warning("%s failed: %s", self.title, e)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _pypi_url(self, client: httpx.Client, name: str, version: str, sha256: str) -> str:
        r = client.get(f"{self.index_url}/{name}/{version}/json")
        r.raise_for_status()
        for u in r.json().get("urls", []):
            if u.get("digests", {}).get("sha256") == sha256:
                return str(u["url"])
        raise RuntimeError(f"{name} {version}: no file with the expected checksum")

    def _fetch(self, client: httpx.Client, url: str, sha256: str, out: Path) -> Path:
        digest = hashlib.sha256()
        with client.stream("GET", url) as r, out.open("wb") as f:
            r.raise_for_status()
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
                digest.update(chunk)
                self.done_bytes += len(chunk)
        if digest.hexdigest() != sha256:
            raise RuntimeError(f"{out.name}: checksum mismatch - download discarded")
        return out
