"""The Pipsphere desktop app (ADR-034): Pipsphere.exe / Pipsphere.app when packaged, `pythonw tools/pip_tray.pyw` from the repository.

Starts the host service in-process, shows the companion app in its own window (WebView2 on Windows, WKWebView on
macOS) and sits in the tray / menu bar:
  Open Pipsphere · Start with Windows (Start at login on macOS) · Quit Pipsphere
Closing the window only hides it; it keeps running (alarms, the board link) until Quit (on macOS also Cmd+Q).

  Pipsphere.exe [--background] [--install-gpu] [--import-data <old data folder>]
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import logging
import logging.handlers
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import paths

APP_NAME = "Pipsphere"
# Per port, so a second PIP on another port (the build smoke test, PIP_HOST_PORT) is not taken for this one.
_PORT = os.environ.get("PIP_HOST_PORT", "18421").strip()
MUTEX_NAME = f"Local\\PIPCompanion.{_PORT}.Instance"
SHOW_EVENT = f"Local\\PIPCompanion.{_PORT}.Show"
SHOWN_EVENT = f"Local\\PIPCompanion.{_PORT}.Shown"  # the running PIP's answer: "my window is up"
LOAD_WAIT_S = 15.0     # the window's page is up within this
ACK_WAIT_S = 4.0       # a running PIP answers within this; silence = it is quitting
EXIT_WAIT_S = 30.0     # then wait this long for it to finish quitting (measured ~9 s) and start in its place
MAC = sys.platform == "darwin"
log = logging.getLogger("pip.desktop")


# ---- Windows / macOS helpers -------------------------------------------------------------------------------
def message_box(text: str, error: bool = False) -> None:
    log.warning("message: %s", text)
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(0, text, APP_NAME, 0x10 if error else 0x40)  # type: ignore[attr-defined]
    elif MAC:
        def q(s: str) -> str:
            return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
        script = (f"display dialog {q(text)} with title {q(APP_NAME)} buttons {{\"OK\"}} default button 1 "
                  f"with icon {'stop' if error else 'note'}")
        subprocess.run(["osascript", "-e", script], check=False, capture_output=True, timeout=600)  # noqa: S603, S607


class PosixInstance:
    """macOS (and other POSIX): one PIP per user and port. The first PIP listens on a Unix socket; a second start
    sends "show" and exits once the first answers "shown" - the same hand-over as the Windows mutex + events.
    No answer means the first is quitting: wait for its socket to go, then start in its place."""

    def __init__(self) -> None:
        import tempfile

        self.path = str(Path(tempfile.gettempdir()) / f"pip-companion-{_PORT}.sock")
        self.sock: socket.socket | None = None
        self.first = self._claim()

    def _claim(self) -> bool:
        """Probe, clear a stale socket and bind - under a file lock, so two starts at the same moment can't both
        unlink-and-bind (the loser's unlink would orphan the winner's socket and leave two PIPs; ADR-060)."""
        import fcntl

        with open(self.path + ".lock", "a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)  # type: ignore[attr-defined]
            return self._claim_locked()

    def _claim_locked(self) -> bool:
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.settimeout(1.0)
            probe.connect(self.path)
            return False  # someone answers: another PIP runs
        except OSError:
            pass
        finally:
            probe.close()
        try:
            os.unlink(self.path)  # stale socket of a PIP that crashed
        except FileNotFoundError:
            pass
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.bind(self.path)
            s.listen(4)
        except OSError:
            s.close()
            return False
        self.sock = s
        return True

    def signal_show(self) -> bool:
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            c.settimeout(ACK_WAIT_S)
            c.connect(self.path)
            c.sendall(b"show\n")
            return c.recv(16).startswith(b"shown")
        except OSError:
            return False
        finally:
            c.close()

    def release(self) -> None:
        if self.sock is not None:
            self.sock.close()
            self.sock = None
            with contextlib.suppress(OSError):
                os.unlink(self.path)

    def open_or_show(self, timeout_s: float = EXIT_WAIT_S) -> bool:
        if self.first:
            return True
        deadline = time.monotonic() + timeout_s
        while True:
            if self.signal_show():
                return False
            if time.monotonic() > deadline:
                raise TimeoutError("Pipsphere is still closing")
            log.info("the running Pipsphere did not answer (quitting?) - waiting to start in its place")
            time.sleep(0.4)
            if self._claim():
                self.first = True
                return True

    def watch_show(self, on_show: Callable[[], bool]) -> None:
        if self.sock is None:
            return
        srv = self.sock

        def run() -> None:
            while True:
                try:
                    conn, _ = srv.accept()
                except OSError:  # released
                    return
                with conn:
                    try:
                        conn.settimeout(2.0)
                        if conn.recv(16).startswith(b"show") and on_show():
                            conn.sendall(b"shown\n")
                    except OSError:
                        pass

        threading.Thread(target=run, name="pip-show-watch", daemon=True).start()


class Instance:
    """One PIP per Windows session: a named mutex; a second start asks the first to show its window.

    The first answers on SHOWN_EVENT. No answer means it is quitting (it holds the mutex for ~9 s after Quit while
    the board's port and the window close): the second start then waits for it to exit and runs in its place, so
    one click on the shortcut always opens PIP (it used to take a second click)."""

    def __init__(self) -> None:
        self.mutex = self.event = self.shown = None
        self.first = True
        if sys.platform != "win32":
            return
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        k32.CreateMutexW.restype = k32.CreateEventW.restype = ctypes.c_void_p
        self.event = k32.CreateEventW(None, False, False, SHOW_EVENT)
        self.shown = k32.CreateEventW(None, False, False, SHOWN_EVENT)
        self._claim()

    def _claim(self) -> None:
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        self.mutex = k32.CreateMutexW(None, False, MUTEX_NAME)
        self.first = k32.GetLastError() != 183  # ERROR_ALREADY_EXISTS

    def signal_show(self) -> bool:
        """Ask the running PIP to show its window; True when it answered."""
        if not self.event:
            return True
        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        # this process was started by the user's click, so it may hand the right to come to the front on: without
        # it Windows leaves the shown window behind the others
        ctypes.windll.user32.AllowSetForegroundWindow(0xFFFFFFFF)  # type: ignore[attr-defined]  # ASFW_ANY
        k32.ResetEvent(ctypes.c_void_p(self.shown))
        k32.SetEvent(ctypes.c_void_p(self.event))
        return bool(k32.WaitForSingleObject(ctypes.c_void_p(self.shown), int(ACK_WAIT_S * 1000)) == 0)

    def release(self) -> None:
        """Drop our handle: while waiting it must not keep the name alive (two waiting starts would block each
        other forever)."""
        if self.mutex:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self.mutex))  # type: ignore[attr-defined]
            self.mutex = None

    def open_or_show(self, timeout_s: float = EXIT_WAIT_S) -> bool:
        """True: this start is THE PIP (carry on). False: another PIP showed its window (exit). A PIP that does not
        answer is quitting - wait for it to go; if another start wins meanwhile, ask that one to show instead."""
        if self.first or not self.event:
            return True
        # a waiting start holds the name only for the instant it tries to take it: holding it while waiting for
        # an answer kept two waiting starts (restart + click) blocking each other until both gave up
        self.release()
        deadline = time.monotonic() + timeout_s
        while True:
            if self.signal_show():
                return False
            if time.monotonic() > deadline:
                raise TimeoutError("Pipsphere is still closing")
            log.info("the running Pipsphere did not answer (quitting?) - waiting to start in its place")
            time.sleep(0.4)
            self._claim()
            if self.first:
                return True
            self.release()

    def watch_show(self, on_show: Callable[[], bool]) -> None:
        if not self.event:
            return

        def run() -> None:
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            while k32.WaitForSingleObject(ctypes.c_void_p(self.event), 0xFFFFFFFF) == 0:
                if on_show():  # False while quitting: no answer, so the new start takes over
                    k32.SetEvent(ctypes.c_void_p(self.shown))

        threading.Thread(target=run, name="pip-show-watch", daemon=True).start()


def wait_for_exit(pid: int, timeout_s: float = 20.0) -> None:
    """Restart: wait until the previous PIP (which still holds the port and the board) has exited."""
    if sys.platform != "win32":
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            except PermissionError:
                pass
            time.sleep(0.2)
        return
    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    k32.OpenProcess.restype = ctypes.c_void_p
    h = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if h:
        k32.WaitForSingleObject(ctypes.c_void_p(h), int(timeout_s * 1000))
        k32.CloseHandle(ctypes.c_void_p(h))


def launch_command(*args: str) -> list[str]:
    """How to start this app again (autostart shortcut, restart)."""
    if paths.FROZEN:
        return [sys.executable, *args]
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return [str(pythonw if pythonw.exists() else sys.executable), str(paths.REPO_ROOT / "tools" / "pip_tray.pyw"), *args]


if MAC:  # a per-user LaunchAgent starts PIP at login
    STARTUP = Path.home() / "Library" / "LaunchAgents" / "com.pip.companion.plist"
else:
    STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Pipsphere.lnk"
OLD_STARTUP = STARTUP.with_name("PIP Companion.lnk")  # its name before 1.5
AUTOSTART_LABEL = "Start at login" if MAC else "Start with Windows"


def keep_old_autostart() -> None:
    """"Start with Windows" chosen before 1.5 goes on under the app's new name (ADR-077)."""
    if MAC or os.environ.get("PIP_DATA_DIR") or not OLD_STARTUP.exists():  # a test run leaves the user's shortcut alone
        return
    try:
        if STARTUP.exists():
            OLD_STARTUP.unlink()
        else:
            OLD_STARTUP.replace(STARTUP)
            if paths.FROZEN:
                set_autostart(True)  # points at Pipsphere.exe
    except OSError as e:
        log.info("old startup shortcut: %s", e)


def autostart_enabled() -> bool:
    return STARTUP.exists()


def mac_login_arguments(command: list[str]) -> list[str] | None:
    """The LaunchAgent's ProgramArguments for `command` (launch_command("--background")). Packaged: start Pipsphere.app
    through Launch Services (`open -g -a`), so it is the one PIP with its Dock icon, not a bare binary. None while
    macOS runs the app from a translocated copy (opened straight from the .dmg or Downloads): that random path
    is gone after the next login (ADR-060)."""
    from pathlib import PurePosixPath  # macOS paths (also when the tests run on Windows)

    exe = command[0]
    bundle = next((p for p in PurePosixPath(exe).parents if p.suffix == ".app"), None)
    if bundle is None:  # from the repository: the Python command as is
        return list(command)
    if "/AppTranslocation/" in str(bundle) or str(bundle).startswith("/Volumes/"):
        return None
    return ["/usr/bin/open", "-g", "-a", str(bundle), "--args", *command[1:]]


def mac_launch_agent(args: list[str]) -> dict[str, Any]:
    return {"Label": "com.pip.companion", "ProgramArguments": args, "RunAtLoad": True, "ProcessType": "Interactive",
            "LimitLoadToSessionType": "Aqua", "WorkingDirectory": str(paths.app_dir())}


def set_autostart(on: bool) -> None:
    if not on:
        STARTUP.unlink(missing_ok=True)
        return
    if MAC:
        import plistlib

        args = mac_login_arguments(launch_command("--background"))
        if args is None:  # the dialog waits for OK: not on the menu bar's (main) thread
            threading.Thread(target=message_box, daemon=True, args=(
                "Move Pipsphere to your Applications folder first (drag it there from the disk image), open it from "
                "there, then turn on Start at login.", True)).start()
            return
        STARTUP.parent.mkdir(parents=True, exist_ok=True)
        with STARTUP.open("wb") as f:
            plistlib.dump(mac_launch_agent(args), f)
        return
    exe, *args = launch_command("--background")
    argline = " ".join(f'"{a}"' if " " in a else a for a in args)
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{STARTUP}');"
          f"$s.TargetPath='{exe}';$s.Arguments='{argline}';$s.WorkingDirectory='{paths.app_dir()}';"
          f"$s.IconLocation='{exe if paths.FROZEN else paths.icon_path()}';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False,  # noqa: S603, S607
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


# ---- data import (repository data/ -> the packaged app's data folder) -----------------------------------------
def import_data(src: Path, dst: Path) -> str:
    """Copy an existing PIP data folder (e.g. the repository's data/) into dst. Never overwrites a database.
    Absolute paths into the old folder (meeting recordings, the chosen voice) are pointed at the new one."""
    src, dst = src.resolve(), dst.resolve()
    if not (src / "pip.db").exists():
        return f"No Pipsphere data in {src}."
    if (dst / "pip.db").exists():
        return f"{dst} already has Pipsphere data - nothing imported."
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name.startswith("pip.db") or item.name in ("logs", "gpu", "models", "webview"):
            continue
        if item.is_dir():
            shutil.copytree(item, dst / item.name, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dst / item.name)
    with sqlite3.connect(src / "pip.db") as a, sqlite3.connect(dst / "pip.db") as b:
        a.backup(b)  # consistent copy including the WAL
        old, new = str(src), str(dst)
        for (table,) in b.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            if table.endswith(("_fts", "_data", "_idx", "_docsize", "_config", "_content")):
                continue  # FTS5 shadow tables follow their content table
            for col in [r[1] for r in b.execute(f"PRAGMA table_info('{table}')") if r[2].upper() in ("TEXT", "")]:
                b.execute(f"UPDATE '{table}' SET \"{col}\" = replace(\"{col}\", ?, ?) "  # noqa: S608
                          f"WHERE instr(\"{col}\", ?) > 0", (old, new, old))
    prefs = dst / "settings.json"
    if prefs.exists():
        prefs.write_text(prefs.read_text(encoding="utf-8").replace(old.replace("\\", "\\\\"), new.replace("\\", "\\\\")),
                         encoding="utf-8")
    return f"Imported Pipsphere data from {src}."


# ---- logging -------------------------------------------------------------------------------------------------
def setup_logging() -> None:
    logs = paths.logs_dir()
    logs.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # windowed: no console streams
        sys.stdout = sys.stderr = open(logs / "console.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    h = logging.handlers.RotatingFileHandler(logs / "pip.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    from .logsafe import protect

    logging.basicConfig(level=logging.INFO, handlers=[protect(h)])


ICON_SIZES = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
APP_ID = "Pipsphere.PIP.Companion"  # Windows groups taskbar buttons by this, not by pythonw.exe (dev) or the exe


def draw_icon(size: int = 256) -> Any:
    """PIP's head on a navy tile, in the brand colours (docs/BRAND.md, ADR-049): exe, window, taskbar, tray and
    shortcut icon. tools/pip.ico is made from it: `python -m service.desktop --write-icon <file>`. Drawn at 1024 px
    and scaled to `size` (256 for the .ico, 1024 for the Mac's PNG), so the small sizes stay smooth."""
    from PIL import Image, ImageDraw

    n = 1024
    k = n / 256  # the drawing below is in a 256-unit grid
    navy, blue, white = "#1c2554", "#5b9cff", "#ffffff"
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def box(x0: float, y0: float, x1: float, y1: float) -> list[float]:
        return [x0 * k, y0 * k, x1 * k, y1 * k]

    d.rounded_rectangle(box(0, 0, 255, 255), radius=56 * k, fill=navy)  # the tile
    d.line(box(108, 82, 82, 40), fill=white, width=int(12 * k))  # antenna mast
    d.ellipse(box(62, 20, 102, 60), fill=blue, outline=white, width=int(8 * k))  # antenna ball
    d.ellipse(box(34, 66, 222, 228), fill=white)  # head
    d.rounded_rectangle(box(66, 112, 190, 182), radius=30 * k, fill=navy)  # visor
    d.rounded_rectangle(box(96, 126, 116, 168), radius=10 * k, fill=white)  # eyes
    d.rounded_rectangle(box(140, 126, 160, 168), radius=10 * k, fill=white)
    return img if size == n else img.resize((size, size), Image.Resampling.LANCZOS)


def set_app_id() -> None:
    """Own taskbar button with PIP's icon: without this, the dev app is grouped under Python's icon."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError) as e:
        log.info("app id: %s", e)


def icon_image() -> Any:
    from PIL import Image

    try:
        return Image.open(paths.icon_path())
    except OSError:
        return draw_icon()


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if sys.platform != "win32":  # as uvicorn binds: a just-closed port (TIME_WAIT, after a restart) is free
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def healthy(url: str, timeout: float = 1) -> bool:
    import httpx

    try:
        return httpx.get(url + "/api/v1/health", timeout=timeout).status_code == 200
    except httpx.HTTPError:
        return False


def wait_healthy(url: str, alive: Callable[[], bool], limit_s: float = 90) -> bool:
    """Wait until the service answers once. The first answer counts: asking again right after could time out while
    startup loads the speech model, and a restart then quit a running PIP ("did not start")."""
    deadline = time.monotonic() + limit_s
    while time.monotonic() < deadline and alive():
        if healthy(url, timeout=3):
            return True
        time.sleep(0.2)
    return False


# ---- the app ---------------------------------------------------------------------------------------------------
class DesktopApp:
    def __init__(self, background: bool, install_gpu: bool) -> None:
        self.background = background
        self.install_gpu = install_gpu
        self.window: Any = None
        self.tray: Any = None
        self.server: Any = None
        self.server_thread: threading.Thread | None = None
        self.quitting = False
        self.started = False  # the window (or browser fallback) exists
        self.visible = False  # the window is on screen: an update restarts PIP the same way (ADR-056)
        self.restart_after = False
        self.url = ""
        self.svcs: Any = None
        self.tray: Any = None

    # service
    def start_service(self) -> bool:
        import uvicorn

        from .config import get_settings
        from .main import create_app

        s = get_settings()
        self.url = f"http://127.0.0.1:{s.pip_host_port}"
        if not port_free(s.pip_host_port):
            if healthy(self.url):
                message_box("Pipsphere is already running in another copy (for example the one started from the source "
                            "folder). Quit that one from its tray icon, then open Pipsphere again.")
            else:
                message_box(f"Port {s.pip_host_port} on this computer is used by another program, so Pipsphere cannot start.\n"
                            "Close that program (or set PIP_HOST_PORT) and try again.", error=True)
            return False
        Path(s.pip_db_path).parent.mkdir(parents=True, exist_ok=True)
        app = create_app(s)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=s.pip_host_port, log_config=None))
        self.server_thread = threading.Thread(target=self.server.run, name="pip-service", daemon=True)
        self.server_thread.start()
        if not wait_healthy(self.url, self.server_thread.is_alive):
            message_box(f"Pipsphere's service did not start. Details are in\n{paths.logs_dir() / 'pip.log'}", error=True)
            return False
        svcs = app.state.services
        self.svcs = svcs
        svcs.restart_app = self.restart
        svcs.show_window = self.show_soon
        svcs.pick_folder = self.pick_folder
        svcs.updates.quit_app = self.quit  # the installer replaces PIP once it has quit (ADR-056)
        svcs.updates.window_visible = lambda: self.visible
        if self.install_gpu and not svcs.gpu_pack.installed():
            svcs.gpu_pack.start()
        log.info("Pipsphere service running at %s (data in %s)", self.url, paths.data_dir())
        return True

    def pick_folder(self, start: str = "") -> str | None:
        """The system's folder dialog over PIP's window (Settings > Meetings > recordings folder)."""
        if self.window is None:
            return None
        import webview

        kind = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
        got = self.window.create_file_dialog(kind, directory=start or "")
        return str(got[0]) if got else None

    # window
    def show(self) -> bool:
        """Bring PIP's window up and to the front. False while quitting (a new start then takes over)."""
        if self.quitting:
            return False
        if self.window is not None:
            try:
                self.window.events.loaded.wait(LOAD_WAIT_S)  # showing it while WebView2 still loads can hang for good
                self.window.show()
                self.window.restore()
                self.visible = True
                # a brief always-on-top puts it over the other windows (the click allowed it, see signal_show)
                self.window.on_top = True
                self.window.on_top = False
                return True
            except Exception as e:  # window gone: fall through to the browser
                log.info("window show failed: %s", e)
        if not self.started:  # still starting: the window it is about to make is shown, not hidden
            self.background = False
            return True
        open_in_browser(self.url)
        return True

    def show_soon(self) -> bool:
        """A second start asks for the window: answer at once (False while quitting), show it as soon as it can be."""
        if self.quitting:
            return False
        threading.Thread(target=self.show, name="pip-show", daemon=True).start()
        return True

    def _on_closing(self) -> bool:
        if self.quitting:
            return True
        self.visible = False
        threading.Thread(target=self.window.hide, daemon=True).start()  # keep running in the tray
        return False

    def _mac_app_hooks(self) -> None:
        """macOS: a click on the Dock icon brings the hidden window back, and Cmd+Q (or Quit from the Dock) quits
        PIP the same way the menu bar's Quit does - pywebview alone would only hide the window on Cmd+Q, since our
        closing handler keeps PIP running."""
        try:
            import objc
            from webview.platforms.cocoa import BrowserView
        except Exception as e:  # pragma: no cover - pywebview without Cocoa
            log.info("macOS app hooks unavailable: %s", e)
            return
        app = self

        def reopen(_self: Any, _nsapp: Any, _visible: bool) -> bool:
            app.show()
            return True

        def should_terminate(_self: Any, _nsapp: Any) -> int:
            if app.quitting:
                return 1  # NSTerminateNow
            threading.Thread(target=app.quit, daemon=True).start()  # tidy shutdown: board port, server thread
            return 0  # NSTerminateCancel: webview.start() returns once the window is gone

        try:
            term_sig = BrowserView.AppDelegate.applicationShouldTerminate_.signature  # keep pywebview's own types
            objc.classAddMethods(BrowserView.AppDelegate, [
                objc.selector(reopen, selector=b"applicationShouldHandleReopen:hasVisibleWindows:", signature=b"Z@:@Z"),
                objc.selector(should_terminate, selector=b"applicationShouldTerminate:", signature=term_sig),
            ])
        except Exception as e:  # never cost PIP its window over a convenience
            log.warning("macOS app hooks not installed: %s", e)

    # tray
    def start_tray(self) -> None:
        import pystray

        def rec() -> Any:
            return self.svcs.pc_recorder if self.svcs is not None else None

        def record(*_: Any) -> None:  # a meeting on this PC: the default microphone + the PC's sound
            r = rec()
            if r is None:
                return
            try:
                if r.active:
                    r.stop()
                else:
                    r.start(None, True, "")
            except Exception as e:
                message_box(f"Pipsphere couldn't record on this computer: {e}", error=True)
            self.tray.update_menu()

        def pause(*_: Any) -> None:
            r = rec()
            if r is not None and r.active:
                r.pause(not r.paused)
                self.tray.update_menu()

        menu = pystray.Menu(
            pystray.MenuItem("Open Pipsphere", lambda *_: self.show(), default=True),
            pystray.MenuItem(lambda _: "Stop recording" if (rec() and rec().active) else "Record a meeting", record),
            pystray.MenuItem(lambda _: "Resume recording" if (rec() and rec().paused) else "Pause recording", pause,
                             visible=lambda _: bool(rec() and rec().active)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(AUTOSTART_LABEL, lambda *_: (set_autostart(not autostart_enabled()), self.tray.update_menu()),
                             checked=lambda _: autostart_enabled()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Pipsphere", lambda *_: self.quit()),
        )
        self.tray = pystray.Icon("pip", icon_image(), APP_NAME, menu)
        if MAC:
            # AppKit lives on the main thread, whose run loop pywebview owns: the menu bar icon joins that loop
            # (run_detached) and every later menu update is handed to it.
            from PyObjCTools import AppHelper

            self.tray.run_detached()
            raw_update = self.tray.update_menu
            self.tray.update_menu = lambda: AppHelper.callAfter(raw_update)  # type: ignore[method-assign]
        else:
            threading.Thread(target=self.tray.run, name="pip-tray", daemon=True).start()

        def follow() -> None:  # a recording started or stopped in the app: the tray menu follows
            seen = None
            while not self.quitting:
                r = rec()
                now = (r.active, r.paused) if r is not None else None
                if now != seen:
                    seen = now
                    try:
                        self.tray.update_menu()
                    except Exception:  # tray not up yet
                        seen = None
                time.sleep(1.5)
        threading.Thread(target=follow, name="pip-tray-rec", daemon=True).start()

    def quit(self) -> None:
        self.quitting = True
        if self.server is not None:
            self.server.should_exit = True
        if self.tray is not None:
            self.tray.stop()
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception as e:
                log.info("window destroy: %s", e)

    def restart(self) -> None:
        self.restart_after = True
        threading.Timer(0.3, self.quit).start()  # let the HTTP reply go out first

    def run(self) -> int:
        if not self.start_service():
            return 1
        self.start_tray()
        start = self.url + ("/settings" if self.install_gpu else "/")
        try:
            import webview

            from .clipboard import WindowBridge  # right-click Paste/Copy in the window (ADR-068)

            self.window = webview.create_window("Pipsphere", start, width=1440, height=900, min_size=(900, 600),
                                                hidden=self.background, background_color="#f5f7fb",
                                                # select and copy meeting text, answers, notes (ADR-068)
                                                text_select=True, js_api=WindowBridge())
            self.window.events.closing += self._on_closing
            self.visible = not self.background
            if MAC:
                self._mac_app_hooks()
            self.started = True
            icon = paths.icon_path()  # the window (and so the taskbar button) gets PIP's icon, not Python's
            webview.start(private_mode=False, storage_path=str(paths.data_dir() / "webview"),
                          icon=str(icon) if icon.is_file() else None)
        except Exception as e:  # no WebView2 runtime: browser window + tray
            log.warning("app window unavailable (%s) - using the browser", e)
            self.window = None
            self.started = True
            if not self.background:
                open_in_browser(start)
            while not self.quitting:
                time.sleep(0.5)
        if not self.quitting:  # window closed by the system
            self.quit()
        if self.server_thread is not None:
            self.server_thread.join(timeout=8)  # let uvicorn close the board's port cleanly
        if self.restart_after:
            subprocess.Popen(launch_command("--after", str(os.getpid())), close_fds=True)  # noqa: S603
        return 0


def open_in_browser(url: str) -> None:
    for exe in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if Path(exe).exists():
            subprocess.Popen([exe, f"--app={url}", "--window-size=1440,900"])  # noqa: S603
            return
    import webbrowser

    webbrowser.open(url)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="Pipsphere")
    ap.add_argument("--background", action="store_true", help="start in the tray without showing the window")
    ap.add_argument("--install-gpu", action="store_true", help="download the GPU speech pack after starting")
    ap.add_argument("--import-data", metavar="FOLDER", help="copy an existing Pipsphere data folder in (first run only)")
    ap.add_argument("--mcp", action="store_true", help="run Pipsphere's MCP server over stdio (for AI assistants)")
    ap.add_argument("--after", type=int, default=0, help=argparse.SUPPRESS)  # restart: wait for this PID to exit
    ap.add_argument("--updated", action="store_true", help=argparse.SUPPRESS)  # started by the update installer (ADR-056)
    ap.add_argument("--write-icon", metavar="FILE", help=argparse.SUPPRESS)  # build: tools/pip.ico
    a = ap.parse_args(argv)
    if a.mcp:  # an AI assistant started us: talk MCP on stdin/stdout, no window, no tray (PIP must be running)
        from .mcp_stdio import main as mcp_main

        mcp_main()
        return 0
    if a.write_icon:
        if a.write_icon.lower().endswith(".png"):  # macOS app icon (PyInstaller turns it into .icns)
            draw_icon(1024).save(a.write_icon)
        else:
            draw_icon().save(a.write_icon, sizes=ICON_SIZES)
        return 0
    setup_logging()
    set_app_id()
    if a.after:
        wait_for_exit(a.after)
    if a.import_data:
        msg = import_data(Path(a.import_data), paths.data_dir())
        log.info(msg)
        message_box(msg)
    inst: Instance | PosixInstance = Instance() if sys.platform == "win32" else PosixInstance()
    try:
        if not inst.open_or_show():  # PIP is already running: its window is up
            return 0
    except TimeoutError:
        message_box("Pipsphere is still closing. Wait a few seconds, then open it again.")
        return 1
    keep_old_autostart()
    app = DesktopApp(background=a.background, install_gpu=a.install_gpu)
    inst.watch_show(app.show_soon)
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
