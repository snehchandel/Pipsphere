"""MCP server (ADR-042): lets AI assistants (Claude Desktop, Claude Code, any MCP client) use PIP's meetings,
tasks and recorder.

Every tool is a thin call to PIP's own REST API, so the access guard checks permissions in one place:
- over HTTP (`/mcp` on the host): the call goes in-process (ASGI) with the caller's access key, if it sent one;
- over stdio (`python -m service.mcp_stdio`, `Pipsphere.exe --mcp`): the call goes to http://127.0.0.1:18421 with
  `PIP_MCP_KEY` if set (without a key a local assistant has the desktop app's own rights)."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

INSTRUCTIONS = """Pipsphere is the user's desk companion. It records meetings (on this computer, a phone or a PIP board),
transcribes them on this computer with speakers told apart, and summarises them. It also holds the user's tasks,
calendar, reminders and alarms. Use search_meetings for exact words, ask_meetings for questions across meetings,
get_meeting for one meeting's summary or transcript. Times in transcripts are mm:ss from the start."""

Client = Callable[[Context | None], httpx.AsyncClient]


class PipError(ToolError):
    """Shown to the assistant as the tool's error text."""


def _key_from(ctx: Context | None) -> str:
    try:
        req = ctx.request_context.request if ctx else None
    except ValueError:
        return ""
    if req is None:
        return ""
    auth = req.headers.get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else req.headers.get("x-pip-key", "")


async def _call(client: httpx.AsyncClient, method: str, path: str, **kw: Any) -> Any:
    async with client:
        r = await client.request(method, "/api/v1" + path, **kw)
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text[:200]
        raise PipError(f"Pipsphere said {r.status_code}: {detail}")
    if "json" in r.headers.get("content-type", ""):
        return r.json()
    return r.text


def _clock(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def transcript_text(m: dict[str, Any], start: int = 0, limit: int = 400) -> str:
    names = {sp["key"]: sp["name"] for sp in m.get("speakers", [])}
    segs = m.get("segments", [])[start:start + limit]
    lines = [f"[{_clock(s['start_s'])}] {names.get(s['speaker_key'], s['speaker_key'])}: {s['text']}" for s in segs]
    more = len(m.get("segments", [])) - start - len(segs)
    if more > 0:
        lines.append(f"... {more} more lines (call again with start={start + len(segs)})")
    return "\n".join(lines)


def summary_text(m: dict[str, Any]) -> str:
    s = m.get("summary")
    if not s:
        return f"No summary yet (summary status: {m.get('summary_status', 'NONE')})."
    if s.get("markdown"):
        return str(s["markdown"])
    out = []
    if s.get("outcome"):
        out.append(f"Outcome: {s['outcome']}")
    out.append(str(s.get("summary", "")))
    for title, key in (("Key points", "key_points"), ("Decisions", "decisions")):
        if s.get(key):
            out.append(f"\n{title}:\n" + "\n".join(f"- {x}" for x in s[key]))
    if s.get("action_items"):
        out.append("\nAction items:\n" + "\n".join(
            f"{i}. {a.get('text') or a.get('task')}" + (f" (owner: {a['owner']})" if a.get("owner") else "")
            + (f" (due {a['due_date']})" if a.get("due_date") else "") + f" [{a.get('status', 'open')}]"
            for i, a in enumerate(s["action_items"])))
    return "\n".join(out)


def build(client: Client) -> MCPServer:
    mcp: MCPServer = MCPServer("Pipsphere", instructions=INSTRUCTIONS, version="1.0", log_level="WARNING")

    @mcp.tool()
    async def list_meetings(limit: int = 20, ctx: Context | None = None) -> str:
        """Recent meetings, newest first: id, title, date, length, status, speakers."""
        data = await _call(client(ctx), "GET", "/meetings")
        rows = [m for m in data["meetings"] if not m.get("archived")][: max(1, min(limit, 100))]
        if not rows:
            return "No meetings yet."
        return "\n".join(f"{m['id']} | {m['title']} | {m['started_at'][:16].replace('T', ' ')} UTC | "
                         f"{_clock(m.get('duration_s') or 0)} | {m['status']}"
                         + (f" | {', '.join(m['speaker_names'])}" if m.get("speaker_names") else "") for m in rows)

    @mcp.tool()
    async def get_meeting(meeting_id: str, part: str = "summary", start: int = 0, ctx: Context | None = None) -> str:
        """One meeting. part = "summary" (default), "transcript" (speaker-labelled lines with times; pages of 400
        lines, use start) or "both"."""
        m = await _call(client(ctx), "GET", f"/meetings/{meeting_id}")
        head = f"# {m['title']}\n{m['started_at'][:16].replace('T', ' ')} UTC, {_clock(m.get('duration_s') or 0)}, " \
               f"speakers: {', '.join(sp['name'] for sp in m.get('speakers', [])) or 'unknown'}\n"
        if m["status"] != "READY":
            return head + f"Not ready yet: {m['status']}."
        body = []
        if part in ("summary", "both"):
            body.append("## Summary\n" + summary_text(m))
        if part in ("transcript", "both"):
            body.append("## Transcript\n" + transcript_text(m, start))
        return head + "\n\n".join(body)

    @mcp.tool()
    async def search_meetings(query: str, limit: int = 10, ctx: Context | None = None) -> str:
        """Exact words across all transcripts and summaries (no AI). Best passages first."""
        data = await _call(client(ctx), "GET", "/meetings/search", params={"q": query, "limit": limit})
        if not data["hits"]:
            return "Nothing found."
        return "\n".join(f"{h['meeting_id']} | {h['title']} {h.get('date', '')}"
                         + (f" @ {h['at']}" if h.get("at") else "") + (f" | {h['speaker']}" if h.get("speaker") else "")
                         + f"\n  {h['snippet'].replace('**', '')}" for h in data["hits"])

    @mcp.tool()
    async def ask_meetings(question: str, meeting_id: str | None = None, topic: str | None = None,
                           person: str | None = None, series: str | None = None, folder: str | None = None,
                           ctx: Context | None = None) -> str:
        """Answer a question from the matching meeting passages, using the AI on this PC. Sources are listed.
        Optionally only the meetings of one topic, person, recurring series or folder (its name, e.g. "Work")."""
        data = await _call(client(ctx), "POST", "/meetings/ask", json={
            "question": question, "meeting_id": meeting_id, "topic": topic, "person": person, "series": series,
            "folder": folder},
                           timeout=300)
        src = "; ".join(f"{s['title']}" + (f" @ {s['at']}" if s.get("at") else "") for s in data.get("sources", []))
        return data["answer"] + (f"\n\nSources: {src}" if src else "")

    @mcp.tool()
    async def list_action_items(include_done: bool = False, ctx: Context | None = None) -> str:
        """Action items from every summarised meeting (undecided first, the user's own first)."""
        data = await _call(client(ctx), "GET", "/meetings/actions")
        # undecided = status "new" and not ticked off (the others became a task/reminder/parked item or were dismissed)
        items = [i for i in data["items"] if include_done or (i.get("status", "new") == "new" and not i.get("done"))]
        if not items:
            return "No open action items."
        return "\n".join(f"{i['meeting_id']}#{i['index']} | {i.get('text') or i.get('task')}"
                         + (f" | owner {i['owner']}" if i.get("owner") else "")
                         + (f" | due {i['due_date']}" if i.get("due_date") else "") + f" | {i.get('status', 'open')}"
                         for i in items)

    @mcp.tool()
    async def update_action_item(meeting_id: str, index: int, status: str | None = None, owner: str | None = None,
                                 due_date: str | None = None, ctx: Context | None = None) -> str:
        """Change one action item: status (open, done, dropped), owner, or due_date (YYYY-MM-DD)."""
        # the API keeps "open"/"dropped" as status new/dismissed and "done" as its own flag
        body: dict[str, Any] = {k: v for k, v in {"owner": owner, "due_date": due_date}.items() if v is not None}
        if status is not None:
            if status not in ("open", "done", "dropped"):
                return "status must be open, done or dropped."
            body.update({"status": "new", "done": False} if status == "open" else
                        {"done": True} if status == "done" else {"status": "dismissed"})
        await _call(client(ctx), "PATCH", f"/meetings/{meeting_id}/actions/{index}", json=body)
        return "Updated."

    @mcp.tool()
    async def list_summary_templates(ctx: Context | None = None) -> str:
        """Summary formats that summarize_meeting can use."""
        data = await _call(client(ctx), "GET", "/meetings/templates")
        return "\n".join(f"{t['id']} | {t['name']} | {t['description']}" for t in data["templates"])

    @mcp.tool()
    async def summarize_meeting(meeting_id: str, template: str | None = None, ctx: Context | None = None) -> str:
        """(Re)make a meeting's summary on this PC, optionally in another format (see list_summary_templates).
        It runs in the background; get_meeting shows it when done."""
        await _call(client(ctx), "POST", f"/meetings/{meeting_id}/summarize", json={"engine": "local", "template": template})
        return "Summary started."

    @mcp.tool()
    async def import_audio(path: str, title: str = "", ctx: Context | None = None) -> str:
        """Transcribe an audio or video file on this PC (wav, mp3, m4a, ogg, flac, webm, mp4...)."""
        f = Path(path).expanduser()
        if not f.is_file():
            return f"No file at {f}."
        data = await _call(client(ctx), "POST", "/meetings/import", params={"filename": f.name, "title": title or f.stem},
                           content=f.read_bytes(), timeout=600)
        return f"Imported as meeting {data['id']}; transcription is queued."

    @mcp.tool()
    async def recording_sources(ctx: Context | None = None) -> str:
        """What can record a meeting right now: this PC's microphones, the PC's own sound, PIP, phones."""
        data = await _call(client(ctx), "GET", "/recording/sources")
        return json.dumps(data, indent=1)

    @mcp.tool()
    async def start_recording(source: str = "pc", mic: str | None = None, with_pc_sound: bool = True,
                              title: str = "", ctx: Context | None = None) -> str:
        """Start recording a meeting on this PC. source "pc"; mic = a microphone id from recording_sources (default:
        the Windows default); with_pc_sound also records what the PC plays (a Teams/Zoom call) on its own track."""
        data = await _call(client(ctx), "POST", "/recording/start",
                           json={"source": source, "mic": mic, "system_audio": with_pc_sound, "title": title})
        return f"Recording meeting {data['meeting_id']}."

    @mcp.tool()
    async def pause_recording(resume: bool = False, ctx: Context | None = None) -> str:
        """Pause (or resume, with resume=true) the recording running on this PC."""
        await _call(client(ctx), "POST", "/recording/resume" if resume else "/recording/pause")
        return "Resumed." if resume else "Paused."

    @mcp.tool()
    async def stop_recording(ctx: Context | None = None) -> str:
        """Stop the recording running on this PC; it is then transcribed and summarised."""
        data = await _call(client(ctx), "POST", "/recording/stop")
        return f"Stopped. Meeting {data.get('meeting_id')} is queued for transcription."

    @mcp.tool()
    async def get_today(ctx: Context | None = None) -> str:
        """Today's focus task and steps, calendar items, reminders and alarms."""
        from datetime import UTC, datetime
        from zoneinfo import ZoneInfo

        st = await _call(client(ctx), "GET", "/state")
        try:  # "today" in the user's time zone (Settings), not the PC clock's
            today = datetime.now(UTC).astimezone(ZoneInfo(st.get("timezone") or "UTC")).date()
        except (KeyError, ValueError):
            today = datetime.now().date()
        cal = await _call(client(ctx), "GET", "/calendar", params={"start": today.isoformat(), "days": 1})
        task = st.get("active_task") or {}
        lines = [f"Focus: {task.get('title')}" if task else "No focus task."]
        for s in task.get("steps", []):
            lines.append(f"  [{'x' if s.get('status') == 'COMPLETED' else ' '}] {s.get('title')}")
        for d in cal:
            for it in d.get("items", []):
                lines.append(f"{it.get('hhmm') or '--:--'} {it.get('title')}")
        return "\n".join(lines)

    @mcp.tool()
    async def plan_brain_dump(text: str, ctx: Context | None = None) -> str:
        """Turn the user's brain dump into a focus task with small steps, alarms and reminders (Kimi plans it)."""
        data = await _call(client(ctx), "POST", "/tasks/plan", json={"text": text}, timeout=200)
        return json.dumps(data.get("plan", data), indent=1)[:4000]

    return mcp


def asgi_client(app: Any) -> Client:
    """In-process: the tool's request goes straight into the FastAPI app with the MCP caller's key."""

    def make(ctx: Context | None) -> httpx.AsyncClient:
        key = _key_from(ctx)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 0)),
                                 base_url="http://127.0.0.1", timeout=60,
                                 headers={"authorization": f"Bearer {key}"} if key else {})
    return make


def http_client(base_url: str, key: str = "") -> Client:
    def make(ctx: Context | None) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=base_url, timeout=60, headers={"authorization": f"Bearer {key}"} if key else {})
    return make
