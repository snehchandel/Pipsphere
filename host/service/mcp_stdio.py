"""PIP's MCP server over stdio, for AI assistants that start a command (Claude Desktop and others).

    python -m service.mcp_stdio            (from host/, the repo)
    Pipsphere.exe --mcp                          (the packaged app)

PIP itself must be running; every tool goes to its API on 127.0.0.1. Set PIP_MCP_KEY to a connected-app key to
limit what the assistant may do (Settings > Connections); without it the assistant has the desktop app's rights."""
from __future__ import annotations

import io
import os
import sys

from .config import get_settings
from .mcp_server import build, http_client


def _std_streams() -> None:
    """The packaged Pipsphere.exe is a windowed app: Python may leave sys.stdin/stdout as None even when the assistant
    gave it pipes. Open them from the inherited handles."""
    for name, fd, mode in (("stdin", 0, "r"), ("stdout", 1, "w")):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, io.TextIOWrapper(os.fdopen(fd, mode + "b", buffering=0), encoding="utf-8",
                                                    write_through=True))
            except OSError:
                raise SystemExit("Pipsphere --mcp needs stdin/stdout pipes (start it from an MCP client)") from None


def main() -> None:
    _std_streams()
    port = get_settings().pip_host_port
    build(http_client(f"http://127.0.0.1:{port}", os.environ.get("PIP_MCP_KEY", ""))).run("stdio")


if __name__ == "__main__":
    main()
