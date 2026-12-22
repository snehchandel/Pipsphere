"""PIP host service entrypoint: FastAPI on 127.0.0.1:18421 (REST + WebSocket + desktop UI)."""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings

from . import paths
from .access.guard import AccessGuard
from .api import (
    routes_ai,
    routes_alarms,
    routes_apps,
    routes_core,
    routes_daily,
    routes_desk,
    routes_device,
    routes_meetings,
    routes_more,
    routes_plan,
    routes_recording,
    routes_review,
    routes_settings,
    routes_updates,
)
from .config import Settings, get_settings
from .mcp_server import asgi_client
from .mcp_server import build as build_mcp
from .services import Services

UI_DIST = paths.ui_dist()
PHONE_DIR = paths.phone_dir()
API_DESCRIPTION = """Pipsphere's local API: meetings, transcripts, summaries, recording, tasks and the calendar on this computer.

**Connect your own app.** Make a pairing code in Pipsphere (Settings > Connections), then `POST /api/v1/pair` with it
to get your app's key. Send the key as `Authorization: Bearer pip_...` on every call (WebSockets: `?key=`).
From another device use `https://<this computer>:18424` (turn on *Reachable on my home network*). The guide with
examples is docs/API.md in the Pipsphere repository."""


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        svcs = services or Services(settings)
        app.state.services = svcs
        svcs.lan.app = app
        await svcs.start()
        if svcs.settings.prefs().get("lan_access"):
            svcs.lan.start()
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            await svcs.stop()

    app = FastAPI(title="Pipsphere API", version="1.0.0", lifespan=lifespan, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", redoc_url=None, description=API_DESCRIPTION)
    app.add_middleware(AccessGuard, keys=lambda: getattr(getattr(app.state, "services", None), "apps", None))
    # outermost: answers CORS preflights before the guard (they carry no key). Keys are sent as headers, never cookies,
    # so any origin may call with a key; keyless cross-site calls are still refused by the guard (ADR-042).
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False, allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type", "X-PIP-Key"])
    app.include_router(routes_apps.router)
    app.include_router(routes_apps.public)
    app.include_router(routes_recording.router)
    app.include_router(routes_recording.ws_router)
    app.include_router(routes_core.router)
    app.include_router(routes_more.router)
    app.include_router(routes_alarms.router)
    app.include_router(routes_settings.router)
    app.include_router(routes_ai.router)
    app.include_router(routes_device.router)
    app.include_router(routes_meetings.router)
    app.include_router(routes_daily.router)
    app.include_router(routes_desk.router)
    app.include_router(routes_review.router)
    app.include_router(routes_plan.router)
    app.include_router(routes_updates.router)  # auto-update + error reports (ADR-056)

    @app.websocket("/ws/events")
    async def ws_events(ws: WebSocket) -> None:
        await app.state.services.hub.serve(ws)

    # MCP for AI assistants (mcp_server.py): its routes sit on this app, its session manager runs in the lifespan
    mcp = build_mcp(asgi_client(app))
    mcp_app = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True,
                                      transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    app.router.routes.extend(mcp_app.routes)  # the access guard checks host, origin and keys instead

    if PHONE_DIR.is_dir():
        app.mount("/phone", StaticFiles(directory=PHONE_DIR, html=True), name="phone")

    if (UI_DIST / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=UI_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False, response_model=None)
        def spa(path: str) -> FileResponse | JSONResponse:
            if path.startswith("api/"):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            candidate = (UI_DIST / path).resolve()
            # no-cache: the page must be checked on every load, or the app window (WebView2) keeps showing an old
            # build - its script names change with every build (assets/index-<hash>.js), the page is what points to
            # them. The page is ~0.5 KB, the scripts it names stay cached.
            fresh = {"Cache-Control": "no-cache"}
            if path and candidate.is_file() and UI_DIST.resolve() in candidate.parents:
                return FileResponse(candidate, headers=fresh)
            return FileResponse(UI_DIST / "index.html", headers=fresh)  # client-side routes

    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    from .logsafe import protect_root

    protect_root()
    s = get_settings()
    Path(s.pip_db_path).parent.mkdir(parents=True, exist_ok=True)
    uvicorn.run(create_app(s), host="127.0.0.1", port=s.pip_host_port, log_level="info")


if __name__ == "__main__":
    main()
