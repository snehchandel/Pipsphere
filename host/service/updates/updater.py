"""PIP updates itself from GitHub Releases, if the user allowed it (ADR-056).

  check  -> fetch PIP-update.json over HTTPS, verify its Ed25519 signature (manifest.py), compare versions
  fetch  -> download this platform's installer in the background into <data>/updates, size + SHA-256 checked
  install-> only at a quiet moment (no recording, no running focus timer, no transcription or summary, no voice
            command, alarm, firmware update or day summary, and quiet for QUIET_FOR_S), then the platform installer
            runs and PIP restarts. Windows: the Inno Setup installer with /VERYSILENT (user data is never touched).
            macOS: the signed, notarized .dmg - its app is checked by codesign + Gatekeeper and copied over the old one
            (written for the Mac port; not run on a Mac yet).

Prefs: update_check (default on: look for updates), update_auto (default off until the user says yes: download and
install by itself), update_asked (the first-run question was answered). Only the packaged app installs; from the
repository PIP only reports what is new (update with git).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Protocol

import httpx

from .. import paths
from ..version import app_version, is_newer
from .manifest import Asset, ManifestError, Release, current_platform, verify_manifest

log = logging.getLogger("pip.updates")
CHECK_EVERY_S = 6 * 3600
FIRST_CHECK_S = 120      # after start: let PIP settle first
QUIET_FOR_S = 120        # nothing going on for this long before an automatic install
MAX_MANIFEST = 256_000
PENDING = "pending.json"


# ---- the quiet-moment gate ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class QuietState:
    recording: bool = False          # a meeting on PIP, this PC or a phone
    focus_running: bool = False      # the focus timer is counting down
    transcribing: bool = False       # a meeting is being transcribed or waits for it
    summarizing: bool = False        # a meeting summary is being written
    voice_busy: bool = False         # a voice command is being heard or transcribed
    alarm_ringing: bool = False
    firmware_updating: bool = False  # PIP's board is being updated
    day_summary: bool = False        # the day summary is being read out


REASONS = {"recording": "a meeting is being recorded", "focus_running": "the focus timer is running",
           "transcribing": "a meeting is being transcribed", "summarizing": "a meeting summary is being written",
           "voice_busy": "Pipsphere is listening", "alarm_ringing": "an alarm is ringing",
           "firmware_updating": "PIP's board is being updated", "day_summary": "the day summary is being read"}


def quiet_reasons(q: QuietState) -> list[str]:
    """Why now is not a good moment to restart PIP (empty = quiet)."""
    return [REASONS[f.name] for f in fields(q) if getattr(q, f.name)]


def quiet_state_of(svcs: Any) -> QuietState:
    """Read the running services (Services) into a QuietState. Each part fails safe to "busy"."""
    def safe(fn: Callable[[], Any]) -> bool:
        try:
            return bool(fn())
        except Exception:
            return True

    def meeting_status() -> dict[str, Any]:
        return svcs.meetings.status()

    return QuietState(
        recording=safe(lambda: meeting_status()["recording"] or svcs.pc_recorder.active),
        focus_running=safe(lambda: svcs.manager.timer.state == "RUNNING"),
        transcribing=safe(lambda: meeting_status()["busy_kind"] == "transcribe" or meeting_status()["queued"] > 0),
        summarizing=safe(lambda: meeting_status()["busy_kind"] == "summarize" or meeting_status()["summaries_queued"] > 0),
        voice_busy=safe(lambda: svcs.manager.overlay in ("LISTENING", "TRANSCRIBING")),
        alarm_ringing=safe(lambda: svcs.manager.ringing),
        firmware_updating=safe(lambda: svcs.firmware.busy),
        day_summary=safe(lambda: svcs.daily.running),
    )


# ---- platform installers --------------------------------------------------------------------------------------
class PlatformInstaller(Protocol):
    platform: str

    def command(self, file: Path, show_window: bool) -> list[str]: ...

    def launch(self, file: Path, show_window: bool) -> None: ...


class WindowsInstaller:
    """The Inno Setup installer (tools/installer/pip.iss): silent, keeps the user's data, waits for PIP to quit
    (/update=1), then starts PIP again (/relaunch)."""
    platform = "windows-x64"

    def __init__(self, log_file: Path) -> None:
        self.log_file = log_file

    def command(self, file: Path, show_window: bool) -> list[str]:
        return [str(file), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/update=1",
                f"/relaunch={'show' if show_window else 'background'}", f"/LOG={self.log_file}"]

    def launch(self, file: Path, show_window: bool) -> None:
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(self.command(file, show_window), close_fds=True, creationflags=flags)  # noqa: S603


class MacInstaller:
    """The signed, notarized .dmg: after PIP quits, a small script mounts it, checks the app inside with codesign and
    Gatekeeper (spctl), replaces the running app with it and opens it. Interface for the macOS port: not yet run
    on a Mac (ADR-056)."""
    platform = "macos"

    def __init__(self, log_file: Path, app_bundle: Path | None = None) -> None:
        self.log_file = log_file
        # .../Pipsphere.app/Contents/MacOS/Pipsphere -> .../Pipsphere.app
        self.app_bundle = app_bundle or Path(sys.executable).resolve().parents[2]

    def script(self, file: Path, show_window: bool) -> str:
        q = shlex.quote
        app, dmg, logf = q(self.app_bundle.as_posix()), q(file.as_posix()), q(self.log_file.as_posix())
        return "\n".join([
            "#!/bin/sh", "set -eu", f"exec >>{logf} 2>&1",
            f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 0.5; done",
            "MNT=$(mktemp -d)", f"hdiutil attach -nobrowse -readonly -mountpoint \"$MNT\" {dmg}",
            "trap 'hdiutil detach \"$MNT\" -quiet || true' EXIT",
            'NEW="$MNT/Pipsphere.app"; [ -d "$NEW" ] || NEW="$MNT/PIP.app"',
            'codesign --verify --deep --strict "$NEW"', 'spctl --assess --type execute "$NEW"',
            f"rm -rf {app}.old && mv {app} {app}.old && ditto \"$NEW\" {app} && rm -rf {app}.old",
            f"open {'' if show_window else '-g '}{app} --args --updated{'' if show_window else ' --background'}",
        ]) + "\n"

    def command(self, file: Path, show_window: bool) -> list[str]:
        return ["/bin/sh", "-c", self.script(file, show_window)]

    def launch(self, file: Path, show_window: bool) -> None:
        subprocess.Popen(self.command(file, show_window), close_fds=True, start_new_session=True)  # noqa: S603


def installer_for(platform: str, data_dir: Path) -> PlatformInstaller | None:
    log_file = data_dir / "logs" / "update-install.log"
    if platform == "windows-x64":
        return WindowsInstaller(log_file)
    if platform == "macos":
        return MacInstaller(log_file)
    return None


def https_only(request: httpx.Request) -> None:
    """Every hop, redirects included, must be HTTPS (GitHub sends assets on to its download host)."""
    if request.url.scheme != "https":
        raise httpx.UnsupportedProtocol(f"update downloads must use HTTPS, not {request.url.scheme}")


def default_client() -> httpx.Client:
    from ..webclient import ssl_context

    return httpx.Client(timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True, verify=ssl_context(),
                        event_hooks={"request": [https_only]})


# ---- the updater ------------------------------------------------------------------------------------------------
class Updater:
    def __init__(self, data_dir: Path, prefs: Callable[[], dict[str, Any]], save_prefs: Callable[..., Any],
                 quiet: Callable[[], QuietState], feed_url: str, *, current: str | None = None,
                 platform: str | None = None, can_install: bool | None = None,
                 client: Callable[[], httpx.Client] = default_client, keys: dict[str, str] | None = None,
                 notify: Callable[[str, dict[str, Any]], None] | None = None,
                 installer: PlatformInstaller | None = None, clock: Callable[[], float] = time.time) -> None:
        self.dir = data_dir / "updates"
        self.prefs, self.save_prefs, self.quiet = prefs, save_prefs, quiet
        self.feed_url = feed_url
        self.current = current or app_version()
        self.platform = current_platform() if platform is None else platform
        self.can_install = paths.FROZEN if can_install is None else can_install
        self.client, self.keys, self.notify, self.clock = client, keys, notify, clock
        self.installer = installer or installer_for(self.platform, data_dir)
        self.quit_app: Callable[[], None] | None = None          # set by the desktop app (desktop.py)
        self.window_visible: Callable[[], bool] | None = None    # ditto: relaunch with the window shown or in the tray
        self.release: Release | None = None
        self.state = "IDLE"  # IDLE CHECKING UP_TO_DATE AVAILABLE DOWNLOADING READY INSTALLING ERROR
        self.error = ""
        self.progress = 0.0
        self.file: Path | None = None
        self.install_requested = False
        self.waiting_for: list[str] = []
        self.quiet_since: float | None = None
        self.just_updated: dict[str, str] | None = None
        self.last_check = 0.0
        self._lock = threading.Lock()
        self._busy = threading.Lock()  # one network job at a time
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at = clock()
        self._after_restart()

    # prefs
    def check_enabled(self) -> bool:
        return bool(self.prefs().get("update_check", True))

    def auto_install(self) -> bool:
        return bool(self.prefs().get("update_auto", False))

    def set_prefs(self, check: bool | None = None, auto: bool | None = None) -> dict[str, Any]:
        upd: dict[str, Any] = {}
        if check is not None:
            upd["update_check"] = check
        if auto is not None:
            upd["update_auto"] = auto
            upd["update_asked"] = True
        if upd:
            self.save_prefs(**upd)
        return self.status()

    # status
    def status(self) -> dict[str, Any]:
        p = self.prefs()
        r = self.release
        return {"current": self.current, "platform": self.platform, "can_install": self.can_install and bool(self.installer),
                "check": self.check_enabled(), "auto": self.auto_install(), "asked": bool(p.get("update_asked")),
                "state": self.state, "error": self.error, "progress": round(self.progress, 3),
                "last_check": self.last_check or None, "latest": r.public(self.platform) if r else None,
                "available": bool(r and is_newer(r.version, self.current) and r.asset(self.platform)),
                "install_requested": self.install_requested, "waiting_for": self.waiting_for,
                "just_updated": self.just_updated}

    def _set(self, state: str, error: str = "") -> None:
        self.state, self.error = state, error
        if self.notify:
            try:
                self.notify("update_status", self.status())
            except Exception:
                log.debug("update notify failed", exc_info=True)

    # check
    def check(self) -> dict[str, Any]:
        """Fetch and verify the manifest. Never raises; the outcome is in status()."""
        with self._busy:
            self._set("CHECKING")
            self.last_check = self.clock()
            try:
                if not self.feed_url.startswith("https://"):
                    raise ManifestError("the update address must use HTTPS")
                with self.client() as c:
                    r = c.get(self.feed_url, headers={"Accept": "application/json"})
                    if r.status_code == 404:
                        self.release = None
                        self._set("UP_TO_DATE")
                        return self.status()
                    r.raise_for_status()
                    if len(r.content) > MAX_MANIFEST:
                        raise ManifestError("the update information is too large")
                    rel = verify_manifest(r.content, self.keys)
            except ManifestError as e:
                log.warning("update check refused the manifest: %s", e)
                self._set("ERROR", str(e))
                return self.status()
            except httpx.HTTPError as e:
                log.info("update check failed: %s", type(e).__name__)
                self._set("ERROR", f"Could not reach the update server ({type(e).__name__}).")
                return self.status()
            self.release = rel
            if is_newer(rel.version, self.current) and rel.asset(self.platform):
                ready = self._existing_download(rel.asset(self.platform))  # type: ignore[arg-type]
                self.file = ready
                self._set("READY" if ready else "AVAILABLE")
            else:
                self._set("UP_TO_DATE")
            return self.status()

    # download
    def _target(self, a: Asset) -> Path:
        return self.dir / a.name

    def _existing_download(self, a: Asset) -> Path | None:
        f = self._target(a)
        return f if f.is_file() and f.stat().st_size == a.size and sha256_file(f) == a.sha256 else None

    def download(self) -> bool:
        """Download this platform's file of the release found by check(). True when it is ready to install."""
        rel = self.release
        a = rel.asset(self.platform) if rel else None
        if rel is None or a is None or not is_newer(rel.version, self.current):
            return False
        with self._busy:
            done = self._existing_download(a)
            if done:
                self.file = done
                self._set("READY")
                return True
            self.dir.mkdir(parents=True, exist_ok=True)
            part = self._target(a).with_suffix(self._target(a).suffix + ".part")
            self.progress = 0.0
            self._set("DOWNLOADING")
            h, got = hashlib.sha256(), 0
            try:
                with self.client() as c, c.stream("GET", a.url) as r, part.open("wb") as out:
                    r.raise_for_status()
                    for chunk in r.iter_bytes(1 << 20):
                        got += len(chunk)
                        if got > a.size:
                            raise ManifestError("the download is larger than the release says")
                        h.update(chunk)
                        out.write(chunk)
                        self.progress = got / a.size
                if got != a.size or h.hexdigest() != a.sha256:
                    raise ManifestError("the download does not match the release's checksum")
                os.replace(part, self._target(a))
            except (httpx.HTTPError, OSError, ManifestError) as e:
                part.unlink(missing_ok=True)
                msg = str(e) if isinstance(e, ManifestError) else f"The download failed ({type(e).__name__})."
                log.warning("update download failed: %s", msg)
                self._set("ERROR", msg)
                return False
            self.file = self._target(a)
            self.progress = 1.0
            log.info("update %s downloaded and verified", rel.version)
            self._set("READY")
            return True

    # install
    def request_install(self) -> dict[str, Any]:
        """The user's "Update now": download if needed, then install at the next quiet moment (at once if quiet)."""
        if not (self.can_install and self.installer):
            self._set(self.state, "Updates install by themselves only in the installed app - this copy runs from the "
                                  "source folder.")
            return self.status()
        self.install_requested = True
        self.quiet_since = None
        threading.Thread(target=self.step, kwargs={"user": True}, name="pip-update-now", daemon=True).start()
        return self.status()

    def ready_to_install(self, user: bool = False) -> bool:
        """The gate: a verified file, permission (auto or the user's click), and a quiet moment."""
        if self.state != "READY" or not self.file or not (self.install_requested or self.auto_install()):
            return False
        reasons = quiet_reasons(self.quiet())
        self.waiting_for = reasons
        now = self.clock()
        if reasons:
            self.quiet_since = None
            return False
        if self.quiet_since is None:
            self.quiet_since = now
        return user or now - self.quiet_since >= QUIET_FOR_S

    def install(self) -> bool:
        rel, a, f = self.release, self.release.asset(self.platform) if self.release else None, self.file
        if not (rel and a and f and self.installer and self.can_install):
            return False
        if self._existing_download(a) != f:  # checked again right before it runs
            self.file = None
            self._set("ERROR", "The downloaded update changed on disk - it will be downloaded again.")
            return False
        self._set("INSTALLING")
        (self.dir / PENDING).write_text(json.dumps({"from": self.current, "to": rel.version, "at": self.clock()}),
                                        encoding="utf-8")
        show = bool(self.window_visible and self.window_visible())
        try:
            self.installer.launch(f, show)
        except OSError as e:
            (self.dir / PENDING).unlink(missing_ok=True)
            self._set("ERROR", f"The installer did not start ({type(e).__name__}).")
            return False
        log.info("installing Pipsphere %s (from %s); Pipsphere quits now and restarts after it", rel.version, self.current)
        if self.quit_app:
            threading.Timer(1.0, self.quit_app).start()
        return True

    def step(self, user: bool = False) -> None:
        """One round of the background loop: check when due, download when allowed, install when quiet."""
        try:
            now = self.clock()
            due = self.check_enabled() and now - self._started_at >= FIRST_CHECK_S and now - self.last_check >= CHECK_EVERY_S
            if (due or (user and self.release is None)) and self.state not in ("DOWNLOADING", "INSTALLING"):
                self.check()
            wanted = self.install_requested or self.auto_install()
            if self.state == "AVAILABLE" and wanted and self.can_install:
                self.download()
            if self.ready_to_install(user=user):
                self.install()
        except Exception:
            log.exception("update step failed")

    # after a restart
    def _after_restart(self) -> None:
        f = self.dir / PENDING
        if not f.is_file():
            return
        try:
            p = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            p = {}
        if p.get("to") == self.current:
            self.just_updated = {"from": str(p.get("from") or ""), "to": self.current}
            log.info("Pipsphere was updated from %s to %s", p.get("from"), self.current)
            for pat in ("Pipsphere*", "PIP*"):  # the installer is not needed any more
                for old in self.dir.glob(pat):
                    old.unlink(missing_ok=True)
        elif self.clock() - float(p.get("at") or 0) > 600:
            self.error = (f"The update to {p.get('to')} did not finish. Details are in logs/update-install.log; you can "
                          "install it by hand from the release page.")
            self.state = "ERROR"
        else:
            return  # the installer may still be running
        f.unlink(missing_ok=True)

    def dismiss_updated(self) -> None:
        self.just_updated = None

    # background loop
    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="pip-updates", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(30.0):
            self.step()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

