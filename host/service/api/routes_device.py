"""REST: PIP's Wi-Fi networks, the away link (ADR-035), wake word and in-app firmware updates.

Wi-Fi passwords are relayed to PIP once and never stored or logged on the PC."""
from __future__ import annotations

import asyncio
import re
from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..protocol import AckStatus, FrameType
from ..speech.tts import NO_VOICE
from .routes_core import svc

router = APIRouter(prefix="/api/v1")

WAKE_TEST_PHRASE = {"hiesp": "Hi, E S P.", "jarvis": "Jarvis.", "computer": "Computer.", "hijoy": "Hi, Joy."}


def _network(s: Any) -> dict[str, Any]:
    wifi = dict(s.link.telemetry.get("wifi") or {})
    return {"linked": s.link.linked, "via": s.link.transport_kind, "paired_on_pc": s.settings.link_token() is not None,
            "wifi": wifi, "known_hosts": s.settings.wifi_hosts(), "away": _away(s)}


def _away(s: Any) -> dict[str, Any]:
    wifi = s.link.telemetry.get("wifi") or {}
    return {**s.away_settings(), "available": s.away is not None,
            "listener": s.away.status() if s.away else {"listening": False},
            "device": wifi.get("away") or {}}


@router.get("/device/network")
async def network(req: Request) -> dict[str, Any]:
    s = svc(req)
    if s.link.linked:
        await s.link.diagnostics(timeout=2.0)
    return _network(s)


class WifiIn(BaseModel):
    ssid: str = Field(min_length=1, max_length=32)
    password: str = Field(default="", max_length=64)


async def _config(s: Any, cfg: dict[str, Any]) -> None:
    import json

    if not s.link.linked:
        raise HTTPException(409, "PIP is not connected")
    st = await s.link.request(FrameType.DEVICE_CONFIG, json.dumps(cfg, separators=(",", ":")).encode(), timeout=5.0)
    if st == AckStatus.UNKNOWN_TYPE:
        raise HTTPException(409, "this PIP (or the simulator) has no Wi-Fi / wake word support")
    if st != AckStatus.OK:
        raise HTTPException(502, f"PIP did not accept the settings (status {st})")


@router.get("/device/wifi/scan")
async def wifi_scan(rescan: bool = True) -> dict[str, Any]:
    """Nearby networks as this PC's Wi-Fi adapter sees them, to pick PIP's network instead of typing its name."""
    from ..device.wifi_scan import scan

    return await asyncio.to_thread(scan, rescan)


@router.put("/device/wifi")
async def set_wifi(body: WifiIn, req: Request) -> dict[str, Any]:
    """Save a network on PIP (up to 5 are remembered; PIP joins the strongest one in range)."""
    s = svc(req)
    if body.password and not 8 <= len(body.password) <= 63:
        raise HTTPException(422, "a WPA2 password is 8-63 characters")
    cfg = {"wifi": {"ssid": body.ssid, "password": body.password}}
    if s.link.transport_kind == "USB_HARDWARE":
        cfg.update(s.device_config(include_token=True))  # pair this PC at the same time
    elif s.settings.link_token() is None:
        raise HTTPException(409, "connect PIP with the USB cable once to pair it with this computer")
    await _config(s, cfg)
    s.db.log("INFO", "device", f"Wi-Fi network '{body.ssid}' saved on PIP (password not stored)")
    for _ in range(20):  # give PIP up to ~20 s to join and report its address
        await asyncio.sleep(1.0)
        diag = await s.link.diagnostics(timeout=2.0) or {}
        state = (diag.get("wifi") or {}).get("state")
        if state in ("UP", "FAILED"):
            break
    return _network(s)


class PairIn(BaseModel):
    code: str = Field(min_length=12, max_length=20)
    host: str = Field(default="", max_length=120)  # pip-xxxx.local or an IP (shown on PIP's pairing screen)


@router.post("/device/pair")
async def pair_over_wifi(body: PairIn, req: Request) -> dict[str, Any]:
    """Pair this PC with PIP over Wi-Fi using the code on PIP's screen (no USB cable needed, ADR-045)."""
    from ..device.pair import PairError, pair

    s = svc(req)
    hosts = [body.host.strip()] if body.host.strip() else s.settings.wifi_hosts()
    if not hosts:
        raise HTTPException(422, "Type PIP's address from its pairing screen (like pip-ab12.local).")
    last = "PIP not found"
    for host in hosts:
        try:
            got = await asyncio.to_thread(pair, host, body.code)
        except PairError as e:
            last = str(e)
            if "reach" not in last:
                break  # PIP answered: a wrong code etc. - don't try other addresses
            continue
        s.settings.set_link_token(got.token)
        net = dict(s.settings.prefs().get("device_net") or {})
        net["ip" if host[:1].isdigit() else "host"] = host
        s.settings.save_prefs(device_net=net)
        s.db.log("INFO", "device", "paired with PIP over Wi-Fi")
        return {"paired": True, "host": host, "mac": got.mac}
    raise HTTPException(409, last)


@router.delete("/device/wifi")
async def forget_wifi(req: Request, ssid: str | None = None) -> dict[str, Any]:
    """Forget one saved network (?ssid=...) or, without it, all of them."""
    s = svc(req)
    if ssid:
        await _config(s, {"wifi_forget": ssid[:32]})
    else:
        await _config(s, {"wifi_clear": True})
        s.settings.save_prefs(device_net={})
    await s.link.diagnostics(timeout=2.0)
    return _network(s)


HOST_RE = re.compile(r"^[A-Za-z0-9._-]{1,63}$")


class AwayIn(BaseModel):
    enabled: bool
    host: str = Field(default="", max_length=200)
    port: int = Field(default=0, ge=0, le=65535)
    listen_port: int = Field(default=18423, ge=1024, le=65535)
    tls: bool = True  # Tailscale Funnel (--tls-terminated-tcp); False for a plain router port forward
    mode: str = Field(default="listen", pattern="^(listen|relay)$")  # relay: both sides dial a relay (ADR-065)
    relay_hosts: list[str] = Field(default_factory=list, max_length=4)  # where this PC dials the relay, in order
    relay_port: int = Field(default=0, ge=0, le=65535)
    relay_key: str | None = Field(default=None, max_length=128)  # hex; None keeps the stored key, "" deletes it


@router.get("/device/away")
def get_away(req: Request) -> dict[str, Any]:
    return _away(svc(req))


@router.put("/device/away")
async def set_away(body: AwayIn, req: Request) -> dict[str, Any]:
    """Where PIP dials this PC from other networks: a public name + port that forwards to listen_port here."""
    s = svc(req)
    host = re.sub(r"^[a-z]+://", "", body.host.strip()).strip("/")
    if host.count(":") == 1 and not body.port:  # "name:port" pasted into one field
        host, _, port_s = host.partition(":")
        port = int(port_s) if port_s.isdigit() else 0
    else:
        port = body.port
    if body.enabled:
        if not HOST_RE.match(host):
            raise HTTPException(422, "enter the public name or IP address only, e.g. my-pc.tail1234.ts.net")
        if not 0 < port <= 65535:
            raise HTTPException(422, "enter the public port (1-65535)")
        if s.settings.link_token() is None:
            raise HTTPException(409, "connect PIP with the USB cable once to pair it with this computer")
    relay_hosts = [re.sub(r"^[a-z]+://", "", h.strip()).strip("/") for h in body.relay_hosts if h.strip()]
    if any(not HOST_RE.match(h) for h in relay_hosts):
        raise HTTPException(422, "enter each relay address as a name or IP address only, e.g. 192.168.1.10")
    if body.relay_key is not None:
        key_hex = body.relay_key.strip().lower()
        if key_hex and (len(key_hex) < 32 or not re.fullmatch(r"[0-9a-f]+", key_hex) or len(key_hex) % 2):
            raise HTTPException(422, "the relay key is the hex text from the relay's key file (at least 32 characters)")
        s.settings.set_relay_key(bytes.fromhex(key_hex) if key_hex else None)
    if body.enabled and body.mode == "relay" and s.settings.relay_key() is None:
        raise HTTPException(422, "enter the relay key from the relay's key file")
    s.settings.save_prefs(away_enabled=body.enabled, away_host=host, away_port=port, away_listen_port=body.listen_port,
                          away_tls=body.tls, away_mode=body.mode, away_relay_hosts=relay_hosts,
                          away_relay_port=body.relay_port)
    if s.link.linked:
        await _config(s, {"remote": s.device_config(include_token=False)["remote"]})
        await s.link.diagnostics(timeout=2.0)
    s.db.log("INFO", "device", f"away link {'on: ' + host + ':' + str(port) if body.enabled else 'off'}")
    return _away(s)


class WakeIn(BaseModel):
    enabled: bool
    word: str = Field(default="hiesp", max_length=24)


@router.get("/device/wake")
def get_wake(req: Request) -> dict[str, Any]:
    s = svc(req)
    return {**s.wake_settings(), "words": s.WAKE_WORDS, "device": s.link.telemetry.get("wake") or {}}


@router.put("/device/wake")
async def set_wake(body: WakeIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if body.word not in s.WAKE_WORDS:
        raise HTTPException(422, "unknown wake word")
    s.settings.save_prefs(wake_enabled=body.enabled, wake_word=body.word)
    if s.link.linked:
        await _config(s, {"wake": s.wake_settings()})
        await s.link.diagnostics(timeout=2.0)
    return get_wake(req)


class DayIn(BaseModel):
    enabled: bool
    end: str = Field(default="21:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    start: str = Field(default="06:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


@router.get("/device/day")
def get_day(req: Request) -> dict[str, Any]:
    """End of day on PIP: from `end` until `start` the next day, PIP's screens show only what's coming up."""
    return svc(req).day_settings()


@router.put("/device/day")
def set_day(body: DayIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if body.end == body.start:
        raise HTTPException(422, "the day can't end at the same time it starts")
    s.settings.save_prefs(day_end_enabled=body.enabled, day_end=body.end, day_start=body.start)
    s.apply_day_settings()
    s.manager.changed("settings", day=s.day_settings())  # re-sends the calendar (with the new times) to PIP
    s.db.log("INFO", "device", f"end of day {'on: ' + body.end + ' until ' + body.start if body.enabled else 'off'}")
    return s.day_settings()


@router.post("/device/wake/test")
async def test_wake(req: Request) -> dict[str, Any]:
    """Speak the wake word with Piper straight into PIP's detector (not through the air)."""
    s = svc(req)
    if not s.link.linked:
        raise HTTPException(409, "PIP is not connected")
    if not s.tts.enabled:
        raise HTTPException(409, NO_VOICE)
    word = s.wake_settings()["word"]
    pcm = await asyncio.to_thread(s.tts.synthesize_pcm, WAKE_TEST_PHRASE[word])
    clip = np.concatenate([np.zeros(4800, np.int16), pcm.astype(np.int16), np.zeros(9600, np.int16)])
    waiter = asyncio.ensure_future(s.link.wait_wake(timeout=len(clip) / 16000 + 2.5))
    for off in range(0, len(clip), 1600):  # 100 ms per frame, real-time pacing
        s.link.send(FrameType.WAKE_TEST, clip[off: off + 1600].astype("<i2").tobytes())
        await asyncio.sleep(0.1)
    ev = await waiter
    return {"word": word, "phrase": WAKE_TEST_PHRASE[word], "detected": ev is not None}


# ---- firmware ----------------------------------------------------------------------------------
@router.get("/firmware")
def firmware(req: Request) -> dict[str, Any]:
    s = svc(req)
    return {"device": {"version": s.link.telemetry.get("fw_ver"), "ota": s.link.telemetry.get("ota") or {}},
            "linked": s.link.linked, "via": s.link.transport_kind, "available": s.firmware.sources(),
            "status": s.firmware.status}


@router.post("/firmware/upload")
async def upload(req: Request) -> dict[str, Any]:
    s = svc(req)
    data = await req.body()
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(413, "image too large")
    try:
        info = s.firmware.save_upload(data)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return {"uploaded": info, **firmware(req)}


class UpdateIn(BaseModel):
    source: str = Field(pattern="^(build|upload)$")


@router.post("/firmware/update")
async def update(body: UpdateIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if not s.link.linked:
        raise HTTPException(409, "PIP is not connected")
    try:
        s.firmware.start(body.source)
    except (RuntimeError, FileNotFoundError, ValueError) as e:
        raise HTTPException(409, str(e)) from None
    return firmware(req)
