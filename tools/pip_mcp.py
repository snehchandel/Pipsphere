"""Pipsphere's MCP server over stdio, from the repository (the packaged app uses `Pipsphere.exe --mcp`).

Claude Desktop config:  {"mcpServers": {"pip": {"command": "<repo>\\.venv\\Scripts\\python.exe",
                                                 "args": ["<repo>\tools\\pip_mcp.py"]}}}
PIP must be running. PIP_MCP_KEY (optional) limits the assistant to one connected app's permissions."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

from service.mcp_stdio import main

if __name__ == "__main__":
    main()
