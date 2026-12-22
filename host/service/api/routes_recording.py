"""REST + WebSocket: record a meeting on this PC, or stream one from a phone or app (ADR-043, docs/API.md)."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from ..capture.pc import choose_mic, level_check, list_sources
from .routes_core import svc

router = APIRouter(prefix="/api/v1")
ws_router = APIRouter()


class StartIn(BaseModel):
    source: str = Field(default="pc", pattern="^pc$")
    mic: str | None = Field(default=None, max_length=300)  # a microphone id from /recording/sources; None = default
    system_audio: bool = True   # also record what the PC plays (the other side of a call), on its own track
    title: str = Field(default="", max_length=80)


class DefaultMicIn(BaseModel):
    mic: str = Field(default="pip", max_length=300)  # "pip", a microphone id from /recording/sources, "" = system default


def default_mic_pref(s: Any) -> str:
    """prefs `default_mic`: PIP unless the user picked one of this PC's microphones."""
    v = s.settings.prefs().get("default_mic")
    return "pip" if v is None else str(v)


@router.get("/recording/sources")
async def sources(req: Request) -> dict[str, Any]:
    """What can record a meeting: this PC's microphones and sound, the PIP board, phones and apps streaming now,
    and the app's default microphone (`default_mic`: the setting; `default_now`: what it means right now)."""
    s = svc(req)
    out = await asyncio.to_thread(list_sources)
    out["pip"] = {"connected": bool(s.link.linked), "how": "Hold KEY on PIP, pick Meeting, then hold KEY again to start."}
    out["recording"] = _now(req)
    out["default_mic"] = default_mic_pref(s)
    out["default_now"] = choose_mic(out["default_mic"], bool(s.link.linked), out["microphones"])
    return out


@router.put("/recording/default-mic")
def set_default_mic(body: DefaultMicIn, req: Request) -> dict[str, Any]:
    """The app's microphone for notes and new recordings: "pip" (when connected; otherwise this PC's) or a PC mic."""
    svc(req).settings.save_prefs(default_mic=body.mic)
    return {"default_mic": body.mic}


def _now(req: Request) -> dict[str, Any]:
    s = svc(req)
    return {"pc": s.pc_recorder.status(), "streams": s.streams.all(),
            "pip": [m for m in s.meetings.recording() if m.get("source") == "DEVICE"]}


@router.get("/recording/level")
async def mic_level(req: Request, mic: str | None = None, seconds: float = 1.5) -> dict[str, Any]:
    """Listen to a microphone for ~1.5 s (nothing is kept) and say how loud it is: "silent", "quiet" or "good"."""
    if svc(req).pc_recorder.active:
        raise HTTPException(409, "a recording is running - its levels are in /recording")
    try:
        return await asyncio.to_thread(level_check, mic, seconds)
    except Exception as e:
        raise HTTPException(503, f"Couldn't open that microphone: {e}") from e


@router.get("/recording")
def recording(req: Request) -> dict[str, Any]:
    """Everything recording right now (this PC, phones and apps, the PIP board)."""
    return _now(req)


@router.post("/recording/start")
async def start(body: StartIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    try:
        mid = await asyncio.to_thread(s.pc_recorder.start, body.mic, body.system_audio, body.title)
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    except Exception as e:  # no microphone, audio service down
        raise HTTPException(503, f"Couldn't start recording on this computer: {e}") from e
    return {"meeting_id": mid, **s.pc_recorder.status()}


def _pc_call(req: Request, fn: str, *args: Any) -> dict[str, Any]:
    try:
        return getattr(svc(req).pc_recorder, fn)(*args)  # type: ignore[no-any-return]
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/recording/pause")
def pause(req: Request) -> dict[str, Any]:
    return _pc_call(req, "pause", True)


@router.post("/recording/resume")
def resume(req: Request) -> dict[str, Any]:
    return _pc_call(req, "pause", False)


@router.post("/recording/stop")
async def stop(req: Request) -> dict[str, Any]:
    s = svc(req)
    mid = await asyncio.to_thread(s.pc_recorder.stop)
    if mid is None:
        raise HTTPException(409, "nothing is recording on this computer")
    return {"meeting_id": mid, "queued": True}


@ws_router.websocket("/ws/record")
async def record_ws(ws: WebSocket) -> None:
    """A phone or app streams a meeting: JSON control messages + binary audio (docs/API.md, "Streaming")."""
    s = ws.app.state.services
    key = ws.scope.get("state", {}).get("app_key")
    name = key.name if key else "This PC"
    source = "PHONE" if key and key.kind == "phone" else "APP"
    await ws.accept()
    sess = None
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                if sess is None:
                    await ws.send_json({"type": "error", "detail": "send {\"type\": \"start\"} first"})
                    continue
                s.streams.data(sess, msg["bytes"])
                continue
            try:
                ctl = json.loads(msg.get("text") or "{}")
            except ValueError:
                await ws.send_json({"type": "error", "detail": "control messages are JSON"})
                continue
            kind = ctl.get("type")
            if kind == "start" and sess is None:
                try:
                    sess = s.streams.open(name, source, str(ctl.get("title") or "")[:80], str(ctl.get("format") or "pcm16"),
                                          int(ctl.get("rate") or 16000))
                except (ValueError, TypeError) as e:
                    await ws.send_json({"type": "error", "detail": str(e)})
                    continue
                await ws.send_json({"type": "started", "meeting_id": sess.mid})
            elif kind == "resume_meeting" and sess is None:
                sess = s.streams.resume(str(ctl.get("meeting_id") or ""))
                await ws.send_json({"type": "resumed", "meeting_id": sess.mid, "seconds": round(sess.samples / 16000, 1)}
                                   if sess else {"type": "error", "detail": "that meeting isn't recording any more"})
            elif kind in ("pause", "resume") and sess is not None:
                s.streams.pause(sess, kind == "pause")
                await ws.send_json({"type": "paused" if kind == "pause" else "resumed", "meeting_id": sess.mid})
            elif kind == "stop" and sess is not None:
                mid = await asyncio.to_thread(s.streams.stop, sess)
                sess = None
                await ws.send_json({"type": "stopped", "meeting_id": mid})
            elif kind == "status":
                await ws.send_json({"type": "status", **(s.streams.status(sess) if sess else {"active": False})})
            else:
                await ws.send_json({"type": "error", "detail": f"unexpected message {kind!r}"})
    except WebSocketDisconnect:
        pass
    finally:
        if sess is not None:
            s.streams.disconnected(sess)
