"""The OS clipboard, for the app window's right-click Paste and Copy (ADR-068).

The page in PIP's window cannot rely on the browser clipboard (WebView2 asks for a permission pywebview does not
grant), so the window gets a tiny bridge (`WindowBridge`, pywebview `js_api`) that reads and writes plain text here.
It exists only inside PIP's own window: there is no HTTP route, so a connected app or another machine can never
read the clipboard. Windows: the Win32 clipboard (CF_UNICODETEXT); macOS: pbpaste / pbcopy; elsewhere: nothing."""
from __future__ import annotations

import subprocess
import sys
import time

MAX_CHARS = 100_000   # a paste larger than this is cut (an Ask box or a title has no use for more)
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _win_open() -> bool:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    for _ in range(10):  # another program may hold it for a moment
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def read_text() -> str:
    """The clipboard's text ("" when it holds none or cannot be read)."""
    if sys.platform == "darwin":
        try:
            return subprocess.run(["pbpaste"], capture_output=True, timeout=3, check=False).stdout.decode(
                "utf-8", "replace")[:MAX_CHARS]
        except (OSError, subprocess.SubprocessError):
            return ""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not _win_open():
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)[:MAX_CHARS]
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def write_text(text: str) -> bool:
    """Put plain text on the clipboard; False when it could not."""
    text = str(text)[:MAX_CHARS]
    if sys.platform == "darwin":
        try:
            return subprocess.run(["pbcopy"], input=text.encode("utf-8"), timeout=3, check=False).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    if not _win_open():
        return False
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            return False
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            kernel32.GlobalFree(handle)
            return False
        ctypes.memmove(ptr, data, size)
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)  # the clipboard did not take it: still ours to free
            return False
        return True
    finally:
        user32.CloseClipboard()


class WindowBridge:
    """What the page in PIP's window may call (`window.pywebview.api.*`): plain-text clipboard, nothing else."""

    def clipboard_text(self) -> str:
        return read_text()

    def clipboard_set(self, text: str) -> bool:
        return write_text(text)
