"""REST: connected apps and phones (ADR-042).

`/apps/*` is for the desktop app on this PC only (the access guard closes it to keys). `/pair`, `/me` and
`/me/webhooks` are what other people's apps call: swap a pairing code for a key, see what the key may do, and
register webhooks."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..access.apps import PHONE_SCOPES, SCOPES, AppKey
from ..access.lan import LAN_PORT
from ..access.webhooks import EVENTS
from .routes_core import svc

router = APIRouter(prefix="/api/v1")
public = APIRouter()  # outside /api: pages and files a phone opens before it has a key
API_VERSION = 1


def app_key(req: Request) -> AppKey | None:
    return req.scope.get("state", {}).get("app_key")


class AppIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    scopes: list[str]


class ScopesIn(BaseModel):
    scopes: list[str]


class PairCodeIn(BaseModel):
    name: str = Field("Phone", max_length=60)
    kind: str = Field("phone", pattern="^(phone|app)$")
    scopes: list[str] | None = None


class PairIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)
    name: str = Field("", max_length=60)


class LanIn(BaseModel):
    enabled: bool


class HookIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    events: list[str] = []
    app_id: str | None = None


def _bad(e: ValueError) -> HTTPException:
    return HTTPException(422, str(e))


@router.get("/apps")
def list_apps(req: Request) -> dict[str, Any]:
    s = svc(req)
    return {"apps": s.apps.list(), "scopes": SCOPES, "phone_scopes": PHONE_SCOPES, "events": EVENTS,
            "webhooks": s.webhooks.list(), "lan": s.lan.status()}


@router.post("/apps")
def add_app(body: AppIn, req: Request) -> dict[str, Any]:
    try:
        app, key = svc(req).apps.create(body.name, body.scopes)
    except ValueError as e:
        raise _bad(e) from e
    return {"app": app, "key": key}


@router.patch("/apps/{kid}")
def change_app(kid: str, body: ScopesIn, req: Request) -> dict[str, Any]:
    try:
        app = svc(req).apps.update_scopes(kid, body.scopes)
    except ValueError as e:
        raise _bad(e) from e
    if app is None:
        raise HTTPException(404, "app not found")
    return app


@router.delete("/apps/{kid}")
def remove_app(kid: str, req: Request) -> dict[str, Any]:
    if not svc(req).apps.revoke(kid):
        raise HTTPException(404, "app not found")
    return {"ok": True}


@router.post("/apps/pair-code")
async def pair_code(body: PairCodeIn, req: Request) -> dict[str, Any]:
    """A one-time code (10 min). Phones scan the QR link; a custom app shows a box to type the code into."""
    s = svc(req)
    try:
        out = s.apps.pair_code(body.name, body.kind, body.scopes)
    except ValueError as e:
        raise _bad(e) from e
    if not s.lan.running:  # pairing a phone means it has to reach this PC
        s.lan.start()
        s.settings.save_prefs(lan_access=True)
    lan = s.lan.status()
    plain = out["code"].replace("-", "")
    out["links"] = [f"{u}/phone/#pair={plain}" for u in lan["urls"]]
    out["lan"] = lan
    return out


@router.put("/apps/lan")
async def set_lan(body: LanIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    if body.enabled:
        s.lan.start()
    else:
        s.lan.stop()
    s.settings.save_prefs(lan_access=body.enabled)
    return s.lan.status()


@router.post("/apps/webhooks")
def add_hook(body: HookIn, req: Request) -> dict[str, Any]:
    try:
        return svc(req).webhooks.add(body.url, body.events, body.app_id)
    except ValueError as e:
        raise _bad(e) from e


@router.delete("/apps/webhooks/{wid}")
def remove_hook(wid: str, req: Request) -> dict[str, Any]:
    if not svc(req).webhooks.remove(wid):
        raise HTTPException(404, "webhook not found")
    return {"ok": True}


@router.get("/apps/mcp-config")
def mcp_config(req: Request) -> dict[str, Any]:
    """Copy-paste setup for AI assistants that speak MCP."""
    port = svc(req).settings.pip_host_port
    frozen = getattr(sys, "frozen", False)
    script = Path(__file__).resolve().parents[3] / "tools" / "pip_mcp.py"
    cmd = [sys.executable, "--mcp"] if frozen else [sys.executable.replace("pythonw.exe", "python.exe"), str(script)]
    url = f"http://127.0.0.1:{port}/mcp"
    return {
        "url": url,
        "stdio": {"command": cmd[0], "args": cmd[1:]},
        "claude_desktop": {"mcpServers": {"pip": {"command": cmd[0], "args": cmd[1:]}}},
        "claude_code": f"claude mcp add --transport http pip {url}",
        "generic_http": {"mcpServers": {"pip": {"type": "http", "url": url}}},
    }


# ---- for connected apps --------------------------------------------------------------------------------
@router.post("/pair")
def pair(body: PairIn, req: Request) -> dict[str, Any]:
    """Swap a one-time pairing code for this app's own access key (shown once - store it safely)."""
    try:
        got = svc(req).apps.redeem(body.code, body.name)
    except PermissionError as e:
        raise HTTPException(429, str(e)) from e
    if got is None:
        raise HTTPException(401, "That code isn't valid or has expired. Make a new one in Pipsphere > Settings > Connections.")
    app, key = got
    lan = svc(req).lan.status()
    return {"key": key, "app": app, "api": "/api/v1", "version": API_VERSION,
            # where to reach this PC later: the .local name survives a new IP from the router; the IPs are faster to try
            "addresses": {"name": lan["hostname"], "port": lan["port"], "ips": lan["addresses"],
                          "urls": [f"https://{lan['hostname']}:{lan['port']}", *lan["urls"]]}}


@router.get("/me")
def me(req: Request) -> dict[str, Any]:
    k = app_key(req)
    return {"app": svc(req).apps.get(k.id) if k else None, "scopes": k.scopes if k else list(SCOPES),
            "local": k is None, "version": API_VERSION, "lan_port": LAN_PORT}


@router.get("/me/webhooks")
def my_hooks(req: Request) -> dict[str, Any]:
    k = app_key(req)
    return {"webhooks": svc(req).webhooks.list(k.id if k else None), "events": EVENTS}


@router.post("/me/webhooks")
def my_hook_add(body: HookIn, req: Request) -> dict[str, Any]:
    """Register a URL for events. The reply holds the signing secret (shown once)."""
    k = app_key(req)
    try:
        return svc(req).webhooks.add(body.url, body.events, k.id if k else body.app_id)
    except ValueError as e:
        raise _bad(e) from e


@router.delete("/me/webhooks/{wid}")
def my_hook_remove(wid: str, req: Request) -> dict[str, Any]:
    k = app_key(req)
    if not svc(req).webhooks.remove(wid, k.id if k else None):
        raise HTTPException(404, "webhook not found")
    return {"ok": True}


@public.get("/phone/pip-ca.crt", include_in_schema=False)
def ca_certificate(req: Request) -> Response:
    """PIP's own certificate authority (public part) for phones to trust once. Name-constrained (lan.py)."""
    s = svc(req)
    s.lan.ca.ensure(s.lan.status()["addresses"])
    return Response(s.lan.ca.ca_crt.read_bytes(), media_type="application/x-x509-ca-cert",
                    headers={"Content-Disposition": 'attachment; filename="Pipsphere-this-computer.crt"'})


@router.get("/apps/qr.svg", include_in_schema=False)
def qr_svg(text: str) -> Response:
    """A QR code (SVG) for the pairing link, drawn on this PC (Nayuki's encoder, vendored)."""
    from ..vendor.qrcodegen import QrCode

    if len(text) > 500:
        raise HTTPException(422, "too long for a QR code")
    qr = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    n, border = qr.get_size(), 4
    path = "".join(f"M{x + border},{y + border}h1v1h-1z" for y in range(n) for x in range(n) if qr.get_module(x, y))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n + 2 * border} {n + 2 * border}" '
           f'shape-rendering="crispEdges"><rect width="100%" height="100%" fill="#fff"/><path d="{path}" fill="#000"/></svg>')
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})
