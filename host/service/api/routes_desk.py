"""Notes, tags, the upcoming feed, calendar connect, and questions about the day."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..calendar.agenda import logical_today, upcoming_feed
from ..calendar.ask import ask as ask_day
from ..meetings.local_ai import LocalAIError
from ..notes.store import NoteStore
from ..planner import PlannerError
from ..speech.cleanup import clean_text
from ..tags import COLORS, TagRepo
from .routes_core import svc

router = APIRouter(prefix="/api/v1")


def _notes(req: Request) -> NoteStore:
    return svc(req).notes


class FolderIn(BaseModel):
    name: str = Field(min_length=1, max_length=48)


class NoteIn(BaseModel):
    title: str = "Untitled"
    folder_id: str | None = None
    icon: str = "note"
    cover: str = "none"
    parent_id: str | None = None  # a page inside another page
    body_md: str = Field(default="", max_length=200_000)


class NotePatch(BaseModel):
    title: str | None = None
    folder_id: str | None = None
    parent_id: str | None = None
    icon: str | None = None
    cover: str | None = None
    starred: bool | None = None
    blocks: list[dict[str, Any]] | None = Field(default=None, max_length=400)
    body_md: str | None = Field(default=None, max_length=200_000)
    tag_hints: list[str] | None = None


class NoteResolveIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    create: bool = True  # a [[link]] to a page that doesn't exist yet makes it (Obsidian does the same)
    parent_id: str | None = None


class VoiceNoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    folder_id: str | None = None


class NoteSettingsIn(BaseModel):
    voice_note_ai: Literal["local", "off"]


class PromoteIn(BaseModel):
    as_kind: Literal["task", "reminder", "event"]
    title: str = Field(min_length=1, max_length=120)
    date: str | None = None
    time: str | None = Field(default=None, pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")


class TagIn(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    color: str = "neutral"


class TagItemIn(BaseModel):
    kind: Literal["task", "reminder", "note", "event"]
    id: str
    names: list[str] = Field(default_factory=list, max_length=8)


class OccurIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    done: bool = True


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    engine: str = Field(default="local", pattern="^(local|kimi)$")
    # the app keeps the conversation (chats.py): `save` starts a chat, `chat_id` continues one; other callers
    # (connected apps) ask without leaving anything in the user's chat list
    save: bool = False
    chat_id: str | None = Field(default=None, max_length=80)


class GoogleStart(BaseModel):
    client_id: str = Field(min_length=8, max_length=200)
    client_secret: str = ""


class ICloudIn(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    app_password: str = Field(min_length=8, max_length=64)


class ChooseIn(BaseModel):
    selected: list[str] = Field(default_factory=list)
    export_enabled: bool = True


@router.get("/notes")
def list_notes(req: Request, folder_id: str | None = None) -> dict[str, Any]:
    store = _notes(req)
    return {"folders": store.folders(), "notes": store.notes(folder_id)}


@router.post("/notes/folders")
def add_folder(body: FolderIn, req: Request) -> dict[str, Any]:
    return _notes(req).add_folder(body.name)


@router.post("/notes")
def create_note(body: NoteIn, req: Request) -> dict[str, Any]:
    return _notes(req).create(body.title, body.folder_id, body.icon, body.cover)


@router.get("/notes/{nid}")
def get_note(nid: str, req: Request) -> dict[str, Any]:
    note = _notes(req).get(nid)
    if note is None:
        raise HTTPException(404, "note not found")
    note["tags"] = TagRepo(svc(req).db).for_items("note", [nid]).get(nid, [])
    return note


@router.patch("/notes/{nid}")
def patch_note(nid: str, body: NotePatch, req: Request) -> dict[str, Any]:
    note = _notes(req).update(nid, **body.model_dump(exclude_unset=True))
    if note is None:
        raise HTTPException(404, "note not found")
    return note


@router.delete("/notes/{nid}")
def delete_note(nid: str, req: Request) -> dict[str, bool]:
    if not _notes(req).delete(nid):
        raise HTTPException(404, "note not found")
    return {"deleted": True}


@router.post("/notes/{nid}/dictate")
async def dictate(nid: str, req: Request) -> dict[str, Any]:
    """PCM16 mono at 16 kHz. Cleaned, then appended as a paragraph. Does not plan a task."""
    pcm = await req.body()
    if len(pcm) < 1600:
        raise HTTPException(400, "That recording was too short.")
    s = svc(req)
    try:
        heard = await asyncio.to_thread(s.stt.transcribe, pcm)
    except Exception as exc:
        raise HTTPException(502, "Couldn't transcribe that.") from exc
    text = clean_text(heard or "", s.vocabulary()).strip()
    if not text:
        raise HTTPException(422, "No words came through. Try again a little closer to the microphone.")
    note = _notes(req).append_block(nid, "paragraph", text)
    if note is None:
        raise HTTPException(404, "note not found")
    return {"text": text, "note": note}


@router.post("/notes/{nid}/promote")
def promote_note(nid: str, body: PromoteIn, req: Request) -> dict[str, Any]:
    """The user turns a note, or a line of one, into a task, a reminder, or a calendar item. Never automatic."""
    s = svc(req)
    if _notes(req).get(nid) is None:
        raise HTTPException(404, "note not found")
    day = body.date or datetime.now(s.manager.tz).date().isoformat()
    title = body.title.strip()[:64]
    if body.as_kind == "task":
        note = _notes(req).get(nid) or {}
        tid = s.manager.tasks.create_task(title, [{"title": title, "duration_min": 25}], day, s.manager.tz.key,
                                          start_hhmm=body.time or None, source="note", source_ref=nid,
                                          folder_id=note.get("folder_id"))
        s.library.link("task", tid, "note", nid)
        note_tags = [t["name"] for t in TagRepo(s.db).for_items("note", [nid]).get(nid, [])]
        if note_tags:  # the note's tags carry over, so the task and the note find each other
            TagRepo(s.db).set_item("task", tid, note_tags)
        else:
            TagRepo(s.db).apply_suggestions("task", tid, title, s.vocabulary())
        s.manager.changed()
        return {"as": "task", "id": tid, "title": title}
    when = body.time or "09:00"
    local = datetime.strptime(f"{day}T{when}", "%Y-%m-%dT%H:%M").replace(tzinfo=s.manager.tz)
    due = local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    rid = s.manager.tasks.add_reminder(title, due, s.manager.tz.key)
    s.manager.changed()
    return {"as": "reminder" if body.as_kind == "reminder" else "event", "id": rid, "title": title}


@router.get("/folders")
def list_folders(req: Request) -> dict[str, Any]:
    """Folders (shared by notes, tasks and reminders) with how many open items each holds: the sidebar lists them."""
    return {"folders": svc(req).library.folders()}


@router.post("/folders")
def new_folder(body: FolderIn, req: Request) -> dict[str, Any]:
    f = _notes(req).add_folder(body.name)
    svc(req).manager.changed()
    return f


@router.get("/folders/{fid}")
def folder_page(fid: str, req: Request) -> dict[str, Any]:
    s = svc(req)
    f = s.library.folder(fid)
    if f is None:
        raise HTTPException(404, "folder not found")
    tasks = [t for t in s.manager.tasks.list_tasks() if t.get("folder_id") == fid]
    tags = TagRepo(s.db)
    by_task = tags.for_items("task", [t["id"] for t in tasks])
    for t in tasks:
        t["tags"] = by_task.get(t["id"], [])
    reminders = s.library.folder_reminders(fid)
    by_rem = tags.for_items("reminder", [r["id"] for r in reminders])
    for r in reminders:
        r["tags"] = by_rem.get(r["id"], [])
    return {"folder": f, "notes": _notes(req).notes(fid), "tasks": tasks, "reminders": reminders}


@router.patch("/folders/{fid}")
def rename_folder(fid: str, body: FolderIn, req: Request) -> dict[str, bool]:
    if not svc(req).library.rename_folder(fid, body.name):
        raise HTTPException(404, "folder not found")
    svc(req).manager.changed()
    return {"renamed": True}


@router.delete("/folders/{fid}")
def delete_folder(fid: str, req: Request) -> dict[str, bool]:
    """The folder goes; its notes, tasks and reminders stay, in no folder."""
    if not svc(req).library.delete_folder(fid):
        raise HTTPException(404, "folder not found")
    svc(req).manager.changed()
    return {"deleted": True}


class LinkIn(BaseModel):
    a_kind: Literal["task", "note", "reminder", "meeting"]
    a_id: str
    b_kind: Literal["task", "note", "reminder", "meeting"]
    b_id: str


@router.post("/links")
def add_link(body: LinkIn, req: Request) -> dict[str, bool]:
    svc(req).library.link(body.a_kind, body.a_id, body.b_kind, body.b_id)
    svc(req).manager.changed()
    return {"linked": True}


@router.delete("/links")
def remove_link(body: LinkIn, req: Request) -> dict[str, bool]:
    ok = svc(req).library.unlink(body.a_kind, body.a_id, body.b_kind, body.b_id)
    svc(req).manager.changed()
    return {"unlinked": ok}


@router.get("/tasks/{tid}/related")
def task_related(tid: str, req: Request) -> dict[str, Any]:
    """The task's meeting (when it came from one), its linked notes, and notes and tasks sharing its tags."""
    s = svc(req)
    task = s.manager.tasks.get_task(tid)
    if task is None:
        raise HTTPException(404, "task not found")
    tag_ids = [t["id"] for t in TagRepo(s.db).for_items("task", [tid]).get(tid, [])]
    return s.library.related(task, tag_ids)


@router.get("/tags")
def list_tags(req: Request) -> dict[str, Any]:
    return {"tags": TagRepo(svc(req).db).list(), "colors": list(COLORS)}


@router.post("/tags")
def add_tag(body: TagIn, req: Request) -> dict[str, Any]:
    return TagRepo(svc(req).db).ensure(body.name, body.color)


@router.patch("/tags/{tid}")
def patch_tag(tid: str, body: TagIn, req: Request) -> dict[str, Any]:
    row = TagRepo(svc(req).db).rename(tid, body.name, body.color)
    if row is None:
        raise HTTPException(404, "tag not found")
    return row


@router.put("/tags/item")
def set_item_tags(body: TagItemIn, req: Request) -> dict[str, Any]:
    tags = TagRepo(svc(req).db).set_item(body.kind, body.id, body.names)
    svc(req).manager.changed()  # lists that show tags (Tasks, a folder) reload
    return {"tags": tags}


@router.post("/tasks/{tid}/occurrence")
def occurrence(tid: str, body: OccurIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    task = s.manager.tasks.get_task(tid)
    if task is None:
        raise HTTPException(404, "task not found")
    s.manager.tasks.mark_occurrence(tid, body.date, body.done)
    s.manager.changed()
    return s.manager.tasks.get_task(tid) or {}


@router.get("/agenda/upcoming")
def upcoming(req: Request, days: int = 30) -> dict[str, Any]:
    s = svc(req)
    m = s.manager
    today = logical_today(datetime.now(m.tz))
    tasks, rems, alarms = m.tasks.list_tasks(), m.tasks.reminders(include_done=True), m.alarms.list()
    events = s.calendar.events_for(today.isoformat(), days)
    groups = upcoming_feed(tasks, rems, alarms, today, m.tz, days, events)
    # meeting action items with a date that are still to decide (yours and unowned ones), as on the Calendar
    from ..meetings.actions import calendar_items

    from_meetings = calendar_items(s.meetings.repo.all_with_summaries(), today, max(1, min(days, 60)), False)
    for group in groups:
        extra = from_meetings.get(group["date"], [])
        if extra:
            group["items"] = sorted(group["items"] + extra,
                                    key=lambda i: (not i.get("active"), i.get("hhmm") or "99:99"))
    repo = TagRepo(s.db)
    by_kind = {k: repo.for_items(name, [i["id"] for g in groups for i in g["items"] if i.get("kind") == k])
               for k, name in ((0, "task"), (1, "reminder"))}
    for group in groups:
        for item in group["items"]:
            if item.get("kind") in by_kind:
                item["tags"] = by_kind[item["kind"]].get(item["id"], [])
    # the host's clock, so "in 25 min" and the meter agree with the user's time zone, not the browser's
    return {"today": today.isoformat(), "now": datetime.now(m.tz).strftime("%H:%M"), "groups": groups}


@router.post("/agenda/ask")
async def agenda_ask(body: AskIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    m = s.manager
    today = logical_today(datetime.now(m.tz))
    groups = upcoming_feed(m.tasks.list_tasks(), m.tasks.reminders(include_done=True), m.alarms.list(),
                           today, m.tz, 14, s.calendar.events_for(today.isoformat(), 14))
    notes = s.notes.search(body.question)
    earlier = s.chats.history(body.chat_id) if body.chat_id else []

    def llm_local(system: str, user: str) -> str:
        return s.local_ai.chat_text(system, user, "day_question")

    def llm_kimi(system: str, user: str) -> str:
        return str(s.planner().chat_text(system, user, "day_question"))

    try:
        if body.engine == "kimi":
            result = await asyncio.to_thread(ask_day, body.question, groups, notes, llm_kimi, earlier)
            result["engine"] = "kimi"
        else:
            result = await asyncio.to_thread(ask_day, body.question, groups, notes, llm_local, earlier)
            result["engine"] = s.local_ai.engine
    except LocalAIError as exc:
        raise HTTPException(503, f"Local AI couldn't answer: {exc}") from exc
    except PlannerError as exc:
        raise HTTPException(502, f"Kimi couldn't answer: {exc}") from exc
    if body.save or body.chat_id:
        result["chat_id"] = s.chats.append(body.chat_id, [
            {"who": "you", "text": body.question},
            {"who": "pip", "text": str(result.get("answer") or ""), "engine": result["engine"]}], title=body.question)
    return result


# ---- chats (Recent): Ask PIP conversations + day readouts, closed to connected apps' keys (access/apps.py) ------

@router.get("/chats")
def chats(req: Request) -> dict[str, Any]:
    return {"chats": svc(req).chats.list()}


@router.get("/chats/{chat_id}")
def chat(chat_id: str, req: Request) -> dict[str, Any]:
    found = svc(req).chats.get(chat_id)
    if found is None:
        raise HTTPException(404, "chat not found")
    return found


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: str, req: Request) -> dict[str, bool]:
    svc(req).chats.delete(chat_id)
    return {"ok": True}


class ChatImport(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    kind: Literal["ask", "day"]
    title: str = Field(default="", max_length=200)
    at: str = Field(default="", max_length=40)
    lines: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


class ChatsImportIn(BaseModel):
    chats: list[ChatImport] = Field(default_factory=list, max_length=100)
    removed: list[str] = Field(default_factory=list, max_length=200)


@router.post("/chats/import")
def import_chats(body: ChatsImportIn, req: Request) -> dict[str, int]:
    """Chats an earlier app version kept only in the window's own storage: moved here once, so every window sees
    them. Ones already here, or removed, are left alone."""
    store = svc(req).chats
    for chat_id in body.removed:
        if store.get(chat_id[:80]) is None:
            store.delete(chat_id[:80])
    n = sum(store.put(c.id, c.kind, c.title, c.lines, c.at, replace=False) for c in body.chats)
    return {"imported": n}


@router.get("/sync/calendars")
def sync_status(req: Request) -> dict[str, Any]:
    return svc(req).calendar.status()


@router.post("/sync/calendars/google/start")
def google_start(body: GoogleStart, req: Request) -> dict[str, str]:
    try:
        return svc(req).calendar.start_google(body.client_id, body.client_secret)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/sync/calendars/google/pending")
def google_pending(req: Request) -> dict[str, Any]:
    pending = svc(req).calendar.status().get("pending") or {"status": "idle", "error": ""}
    return pending


@router.post("/sync/calendars/icloud")
def icloud_connect(body: ICloudIn, req: Request) -> dict[str, Any]:
    try:
        return svc(req).calendar.connect_icloud(body.email, body.app_password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, "Couldn't reach iCloud. Check the app-specific password and try again.") from exc


@router.put("/sync/calendars/{aid}")
def sync_choose(aid: str, body: ChooseIn, req: Request) -> dict[str, Any]:
    return svc(req).calendar.choose(aid, body.selected, body.export_enabled)


@router.delete("/sync/calendars/{aid}")
def sync_disconnect(aid: str, req: Request) -> dict[str, bool]:
    if not svc(req).calendar.disconnect(aid):
        raise HTTPException(404, "calendar account not found")
    return {"deleted": True}


@router.post("/sync/calendars/run")
async def sync_now(req: Request) -> dict[str, Any]:
    return await asyncio.to_thread(svc(req).calendar.sync_all)
