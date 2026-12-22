"""REST: dashboard settings - Kimi API key (OS keyring), Piper voice, speech status and voice tests.

The key is write-only over the API: responses only ever reveal whether it is set and its last 4 chars."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..speech.kokoro import ENGLISH as KOKORO_VOICES
from ..speech.tts import NO_VOICE
from .routes_core import svc

router = APIRouter(prefix="/api/v1")


def _hint(key: str) -> str:
    return f"…{key[-4:]}" if len(key) >= 8 else ""


@router.get("/settings")
def settings(req: Request) -> dict[str, Any]:
    s = svc(req)
    key = s.settings.api_key()
    return {"planner_mode": s.planner_mode, "kimi_model": s.settings.moonshot_model if key else None,
            "api_key": {"configured": bool(key), "source": s.settings.api_key_source(), "hint": _hint(key),
                        "editable": s.settings.api_key_source() != "env" and s.settings.pip_use_keyring},
            "stt": s.stt.status, "stt_ready": s.stt._model is not None, "stt_loading": s.stt.loading,
            "tts": s.tts.status, "tts_enabled": s.tts.enabled,
            "piper_voice": s.tts.voice_path.stem if s.tts.voice_path else None,
            "voices": [p.stem for p in sorted(Path(s.settings.pip_voices_dir).glob("*.onnx"))],
            "speech_voice": s.tts.default_voice or (s.tts.voice_path.stem if s.tts.voice_path else None),
            "kokoro_voices": [f"kokoro:{v}" for v in KOKORO_VOICES] if s.tts.kokoro.ready else [],
            "alarm_voice_female": s.alarm_voice("female"), "alarm_voice_male": s.alarm_voice("male"),
            "timezone": s.settings.pip_timezone, "transport_setting": s.settings.pip_transport,
            "host_port": s.settings.pip_host_port,
            "privacy": ("Typed and spoken brain dumps are sent to Moonshot (Kimi) for planning."
                        if key else "Planning runs fully on this computer (Local Rule Engine). Nothing leaves it."),
            "missed_alarms": s.alarm_scheduler.missed[-10:]}


class KeyIn(BaseModel):
    key: str = Field(min_length=10, max_length=300)


@router.put("/settings/api-key")
def set_key(body: KeyIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if s.settings.api_key_source() == "env":
        raise HTTPException(409, "MOONSHOT_API_KEY is set in .env, which takes priority - remove it there first")
    try:
        s.settings.set_api_key(body.key.strip())
    except Exception as e:
        raise HTTPException(500, f"could not store the key securely: {type(e).__name__}") from None
    s.db.log("INFO", "settings", "Kimi API key updated (stored in OS keyring)")
    s.hub.publish("state_updated", {"settings": True})
    return settings(req)


@router.delete("/settings/api-key")
def delete_key(req: Request) -> dict[str, Any]:
    s = svc(req)
    if s.settings.api_key_source() == "env":
        raise HTTPException(409, "the key comes from .env; remove it there")
    s.settings.set_api_key(None)
    s.db.log("INFO", "settings", "Kimi API key removed")
    return settings(req)


class KeyTestIn(BaseModel):
    key: str | None = None  # test a candidate before saving; default = the stored key


@router.post("/settings/api-key/test")
def test_key(body: KeyTestIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    key = (body.key or "").strip() or s.settings.api_key()
    if not key:
        return {"ok": False, "detail": "No key saved yet."}
    try:
        r = httpx.get(f"{s.settings.moonshot_base_url.rstrip('/')}/models",
                      headers={"Authorization": f"Bearer {key}"}, timeout=15)
    except httpx.HTTPError as e:
        return {"ok": False, "detail": f"Could not reach Moonshot: {type(e).__name__}"}
    if r.status_code == 200:
        models = [m.get("id") for m in r.json().get("data", [])]
        has = s.settings.moonshot_model in models
        return {"ok": True, "detail": f"Key works. {len(models)} models available"
                + ("" if has else f"; note: {s.settings.moonshot_model} not listed")}
    return {"ok": False, "detail": "Moonshot rejected the key (401)." if r.status_code == 401 else
            f"Moonshot answered HTTP {r.status_code}."}


def _voice_ok(s: Any, name: str) -> bool:
    if name.startswith("kokoro:"):
        return s.tts.kokoro.ready and name.split(":", 1)[1] in KOKORO_VOICES
    return (Path(s.settings.pip_voices_dir) / f"{name}.onnx").exists()


class PrefsIn(BaseModel):
    piper_voice: str | None = None
    speech_voice: str | None = None  # PIP's voice for everything it says: a Piper voice or "kokoro:<voice>"
    alarm_voice_female: str | None = None  # voice used when you ask for "a lady's voice" wake-up
    alarm_voice_male: str | None = None


@router.put("/settings/preferences")
def set_prefs(body: PrefsIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if body.piper_voice is not None:
        path = Path(s.settings.pip_voices_dir) / f"{body.piper_voice}.onnx"
        if not path.exists():
            raise HTTPException(404, "voice not found in data/voices")
        s.settings.save_prefs(piper_voice=str(path))
        s.tts.set_voice(str(path))
    if body.speech_voice is not None:
        if not _voice_ok(s, body.speech_voice):
            raise HTTPException(404, "voice not available")
        if body.speech_voice.startswith("kokoro:"):
            s.settings.save_prefs(speech_voice=body.speech_voice)
            s.tts.default_voice = body.speech_voice
        else:
            path = Path(s.settings.pip_voices_dir) / f"{body.speech_voice}.onnx"
            s.settings.save_prefs(speech_voice="", piper_voice=str(path))
            s.tts.default_voice = ""
            s.tts.set_voice(str(path))
    for key in ("alarm_voice_female", "alarm_voice_male"):
        name = getattr(body, key)
        if name is not None:
            if not _voice_ok(s, name):
                raise HTTPException(404, "voice not available")
            s.settings.save_prefs(**{key: name})
    return settings(req)


class VocabularyIn(BaseModel):
    words: list[str] = Field(max_length=200)


@router.get("/settings/vocabulary")
def get_vocabulary(req: Request) -> dict[str, list[str]]:
    return {"words": svc(req).vocabulary()}


@router.put("/settings/vocabulary")
def put_vocabulary(body: VocabularyIn, req: Request) -> dict[str, list[str]]:
    """Names and acronyms you use (OKR, Kubernetes, Priya...): Whisper hears them better, Kimi fixes near-misses."""
    return {"words": svc(req).set_vocabulary(body.words)}


@router.post("/speech/preload")
def preload(req: Request) -> dict[str, Any]:
    svc(req).stt.preload()
    return settings(req)


# ---- GPU speech add-on (packaged app, ADR-034) ---------------------------------------------------------------
def _gpu_pack(req: Request) -> dict[str, Any]:
    from ..meetings.models import hardware
    from ..speech.stt import cuda_dll_dirs

    s = svc(req)
    pack = s.gpu_pack.status()
    on_gpu = s.stt.device.startswith("cuda") or s.meetings.stt.device.startswith("cuda")
    # development venv: the nvidia wheels are installed, so the pack is never needed
    bundled = any(str(s.gpu_pack.target) not in d for d in cuda_dll_dirs())
    hw = hardware()  # an Apple silicon GPU ("unified") can't use the NVIDIA pack: the card stays hidden on a Mac
    return {**pack, "gpu": "" if hw.get("unified") else hw.get("gpu", ""), "gpu_in_use": on_gpu, "from_python_env": bundled,
            "restart_needed": pack["installed"] and not on_gpu, "can_restart": s.restart_app is not None}


@router.get("/settings/gpu-pack")
def gpu_pack(req: Request) -> dict[str, Any]:
    return _gpu_pack(req)


@router.post("/settings/gpu-pack")
def install_gpu_pack(req: Request) -> dict[str, Any]:
    """Download NVIDIA's CUDA DLLs (~1.3 GB, pinned + checksummed) so Whisper can use the GPU after a restart."""
    s = svc(req)
    if sys.platform != "win32":
        raise HTTPException(409, "the GPU speech pack is for Windows PCs with an NVIDIA card")
    if s.gpu_pack.installed():
        raise HTTPException(409, "the GPU speech pack is already installed")
    s.gpu_pack.start()
    s.db.log("INFO", "settings", "GPU speech pack download started")
    return _gpu_pack(req)


@router.delete("/settings/gpu-pack")
def remove_gpu_pack(req: Request) -> dict[str, Any]:
    s = svc(req)
    try:
        s.gpu_pack.remove()
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from None
    s.db.log("INFO", "settings", "GPU speech pack removed")
    return _gpu_pack(req)


# ---- the optional voice (ADR-080) -------------------------------------------------------------------------------
def _voice_pack(s: Any) -> dict[str, Any]:
    return {**s.voice_pack.status(), "ready": s.tts.enabled, "wanted": s.voice_wanted()}


@router.get("/settings/voice-pack")
def voice_pack(req: Request) -> dict[str, Any]:
    return _voice_pack(svc(req))


@router.post("/settings/voice-pack")
def install_voice_pack(req: Request) -> dict[str, Any]:
    """Download Piper and an English voice from their publishers (~100 MB, pinned + checksummed)."""
    s = svc(req)
    if s.voice_pack.installed():
        raise HTTPException(409, "a voice is already installed")
    if not s.voice_pack.status()["supported"]:
        raise HTTPException(409, "there is no voice for this system")
    if s.voice_pack.start():
        s.db.log("INFO", "settings", "voice download started")
    return _voice_pack(s)


@router.delete("/settings/voice-pack")
def remove_voice_pack(req: Request) -> dict[str, Any]:
    s = svc(req)
    try:
        s.voice_pack.remove()
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from None
    s.db.log("INFO", "settings", "voice removed")
    return _voice_pack(s)


@router.post("/app/restart")
def restart_app(req: Request) -> dict[str, bool]:
    """Restart the packaged app (Pipsphere.exe), e.g. after the GPU speech pack is installed."""
    s = svc(req)
    if s.restart_app is None:
        raise HTTPException(409, "Pipsphere was not started as the desktop app - restart it yourself")
    s.restart_app()
    return {"restarting": True}


class SayIn(BaseModel):
    text: str = Field(min_length=1, max_length=400)


@router.post("/speech/say")
async def say(body: SayIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if not s.tts.enabled:
        raise HTTPException(409, NO_VOICE)
    return {"played_on_device": await s.speak(body.text)}


@router.get("/speech/say.wav")
def say_wav(text: str, req: Request, voice: str | None = None) -> Response:
    s = svc(req)
    if not s.tts.enabled:
        raise HTTPException(409, NO_VOICE)
    if voice and not _voice_ok(s, voice):
        raise HTTPException(404, "voice not available")
    wav = s.tts.synthesize_wav(text[:1200], voice, 1.12 if voice else None)
    return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})


# ---- Kimi model ---------------------------------------------------------------------------------
@router.get("/settings/kimi-models")
def kimi_models(req: Request) -> dict[str, Any]:
    s = svc(req)
    key = s.settings.api_key()
    if not key:
        return {"models": [], "active": None}
    try:
        r = httpx.get(f"{s.settings.moonshot_base_url.rstrip('/')}/models", headers={"Authorization": f"Bearer {key}"},
                      timeout=15)
        models = sorted(m.get("id", "") for m in r.json().get("data", []) if m.get("id", "").startswith("kimi"))
    except (httpx.HTTPError, ValueError):
        models = []
    try:
        active = s.kimi_model()
    except Exception:
        active = None
    return {"models": models, "active": active, "pinned": s.settings.prefs().get("kimi_model") or None}


class ModelIn(BaseModel):
    model: str = Field(default="", max_length=80)  # "" = automatic (newest available)


@router.put("/settings/kimi-model")
def set_kimi_model(body: ModelIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    s.settings.save_prefs(kimi_model=body.model)
    s._model_cache = (None, "")
    return kimi_models(req)


# ---- weather location ---------------------------------------------------------------------------
@router.get("/weather/search")
async def weather_search(q: str, req: Request) -> list[dict[str, Any]]:
    from ..weather import geocode
    async with httpx.AsyncClient(timeout=15) as c:
        try:
            return await geocode(c, q[:80])
        except httpx.HTTPError:
            raise HTTPException(502, "weather service unreachable") from None


class LocationIn(BaseModel):
    name: str
    admin1: str = ""
    country: str = ""
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


@router.put("/weather/location")
async def weather_location(body: LocationIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    s.settings.save_prefs(weather_location=body.model_dump())
    try:
        return await s.weather.refresh()
    except Exception as e:
        raise HTTPException(502, f"weather refresh failed: {type(e).__name__}") from None


@router.get("/weather")
def weather(req: Request) -> dict[str, Any]:
    s = svc(req)
    return {**s.manager.weather, "location": s.weather.location(), "error": s.weather.last_error}


# ---- errors -------------------------------------------------------------------------------------
@router.post("/error/dismiss")
def dismiss_error(req: Request) -> dict[str, bool]:
    svc(req).manager.clear_error()
    return {"dismissed": True}


# ---- first-run setup (the app's onboarding wizard) --------------------------------------------------------------
class SetupIn(BaseModel):
    done: bool = True
    record_with: list[str] | None = None  # "pip", "pc", "phone": what the user said they record meetings with


@router.get("/setup")
async def setup_status(req: Request) -> dict[str, Any]:
    """What the setup wizard needs to know: whether it ran, and what is ready (PIP, Wi-Fi, AI on this PC, Kimi)."""
    s = svc(req)
    p = s.settings.prefs()
    local = await asyncio.to_thread(s.local_ai.status)
    net = p.get("device_net") or {}
    return {"done": bool(p.get("onboarding_done")), "record_with": p.get("record_with") or [],
            "pip": {"connected": bool(s.link.linked), "transport": s.link.transport_kind,
                    "wifi": bool(net.get("ssid") or net.get("ip"))},
            "local_ai": {k: local.get(k) for k in ("running", "model", "model_ready", "pull")},
            "kimi_key": bool(s.settings.api_key()), "my_name": str(p.get("my_name") or ""),
            "apps": len(s.apps.list()), "voice": _voice_pack(s)}


@router.put("/setup")
def setup_save(body: SetupIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if body.record_with is not None:
        s.settings.save_prefs(record_with=[x for x in body.record_with if x in ("pip", "pc", "phone")])
    s.settings.save_prefs(onboarding_done=body.done)
    return {"done": body.done}
