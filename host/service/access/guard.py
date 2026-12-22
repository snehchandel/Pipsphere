"""ASGI guard in front of every route (ADR-042).

- From this PC without a key: allowed as before (the desktop app), but only with a local Host header and, when a
  browser sends one, a local Origin, so a web page can't drive PIP through the user's browser.
- With a key (from anywhere): the key must be valid and carry the permission the path needs (`apps.RULES`).
- From another machine without a key: only the phone pages, pairing and the API docs."""
from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .apps import AppKeys, required_scope

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

LOCAL_IPS = {"127.0.0.1", "::1", "testclient"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1", "testserver"}
OPEN_REMOTE = ("/phone", "/api/v1/pair", "/api/docs", "/api/openapi.json", "/api/v1/health")
PROXY_HEADERS = (b"x-forwarded-for", b"tailscale-user-login", b"forwarded")


def _headers(scope: Scope) -> dict[bytes, bytes]:
    return {k.lower(): v for k, v in scope.get("headers", [])}


def _hostname(value: str) -> str:
    v = value.strip().lower()
    if v.startswith("["):
        return v[: v.find("]") + 1]
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


def is_local(scope: Scope) -> bool:
    client = scope.get("client") or ("", 0)
    if client[0] not in LOCAL_IPS:
        return False
    h = _headers(scope)
    return not any(p in h for p in PROXY_HEADERS)  # a tunnel on this PC (tailscale serve) forwards outside callers


def key_of(scope: Scope) -> str:
    h = _headers(scope)
    auth = h.get(b"authorization", b"").decode(errors="ignore")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    if h.get(b"x-pip-key"):
        return h[b"x-pip-key"].decode(errors="ignore").strip()
    if scope["type"] == "websocket":  # browsers can't set headers on a WebSocket
        q = parse_qs(scope.get("query_string", b"").decode(errors="ignore"))
        return (q.get("key") or [""])[0]
    return ""


class AccessGuard:
    def __init__(self, app: ASGIApp, keys: Callable[[], AppKeys | None]) -> None:
        self.app = app
        self.keys = keys

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        method = "GET" if scope["type"] == "websocket" else scope.get("method", "GET")
        local = is_local(scope)
        key = key_of(scope)
        scope.setdefault("state", {})
        scope["state"]["app_key"] = None
        scope["state"]["local"] = local and not key
        if key:
            keys = self.keys()
            app_key = keys.verify(key, (scope.get("client") or ("",))[0]) if keys else None
            if app_key is None:
                await self._deny(scope, receive, send, 401, "This access key isn't valid (it may have been removed in Pipsphere).")
                return
            need = required_scope(method, path)
            if need is None and not path.startswith(OPEN_REMOTE):
                await self._deny(scope, receive, send, 403, "Connected apps can't use this part of Pipsphere.")
                return
            if need and not app_key.allows(need):
                await self._deny(scope, receive, send, 403,
                                 f"This app needs the '{need}' permission (Pipsphere > Settings > Connections).")
                return
            scope["state"]["app_key"] = app_key
        elif local:
            h = _headers(scope)
            if _hostname(h.get(b"host", b"127.0.0.1").decode(errors="ignore")) not in LOCAL_HOSTS:
                await self._deny(scope, receive, send, 403, "Wrong host name.")
                return
            origin = h.get(b"origin", b"").decode(errors="ignore")
            if origin and origin != "null" and _hostname(urlsplit(origin).netloc) not in LOCAL_HOSTS:
                await self._deny(scope, receive, send, 403, "Requests from other web sites aren't allowed.")
                return
        elif scope["type"] == "http" and method in ("GET", "HEAD") and path in ("", "/"):
            # a phone typed the bare address: the desktop app is this PC's only, so open the phone page
            await send({"type": "http.response.start", "status": 302,
                        "headers": [(b"location", b"/phone/"), (b"content-length", b"0")]})
            await send({"type": "http.response.body", "body": b""})
            return
        elif not path.startswith(OPEN_REMOTE) or path.startswith("/api/v1/pair/"):
            await self._deny(scope, receive, send, 401,
                             "An access key is needed. Pair this app or phone in Pipsphere > Settings > Connections.")
            return
        await self.app(scope, receive, send)

    @staticmethod
    async def _deny(scope: Scope, receive: Receive, send: Send, status: int, detail: str) -> None:
        if scope["type"] == "websocket":
            await receive()  # websocket.connect
            await send({"type": "websocket.close", "code": 4401 if status == 401 else 4403, "reason": detail[:120]})
            return
        body = json.dumps({"detail": detail}).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
                    + ([(b"www-authenticate", b"Bearer")] if status == 401 else [])})
        await send({"type": "http.response.body", "body": body})
