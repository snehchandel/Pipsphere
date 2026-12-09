"""Show a folder, or one file selected in its folder, in Explorer (Windows) or Finder (macOS) - ADR-060."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def reveal_command(target: Path, select: bool, platform: str | None = None) -> list[str] | None:
    """The command for this system. None = Windows opening a folder, which os.startfile does."""
    plat = platform or sys.platform
    if plat == "win32":
        return ["explorer", "/select,", str(target)] if select else None
    if plat == "darwin":
        return ["open", "-R", str(target)] if select else ["open", str(target)]
    return ["xdg-open", str(target.parent if select else target)]


def show_in_file_manager(target: Path, select: bool = False) -> None:
    cmd = reveal_command(target, select)
    if cmd is None:
        os.startfile(str(target))  # type: ignore[attr-defined]  # noqa: S606 - Windows only, a folder we own
        return
    subprocess.Popen(cmd)  # noqa: S603 - fixed programs, a path PIP owns
