"""PyInstaller entry point of Pipsphere.exe (tools/pip.spec) - the desktop app in service/desktop.py."""
from __future__ import annotations

import multiprocessing
import sys

if __name__ == "__main__":
    if sys.argv[1:2] == ["--piper"]:  # the separately downloaded voice program (speech/piper_launch.py), not the app
        from service.speech.piper_launch import main as run_piper

        run_piper(sys.argv[2:])
        raise SystemExit(0)
    from service.desktop import main

    multiprocessing.freeze_support()
    raise SystemExit(main())
