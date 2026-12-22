"""REST: the spoken day summary (daily/) and the Kokoro voice it can use (speech/kokoro.py).

Closed to connected apps' keys (access/apps.py RULES): it speaks out loud in the user's room."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .routes_core import svc

router = APIRouter(prefix="/api/v1")


@router.get("/daily-summary")
def daily_summary(req: Request, preview: bool = True) -> dict[str, Any]:
    """The summary being read (or the last one) and, with preview, what would be said right now."""
    s = svc(req)
    out: dict[str, Any] = {"session": s.daily.snapshot(), "settings": s.daily.settings(),
                           "history": s.daily.history()}
    if preview:
        out["preview"] = s.daily.preview()
    return out


class StartIn(BaseModel):
    output: Literal["auto", "pip", "pc"] | None = None
    ask: bool | None = None


@router.post("/daily-summary/start")
async def start_summary(req: Request, body: StartIn | None = None) -> dict[str, Any]:
    body = body or StartIn()
    try:
        return svc(req).daily.start(body.output, body.ask, source="app")
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


class ForgetChatIn(BaseModel):
    id: str = Field(min_length=1, max_length=80)


@router.post("/daily-summary/history/delete")
def forget_history(body: ForgetChatIn, req: Request) -> dict[str, bool]:
    svc(req).daily.forget(body.id)
    return {"ok": True}


@router.post("/daily-summary/stop")
def stop_summary(req: Request) -> dict[str, Any]:
    s = svc(req)
    s.daily.stop()
    return s.daily.snapshot()


class AnswerIn(BaseModel):
    text: str | None = Field(default=None, max_length=200)  # what the user said/typed ("Friday at 10")
    action: Literal["reminder", "task", "park", "dismiss", "skip", "stop"] | None = None  # or a button
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")


@router.post("/daily-summary/answer")
def answer(body: AnswerIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if body.action:
        ok = s.daily.decide(body.action, body.date, body.time)
    elif body.text:
        ok = s.daily.answer_text(body.text, source="app")
    else:
        raise HTTPException(422, "give text or an action")
    if not ok:
        raise HTTPException(409, "no question is waiting for an answer")
    return {"ok": True}


class DailySettingsIn(BaseModel):
    voice: str | None = Field(default=None, max_length=80)  # "" = PIP's voice, a Piper voice or "kokoro:<voice>"
    output: Literal["auto", "pip", "pc"] | None = None  # auto = PIP's speaker and mic whenever PIP is connected
    time: str | None = Field(default=None, pattern=r"^(\d{2}:\d{2})?$")  # "" = only when asked
    ask_actions: bool | None = None


@router.put("/settings/daily-summary")
def set_daily_settings(body: DailySettingsIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if body.voice and not body.voice.startswith("kokoro:") and body.voice not in s.tts.voices():
        raise HTTPException(404, "voice not found")
    if body.time:
        h, m = int(body.time[:2]), int(body.time[3:])
        if h > 23 or m > 59:
            raise HTTPException(422, "time must be HH:MM")
    s.settings.save_prefs(daily_summary_voice=body.voice, daily_summary_output=body.output,
                          daily_summary_time=body.time, daily_summary_ask=body.ask_actions)
    return s.daily.settings()


@router.get("/settings/voices")
def voices(req: Request) -> dict[str, Any]:
    """Every voice PIP can speak with: Piper voices in data/voices and Kokoro's (when set up)."""
    s = svc(req)
    return {"piper": s.tts.voices(), "kokoro": s.tts.kokoro.status()}


@router.post("/settings/kokoro/download")
def kokoro_download(req: Request) -> dict[str, Any]:
    s = svc(req)
    k = s.tts.kokoro
    if k.files_ok:
        raise HTTPException(409, "Kokoro's model files are already here")
    s.db.log("INFO", "settings", "Kokoro voice download started")
    k.download(lambda err: s.hub.publish("kokoro_updated", k.status()))
    return k.status()


@router.get("/speech/sample.wav")
def sample(req: Request, voice: str = "", text: str = "Hi, I'm Pipsphere. Here's how your day went.") -> Response:
    """Hear a voice before choosing it (any engine), at its own sample rate. "" = PIP's voice."""
    import io
    import wave

    s = svc(req)
    if not s.tts.can_speak(voice if voice.startswith("kokoro:") else None) or (
            voice and not voice.startswith("kokoro:") and voice not in s.tts.voices()):
        raise HTTPException(409, "that voice isn't available")
    pcm, rate = s.tts.synthesize_native(text[:300], voice or None)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return Response(out.getvalue(), media_type="audio/wav", headers={"Cache-Control": "no-store"})
