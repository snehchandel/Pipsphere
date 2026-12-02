"""PIP desktop app (ADR-034): PIP.exe when packaged, `pythonw tools/pip_tray.pyw` from the repository.

Starts the host service in-process, shows the companion app in its own WebView2 window and sits in the tray:
  Open PIP · Start with Windows · Quit PIP
Closing the window only hides it; PIP keeps running (alarms, the board link) until Quit.

  PIP.exe [--background] [--install-gpu] [--import-data <old data folder>]
"""
from __future__ import annotations

import argparse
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

APP_NAME = "PIP Companion"
# Per port, so a second PIP on another port (the build smoke test, PIP_HOST_PORT) is not taken for this one.
_PORT = os.environ.get("PIP_HOST_PORT", "18421").strip()
MUTEX_NAME = f"Local\\PIPCompanion.{_PORT}.Instance"
SHOW_EVENT = f"Local\\PIPCompanion.{_PORT}.Show"
SHOWN_EVENT = f"Local\\PIPCompanion.{_PORT}.Shown"  # the running PIP's answer: "my window is up"
ACK_WAIT_S = 4.0       # a running PIP answers within this; silence = it is quitting
EXIT_WAIT_S = 30.0     # then wait this long for it to finish quitting (measured ~9 s) and start in its place
log = logging.getLogger("pip.desktop")


# ---- Windows helpers ---------------------------------------------------------------------------------------
def message_box(text: str, error: bool = False) -> None:
    log.warning("message: %s", text)
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(0, text, APP_NAME, 0x10 if error else 0x40)  # type: ignore[attr-defined]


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
                raise TimeoutError("PIP is still closing")
            log.info("the running PIP did not answer (quitting?) - waiting to start in its place")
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


STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/PIP Companion.lnk"


def set_autostart(on: bool) -> None:
    if not on:
        STARTUP.unlink(missing_ok=True)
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
        return f"No PIP data in {src}."
    if (dst / "pip.db").exists():
        return f"{dst} already has PIP data - nothing imported."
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
    return f"Imported PIP data from {src}."


# ---- logging -------------------------------------------------------------------------------------------------
def setup_logging() -> None:
    logs = paths.logs_dir()
    logs.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # windowed: no console streams
        sys.stdout = sys.stderr = open(logs / "console.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    h = logging.handlers.RotatingFileHandler(logs / "pip.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])


ICON_SIZES = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
APP_ID = "Pipsphere.PIP.Companion"  # Windows groups taskbar buttons by this, not by pythonw.exe (dev) or PIP.exe


def draw_icon() -> Any:
    """PIP's head on a navy tile, in the brand colours (docs/BRAND.md, ADR-049): exe, window, taskbar, tray and
    shortcut icon. tools/pip.ico is made from it: `python -m service.desktop --write-icon <file>`. Drawn at 1024 px
    and scaled down, so the small sizes stay smooth."""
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
    return img.resize((256, 256), Image.Resampling.LANCZOS)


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
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def healthy(url: str) -> bool:
    import httpx

    try:
        return httpx.get(url + "/api/v1/health", timeout=1).status_code == 200
    except httpx.HTTPError:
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
                message_box("PIP is already running in another copy (for example the one started from the source "
                            "folder). Quit that one from its tray icon, then open PIP again.")
            else:
                message_box(f"Port {s.pip_host_port} on this PC is used by another program, so PIP cannot start.\n"
                            "Close that program (or set PIP_HOST_PORT) and try again.", error=True)
            return False
        Path(s.pip_db_path).parent.mkdir(parents=True, exist_ok=True)
        app = create_app(s)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=s.pip_host_port, log_config=None))
        self.server_thread = threading.Thread(target=self.server.run, name="pip-service", daemon=True)
        self.server_thread.start()
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and self.server_thread.is_alive():
            if healthy(self.url):
                break
            time.sleep(0.2)
        if not healthy(self.url):
            message_box(f"PIP's service did not start. Details are in\n{paths.logs_dir() / 'pip.log'}", error=True)
            return False
        svcs = app.state.services
        self.svcs = svcs
        svcs.restart_app = self.restart
        svcs.pick_folder = self.pick_folder
        if self.install_gpu and not svcs.gpu_pack.installed():
            svcs.gpu_pack.start()
        log.info("PIP service running at %s (data in %s)", self.url, paths.data_dir())
        return True

    def pick_folder(self, start: str = "") -> str | None:
        """Windows' folder dialog over PIP's window (Settings > Meetings > recordings folder)."""
        if self.window is None:
            return None
        import webview

        got = self.window.create_file_dialog(webview.FOLDER_DIALOG, directory=start or "")
        return str(got[0]) if got else None

    # window
    def show(self) -> bool:
        """Bring PIP's window up and to the front. False while quitting (a new start then takes over)."""
        if self.quitting:
            return False
        if self.window is not None:
            try:
                self.window.show()
                self.window.restore()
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

    def _on_closing(self) -> bool:
        if self.quitting:
            return True
        threading.Thread(target=self.window.hide, daemon=True).start()  # keep running in the tray
        return False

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
                message_box(f"PIP couldn't record on this PC: {e}", error=True)
            self.tray.update_menu()

        def pause(*_: Any) -> None:
            r = rec()
            if r is not None and r.active:
                r.pause(not r.paused)
                self.tray.update_menu()

        menu = pystray.Menu(
            pystray.MenuItem("Open PIP", lambda *_: self.show(), default=True),
            pystray.MenuItem(lambda _: "Stop recording" if (rec() and rec().active) else "Record a meeting on this PC", record),
            pystray.MenuItem(lambda _: "Resume recording" if (rec() and rec().paused) else "Pause recording", pause,
                             visible=lambda _: bool(rec() and rec().active)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Start with Windows", lambda *_: (set_autostart(not STARTUP.exists()), self.tray.update_menu()),
                             checked=lambda _: STARTUP.exists()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit PIP", lambda *_: self.quit()),
        )
        self.tray = pystray.Icon("pip", icon_image(), APP_NAME, menu)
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

            self.window = webview.create_window("PIP", start, width=1440, height=900, min_size=(900, 600),
                                                hidden=self.background, background_color="#f5f7fb")
            self.window.events.closing += self._on_closing
            self.started = True
            icon = paths.icon_path()  # the window (and so the taskbar button) gets PIP's icon, not Python's
            webview.start(private_mode=False, storage_path=str(paths.data_dir() / "webview"),
                          icon=str(icon) if icon.is_file() else None)
        except Exception as e:  # no WebView2 runtime: browser window + tray
            log.warning("WebView2 window unavailable (%s) - using the browser", e)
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
    ap = argparse.ArgumentParser(prog="PIP")
    ap.add_argument("--background", action="store_true", help="start in the tray without showing the window")
    ap.add_argument("--install-gpu", action="store_true", help="download the GPU speech pack after starting")
    ap.add_argument("--import-data", metavar="FOLDER", help="copy an existing PIP data folder in (first run only)")
    ap.add_argument("--mcp", action="store_true", help="run PIP's MCP server over stdio (for AI assistants)")
    ap.add_argument("--after", type=int, default=0, help=argparse.SUPPRESS)  # restart: wait for this PID to exit
    ap.add_argument("--write-icon", metavar="FILE", help=argparse.SUPPRESS)  # build: tools/pip.ico
    a = ap.parse_args(argv)
    if a.mcp:  # an AI assistant started us: talk MCP on stdin/stdout, no window, no tray (PIP must be running)
        from .mcp_stdio import main as mcp_main

        mcp_main()
        return 0
    if a.write_icon:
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
    inst = Instance()
    try:
        if not inst.open_or_show():  # PIP is already running: its window is up
            return 0
    except TimeoutError:
        message_box("PIP is still closing. Wait a few seconds, then open it again.")
        return 1
    app = DesktopApp(background=a.background, install_gpu=a.install_gpu)
    inst.watch_show(app.show)
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
