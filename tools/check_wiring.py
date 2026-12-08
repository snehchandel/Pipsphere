"""Wiring check: does every call the companion app makes reach a real route with the fields it expects?

  python tools/check_wiring.py [--unused] [--verbose]

Checks, each failing the run:
  1. UI -> API. Every `req("METHOD", path, body)`, `fetch(`${BASE}/...`)` and URL built from `${BASE}` in
     host/desktop_ui/src must match a route of the host app (method + path), send only query parameters the route
     declares, send only body fields its request model knows (FastAPI drops unknown ones without a word) and send
     every required field. The routes come from the app's own OpenAPI schema, so nothing here goes stale.
  2. WebSocket. Every event name the UI compares against (`event === "x"`) is published somewhere in host/service.
  3. Protocol. Every frame type in firmware pip_protocol.h exists in protocol/frames.py with the same value, and
     the other way round.

--unused lists the routes no UI call reaches (they may still serve connected apps or MCP)."""
from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI_SRC = ROOT / "host/desktop_ui/src"
HOST = ROOT / "host"
API = "/api/v1"
HEADER = ROOT / "firmware/components/usb_protocol/include/pip_protocol.h"
FRAMES = ROOT / "host/service/protocol/frames.py"
# Events the UI deliberately handles without the host naming them literally (none today).
WS_EXEMPT: set[str] = set()
# Query names the UI adds only so the browser fetches a fresh copy (routes ignore unknown query names on purpose).
CACHE_BUST = {"t", "v"}


# ---- a tiny TypeScript reader: enough for string/template literals, brackets and top-level commas ----------------
def _skip_string(s: str, i: int) -> int:
    """i at an opening quote; returns the index just past the closing quote (templates nest ${...})."""
    q = s[i]
    i += 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if q == "`" and s.startswith("${", i):
            i = _skip_brackets(s, i + 1)
            continue
        if c == q:
            return i + 1
        i += 1
    return i


def _skip_brackets(s: str, i: int) -> int:
    """i at an opening bracket ({[(; returns the index just past its partner."""
    depth = 0
    while i < len(s):
        c = s[i]
        if c in "\"'`":
            i = _skip_string(s, i)
            continue
        if s.startswith("//", i):
            i = s.find("\n", i) if s.find("\n", i) >= 0 else len(s)
            continue
        if s.startswith("/*", i):
            j = s.find("*/", i)
            i = len(s) if j < 0 else j + 2
            continue
        if c in "({[":
            depth += 1
        elif c in ")}]":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return i


def split_top(s: str, sep: str = ",") -> list[str]:
    out, start, i = [], 0, 0
    while i < len(s):
        c = s[i]
        if c in "\"'`":
            i = _skip_string(s, i)
            continue
        if c in "({[":
            i = _skip_brackets(s, i)
            continue
        if c == sep:
            out.append(s[start:i].strip())
            start = i + 1
        i += 1
    tail = s[start:].strip()
    if tail:
        out.append(tail)
    return out


def ternary(s: str) -> tuple[str, str, str] | None:
    """`a ? b : c` at the top level (not `?.` or `??`), else None."""
    q = colon = -1
    depth_q = 0
    i = 0
    while i < len(s):
        c = s[i]
        if c in "\"'`":
            i = _skip_string(s, i)
            continue
        if c in "({[":
            i = _skip_brackets(s, i)
            continue
        if c == "?" and s[i + 1:i + 2] not in ("?", ".") and s[i - 1:i] != "?":
            if q < 0:
                q = i
            else:
                depth_q += 1
        elif c == ":" and q >= 0:
            if depth_q == 0:
                colon = i
                break
            depth_q -= 1
        i += 1
    if q < 0 or colon < 0:
        return None
    return s[:q].strip(), s[q + 1:colon].strip(), s[colon + 1:].strip()


def strip_parens(s: str) -> str:
    s = s.strip()
    while s.startswith("(") and _skip_brackets(s, 0) == len(s):
        s = s[1:-1].strip()
    return s


def template_parts(lit: str) -> list[tuple[str, str]]:
    """A string or template literal as [("text", ...), ("expr", ...)]."""
    q, body = lit[0], lit[1:-1]
    if q != "`":
        return [("text", body)]
    parts: list[tuple[str, str]] = []
    i = start = 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
            continue
        if body.startswith("${", i):
            if i > start:
                parts.append(("text", body[start:i]))
            end = _skip_brackets(body, i + 1)
            parts.append(("expr", body[i + 2:end - 1]))
            i = start = end
            continue
        i += 1
    if start < len(body):
        parts.append(("text", body[start:]))
    return parts


QUERY_NAME = re.compile(r"[?&]([A-Za-z_][A-Za-z0-9_]*)=")


def literals_in(expr: str) -> list[str]:
    out, i = [], 0
    while i < len(expr):
        if expr[i] in "\"'`":
            j = _skip_string(expr, i)
            out.append(expr[i:j])
            i = j
            continue
        i += 1
    return out


def text_of(lit: str) -> str:
    """Every text chunk of a literal and of literals nested in its expressions (for query names)."""
    out = []
    for kind, v in template_parts(lit):
        if kind == "text":
            out.append(v)
        else:
            out.extend(text_of(x) for x in literals_in(v))
    return "".join(out)


def url_paths(expr: str, base: str = API) -> list[tuple[str, set[str]]]:
    """The path(s) a URL expression can produce, with `{}` for each variable segment, and the query names."""
    expr = strip_parens(expr)
    t = ternary(expr)
    if t:
        return url_paths(t[1], base) + url_paths(t[2], base)
    if not expr or expr[0] not in "\"'`":
        return []
    path, query, in_query = "", set(), False
    for kind, v in template_parts(expr):
        if kind == "text":
            if in_query:
                query |= set(QUERY_NAME.findall("&" + v if not v.startswith(("?", "&")) else v))
                continue
            if "?" in v:
                head, tail = v.split("?", 1)
                path += head
                in_query = True
                query |= set(QUERY_NAME.findall("?" + tail))
            else:
                path += v
            continue
        if v.strip() == "BASE":
            path += base
            continue
        if in_query:
            query |= set(QUERY_NAME.findall("".join(text_of(x) for x in literals_in(v))))
            continue
        lits = literals_in(v)
        if lits:  # `${x ? "?a=1" : ""}`: an optional query string
            query |= set(QUERY_NAME.findall("".join(text_of(x) for x in lits)))
            if any(text_of(x).startswith(("?", "&")) for x in lits):
                in_query = True
            continue
        path += "{}"
    return [(path, query)]


# ---- types: which keys can a body expression carry? -----------------------------------------------------------
@dataclass
class Keys:
    names: set[str] = field(default_factory=set)
    dynamic: bool = False  # a computed key, a Record<>, a spread we could not follow: required-field checks skip


def type_decls(texts: list[str]) -> dict[str, str]:
    decls: dict[str, str] = {}
    for t in texts:
        for m in re.finditer(r"\b(?:type|interface)\s+([A-Za-z_]\w*)\s*(?:<[^>]*>)?\s*(?:=\s*)?(?=[{A-Za-z(])", t):
            j = m.end()
            if t[j] == "{":
                decls[m.group(1)] = t[j:_skip_brackets(t, j)]
            else:  # type X = A & {...} / Partial<...>: up to the end of the statement
                end = t.find(";", j)
                decls[m.group(1)] = t[j:end if end >= 0 else len(t)]
    return decls


def keys_of_type(ty: str, decls: dict[str, str], seen: frozenset[str] = frozenset()) -> Keys:
    ty = strip_parens(ty.strip())
    k = Keys()
    if not ty:
        k.dynamic = True
        return k
    if "&" in ty and not ty.startswith("{"):
        for part in split_top(ty, "&"):
            sub = keys_of_type(part, decls, seen)
            k.names |= sub.names
            k.dynamic |= sub.dynamic
        return k
    if ty.startswith("{"):
        inner = ty[1:_skip_brackets(ty, 0) - 1]
        for chunk in split_top(inner.replace("\n", ";"), ";"):
            for member in split_top(chunk, ","):  # only top-level members: nested objects keep their own keys
                m = re.match(r"\s*(?:readonly\s+)?([A-Za-z_]\w*)\s*\??\s*:", member)
                if m:
                    k.names.add(m.group(1))
        return k
    m = re.match(r"(Partial|Required|Readonly)<(.+)>$", ty, re.S)
    if m:
        return keys_of_type(m.group(2), decls, seen)
    m = re.match(r"Pick<\s*([^,]+),(.+)>$", ty, re.S)
    if m:
        k.names = set(re.findall(r"\"(\w+)\"", m.group(2)))
        return k
    name = re.match(r"[A-Za-z_]\w*", ty)
    if name and name.group(0) in decls and name.group(0) not in seen:
        return keys_of_type(decls[name.group(0)], decls, seen | {name.group(0)})
    k.dynamic = True  # Record<...>, unknown, imported from elsewhere
    return k


def keys_of_expr(expr: str, params: dict[str, str], decls: dict[str, str]) -> Keys | None:
    """None = no body sent."""
    expr = strip_parens(expr)
    if expr in ("", "undefined"):
        return None
    t = ternary(expr)
    if t:
        a, b = keys_of_expr(t[1], params, decls), keys_of_expr(t[2], params, decls)
        out = Keys()
        for x in (a, b):
            if x:
                out.names |= x.names
                out.dynamic = True  # either branch: no field is surely sent
        return out
    if expr.startswith("{"):
        k = Keys()
        for member in split_top(expr[1:-1]):
            if member.startswith("..."):
                sub = keys_of_expr(member[3:], params, decls)
                if sub:
                    k.names |= sub.names
                    k.dynamic |= sub.dynamic
                continue
            if member.startswith("["):
                k.dynamic = True
                continue
            m = re.match(r"([A-Za-z_]\w*)|\"([^\"]+)\"", member)
            if m:
                k.names.add(m.group(1) or m.group(2))
        return k
    if re.fullmatch(r"[A-Za-z_]\w*", expr) and expr in params:
        return keys_of_type(params[expr], decls)
    return Keys(dynamic=True)


def arrow_params(text: str, pos: int) -> dict[str, str]:
    """Parameter name -> type annotation of the arrow function / function that encloses `pos`."""
    best: dict[str, str] = {}
    for m in re.finditer(r"(?:async\s*)?\(", text[:pos]):
        start = m.end() - 1
        end = _skip_brackets(text, start)
        if end > pos or not re.match(r"\s*(?::[^=]*?)?=>", text[end:end + 200]):
            continue
        params: dict[str, str] = {}
        for p in split_top(text[start + 1:end - 1]):
            pm = re.match(r"([A-Za-z_]\w*)\s*\??\s*(?::\s*(.*?))?\s*(?:=\s*[^=].*)?$", p, re.S)
            if pm:
                ty = pm.group(2) or ""
                # a default value after the type: `extra: {...} = {}`
                if ty and ty.startswith("{"):
                    ty = ty[:_skip_brackets(ty, 0)]
                params[pm.group(1)] = ty
        best = params  # the innermost one wins (last match before pos)
    return best


# ---- calls in the UI -----------------------------------------------------------------------------------------
@dataclass
class Call:
    file: str
    line: int
    method: str
    path: str
    query: set[str]
    body: Keys | None
    body_known: bool  # False when the body is raw bytes (fetch with a File/ArrayBuffer)


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _generic_end(text: str, i: int) -> int:
    """i at `<` after `req`; index just past the matching `>`."""
    depth = 0
    while i < len(text):
        c = text[i]
        if c in "\"'`":
            i = _skip_string(text, i)
            continue
        if c in "({[":
            i = _skip_brackets(text, i)
            continue
        if c == "<":
            depth += 1
        elif c == ">" and text[i - 1] != "=":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return i


def ui_calls(files: list[Path]) -> list[Call]:
    texts = {f: f.read_text(encoding="utf-8") for f in files}
    decls = type_decls(list(texts.values()))
    calls: list[Call] = []
    for f, text in texts.items():
        rel = f.relative_to(ROOT).as_posix()
        bm = re.search(r"\bconst\s+BASE\s*=\s*\"(/api/v1[^\"]*)\"", text)  # a feature file may keep its own prefix
        base = bm.group(1) if bm else API
        covered: list[tuple[int, int]] = []
        for m in re.finditer(r"\breq\s*(?=[<(])", text):
            i = m.end()
            if text[i] == "<":
                i = _generic_end(text, i)
            while text[i].isspace():
                i += 1
            if text[i] != "(":
                continue
            end = _skip_brackets(text, i)
            args = split_top(text[i + 1:end - 1])
            if not args or not re.fullmatch(r"\"[A-Z]+\"", args[0]) or len(args) < 2:
                continue
            covered.append((m.start(), end))
            params = arrow_params(text, m.start())
            body = keys_of_expr(args[2], params, decls) if len(args) > 2 else None
            for path, query in url_paths(args[1], base):
                calls.append(Call(rel, _line(text, m.start()), args[0].strip('"'), base + path, query, body, True))
        for m in re.finditer(r"\bfetch\s*\(", text):
            i = m.end() - 1
            end = _skip_brackets(text, i)
            args = split_top(text[i + 1:end - 1])
            if not args:
                continue
            paths = url_paths(args[0], base)
            if not paths or not paths[0][0].startswith(API):
                continue
            covered.append((m.start(), end))
            method = "GET"
            if len(args) > 1:
                mm = re.search(r"\bmethod\s*:\s*\"([A-Z]+)\"", args[1])
                method = mm.group(1) if mm else "GET"
            for path, query in paths:
                calls.append(Call(rel, _line(text, m.start()), method, path, query, None, False))
        # URLs built for <audio>/<img>/<a href>: `${BASE}/...` (GET)
        for m in re.finditer(r"`\$\{BASE\}", text):
            if any(a <= m.start() < b for a, b in covered):
                continue
            end = _skip_string(text, m.start())
            for path, query in url_paths(text[m.start():end], base):
                calls.append(Call(rel, _line(text, m.start()), "GET", path, query, None, False))
    return calls


# ---- the routes ----------------------------------------------------------------------------------------------
@dataclass
class Route:
    method: str
    path: str
    rx: re.Pattern[str]
    query: set[str]
    query_required: set[str]
    body_props: set[str] | None  # None = no body model / free-form dict
    body_required: set[str]
    used: bool = False


def load_routes() -> list[Route]:
    sys.path.insert(0, str(HOST))
    os.environ.setdefault("PIP_USE_KEYRING", "false")
    from service.main import create_app  # noqa: PLC0415 - needs sys.path first

    spec = create_app().openapi()
    comps = spec.get("components", {}).get("schemas", {})

    def resolve(schema: dict) -> dict:
        while "$ref" in schema:
            schema = comps[schema["$ref"].rsplit("/", 1)[1]]
        if "anyOf" in schema:  # `Model | None` bodies
            for alt in schema["anyOf"]:
                if alt.get("type") != "null":
                    return resolve(alt)
        return schema

    routes: list[Route] = []
    for path, ops in spec["paths"].items():
        if not path.startswith(API):
            continue
        rx = re.compile("^" + re.sub(r"\\\{[^}]+\\\}", r"[^/]+", re.escape(path)) + "$")
        for method, op in ops.items():
            qs = {p["name"] for p in op.get("parameters", []) if p.get("in") == "query"}
            qreq = {p["name"] for p in op.get("parameters", []) if p.get("in") == "query" and p.get("required")}
            props: set[str] | None = None
            req: set[str] = set()
            content = op.get("requestBody", {}).get("content", {})
            js = content.get("application/json")
            if js:
                sch = resolve(js.get("schema", {}))
                if sch.get("properties") is not None and sch.get("additionalProperties") is not True:
                    props = set(sch["properties"])
                    req = set(sch.get("required", []))
                    if op.get("requestBody", {}).get("required") is False:
                        req = set()  # the whole body is optional
            routes.append(Route(method.upper(), path, rx, qs, qreq, props, req))
    routes += hidden_routes()
    return routes


def hidden_routes() -> list[Route]:
    """Routes left out of the schema (include_in_schema=False) are still routes the UI may call."""
    import importlib  # noqa: PLC0415
    import pkgutil  # noqa: PLC0415

    from fastapi.routing import APIRoute, APIRouter  # noqa: PLC0415

    import service.api as api_pkg  # noqa: PLC0415

    out: list[Route] = []
    for info in pkgutil.iter_modules(api_pkg.__path__):
        mod = importlib.import_module(f"service.api.{info.name}")
        for obj in vars(mod).values():
            if not isinstance(obj, APIRouter):
                continue
            for r in obj.routes:
                if not isinstance(r, APIRoute) or r.include_in_schema:
                    continue
                path = r.path if r.path.startswith(obj.prefix) else obj.prefix + r.path
                if not path.startswith(API):
                    continue
                rx = re.compile("^" + re.sub(r"\\\{[^}]+\\\}", r"[^/]+", re.escape(path)) + "$")
                qs = {q.alias or q.name for q in r.dependant.query_params}
                qreq = {q.alias or q.name for q in r.dependant.query_params if q.field_info.is_required()}
                out += [Route(m, path, rx, qs, qreq, None, set()) for m in r.methods]
    return out


def check_api(verbose: bool, unused: bool) -> list[str]:
    files = sorted(p for p in UI_SRC.rglob("*") if p.suffix in (".ts", ".tsx"))
    calls = ui_calls(files)
    routes = load_routes()
    fails: list[str] = []
    for c in calls:
        cpath = c.path.replace("{}", "x")
        matches = [r for r in routes if r.method == c.method and r.rx.match(cpath)]
        # a literal segment beats a parameter: /meetings/search must not count as /meetings/{mid}
        matches.sort(key=lambda r: r.path.count("{"))
        where = f"{c.file}:{c.line}: {c.method} {c.path.replace('{}', '{..}')}"
        if not matches:
            other = [r.method for r in routes if r.rx.match(cpath)]
            hint = f" (the route exists for {', '.join(sorted(other))})" if other else ""
            fails.append(f"{where}: no such route{hint}")
            continue
        r = matches[0]
        r.used = True
        for q in sorted(c.query - r.query - CACHE_BUST):
            fails.append(f"{where}: query '{q}' is not a parameter of {r.path}")
        for q in sorted(r.query_required - c.query):
            fails.append(f"{where}: required query '{q}' is never sent")
        if c.body_known and r.body_props is not None:
            sent = c.body.names if c.body else set()
            for k in sorted(sent - r.body_props):
                fails.append(f"{where}: body field '{k}' is not in the route's model (silently dropped)")
            if not (c.body and c.body.dynamic):
                for k in sorted(r.body_required - sent):
                    fails.append(f"{where}: required body field '{k}' is never sent")
        if verbose:
            print(f"ok   {where} -> {r.path}")
    if unused:
        for r in sorted(routes, key=lambda r: r.path):
            if not r.used:
                print(f"unused {r.method:6} {r.path}")
    print(f"wiring: {len(calls)} UI calls against {len(routes)} routes")
    return fails


def check_ws() -> list[str]:
    ui = "\n".join(p.read_text(encoding="utf-8") for p in UI_SRC.rglob("*") if p.suffix in (".ts", ".tsx"))
    wanted = set(re.findall(r"\bevent\s*===\s*\"([a-z_]+)\"", ui))
    host = "\n".join(p.read_text(encoding="utf-8") for p in (HOST / "service").rglob("*.py"))
    fails = []
    for ev in sorted(wanted - WS_EXEMPT):
        if not re.search(rf"[\"']{ev}[\"']", host):
            fails.append(f"WebSocket event '{ev}': the UI listens for it but the host never publishes it")
    return fails


def check_frames() -> list[str]:
    c = dict(re.findall(r"\bPIP_([A-Z0-9_]+)\s*=\s*(0x[0-9A-Fa-f]+)", HEADER.read_text(encoding="utf-8")))
    py_text = FRAMES.read_text(encoding="utf-8")
    body = py_text.split("class FrameType", 1)[1].split("\nclass ", 1)[0]
    py = dict(re.findall(r"^\s+([A-Z0-9_]+)\s*=\s*(0x[0-9A-Fa-f]+)", body, re.M))
    # the C enum of frame types sits between `typedef enum {` ... `} pip_frame_type_t`
    hdr = HEADER.read_text(encoding="utf-8")
    m = re.search(r"typedef enum\s*\{(.*?)\}\s*pip_type_t", hdr, re.S)
    if m:
        c = dict(re.findall(r"\bPIP_([A-Z0-9_]+)\s*=\s*(0x[0-9A-Fa-f]+)", m.group(1)))
    fails = []
    for name in sorted(set(c) | set(py)):
        if name not in py:
            fails.append(f"frame PIP_{name}: in pip_protocol.h, missing from frames.py")
        elif name not in c:
            fails.append(f"frame {name}: in frames.py, missing from pip_protocol.h")
        elif int(c[name], 16) != int(py[name], 16):
            fails.append(f"frame {name}: {c[name]} in pip_protocol.h but {py[name]} in frames.py")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unused", action="store_true", help="list routes no UI call reaches")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    fails = check_api(a.verbose, a.unused) + check_ws() + check_frames()
    for f in fails:
        print("FAIL", f)
    print(f"check_wiring: {'PASS' if not fails else 'FAIL'} ({len(fails)} problems)")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
