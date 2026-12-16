"""Receiving an uploaded file (the raw request body) into a temporary file.

A phone on mobile data can lose its connection halfway through an upload. The partial file must not stay behind in
the temp folder, so every way out except success removes it: too large, empty, or the connection dropped."""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import HTTPException, Request


def safe_suffix(filename: str) -> str:
    return "".join(c for c in Path(filename).suffix[:8] if c.isalnum() or c == ".") or ".bin"


async def receive_to_temp(req: Request, filename: str, max_bytes: int, too_big: str, empty: str) -> Path:
    """The body in a temp file (the caller deletes it when done). 413 too big, 422 empty; a dropped connection
    (ClientDisconnect) is re-raised after the partial file is gone."""
    fd = tempfile.NamedTemporaryFile(delete=False, suffix=safe_suffix(filename))  # noqa: SIM115
    path = Path(fd.name)
    size = 0
    try:
        with fd:
            async for chunk in req.stream():
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(413, too_big)
                fd.write(chunk)
        if size == 0:
            raise HTTPException(422, empty)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path
