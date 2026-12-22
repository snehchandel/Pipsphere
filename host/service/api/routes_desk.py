"""Notes, tags, the upcoming feed, calendar connect, and questions about the day."""
from __future__ import annotations

import asyncio
import re
import secrets
import struct
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..calendar.agenda import logical_today, upcoming_feed
from ..calendar.ask import ask as ask_day
from ..capture.pc import choose_mic, list_sources
from ..meetings.local_ai import LocalAIError
from ..notes.items import KINDS as ITEM_KINDS
from ..notes.items import NoteItems
from ..notes.recording import seconds
from ..notes.store import NoteStore
from ..planner import PlannerError
from ..protocol.frames import AckStatus, Activity, FrameType
from ..speech.cleanup import clean_text
from ..tags import COLORS, TagRepo
from .routes_core import svc
from .routes_recording import default_mic_pref
from .uploads import receive_to_temp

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


class CalendarLinkIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


class ICloudIn(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    app_password: str = Field(min_length=8, max_length=64)


class ChooseIn(BaseModel):
    selected: list[str] = Field(default_factory=list)
    export_enabled: bool = True


@router.get("/notes")
def list_notes(req: Request, folder_id: str | None = None) -> dict[str, Any]:
    """Every page (or one folder's) for the sidebar tree, plus recently opened pages. Favourites are `starred`."""
    store = _notes(req)
    return {"folders": store.folders(), "notes": store.notes(folder_id), "recent": store.recent()}


@router.post("/notes/folders")
def add_folder(body: FolderIn, req: Request) -> dict[str, Any]:
    return _notes(req).add_folder(body.name)


@router.post("/notes")
def create_note(body: NoteIn, req: Request) -> dict[str, Any]:
    return _notes(req).create(body.title, body.folder_id, body.icon, body.cover, parent_id=body.parent_id,
                              body_md=body.body_md)


@router.get("/notes/search")
def search_notes(req: Request, q: str = "") -> dict[str, Any]:
    """Full-text search over titles and text (every word, word starts match), titles ranked first."""
    return {"query": q, "results": _notes(req).find(q[:200])}


@router.get("/notes/mentions")
def note_mentions(req: Request, q: str = "") -> dict[str, Any]:
    """Open tasks and reminders for an @mention."""
    return {"items": _notes(req).mention_candidates(q[:80])}


@router.get("/notes/mention/{kind}/{item_id}")
def mention_target(kind: Literal["task", "reminder"], item_id: str, req: Request) -> dict[str, Any]:
    """Where a mention opens: the task on Tasks, the reminder on its calendar day."""
    s = svc(req)
    if kind == "task":
        row = s.db.one("SELECT id FROM tasks WHERE id=?", (item_id,))
        if row is None:
            raise HTTPException(404, "That task is gone.")
        return {"path": f"/tasks?open={item_id}"}
    row = s.db.one("SELECT due_utc FROM reminders WHERE id=?", (item_id,))
    if row is None:
        raise HTTPException(404, "That reminder is gone.")
    try:
        day = datetime.fromisoformat(str(row["due_utc"]).replace("Z", "+00:00")).astimezone(s.manager.tz).date()
    except ValueError:
        day = datetime.now(s.manager.tz).date()
    return {"path": f"/calendar?date={day.isoformat()}&item={item_id}"}


@router.post("/notes/resolve")
def resolve_note(body: NoteResolveIn, req: Request) -> dict[str, Any]:
    """The page a [[link]] names; made (empty) when it doesn't exist and `create` is set."""
    store = _notes(req)
    hit = store.by_title(body.title)
    if hit:
        return {"id": hit["id"], "title": hit["title"], "created": False}
    if not body.create:
        raise HTTPException(404, "No page has that title.")
    note = store.create(body.title, parent_id=body.parent_id)
    return {"id": note["id"], "title": note["title"], "created": True}


@router.get("/notes/settings")
def note_settings(req: Request) -> dict[str, Any]:
    s = svc(req)
    return {"voice_note_ai": str(s.settings.prefs().get("voice_note_ai") or "local"),
            "local_ai": s.local_ai.status() if hasattr(s, "local_ai") else {"running": False}}


@router.put("/notes/settings")
def put_note_settings(body: NoteSettingsIn, req: Request) -> dict[str, Any]:
    svc(req).settings.save_prefs(voice_note_ai=body.voice_note_ai)
    return {"voice_note_ai": body.voice_note_ai}


@router.post("/notes/voice")
async def voice_note_from_text(body: VoiceNoteIn, req: Request) -> dict[str, Any]:
    """What was said (a transcript) -> a tidied page, the same way a voice note from PIP is made."""
    s = svc(req)
    note = await asyncio.to_thread(s.voice_notes.make, body.text, "dictation", body.folder_id)
    s.hub.publish("notes_updated", {"id": note["id"], "source": "dictation"})
    return note


# ---- a long note on PIP's microphone, started and stopped from the app (ADR-054) -----------------------------
NOTE_RECORD_FW = (1, 13, 0)  # LISTEN `activity` + RECORD_STOP
RECORD_STOP = int(getattr(FrameType, "RECORD_STOP", 0x25))  # host -> PIP: end the recording in progress


def _version(v: Any) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v).split("-")[0].split(".")[:3])
    except ValueError:
        return ()


def _can_record(s: Any) -> tuple[bool, str]:
    if not s.link.linked:
        return False, "PIP isn't connected."
    fw = s.link.telemetry.get("fw_ver")
    if not fw:
        return False, "Waiting for PIP to report its firmware."
    if _version(fw) < NOTE_RECORD_FW:
        return False, f"Update PIP to firmware {'.'.join(map(str, NOTE_RECORD_FW))} or newer to record from here."
    return True, ""


def _note_mic(s: Any) -> tuple[dict[str, Any], str]:
    """The microphone a note records on (the app's default, routes_recording.default_mic_pref) and, when PIP is the
    default but can't record right now, why."""
    pref = default_mic_pref(s)
    pip_ok, pip_why = _can_record(s)
    if pref == "pip" and pip_ok:
        return {"kind": "pip", "name": "PIP"}, ""
    return choose_mic(pref, pip_ok, list_sources()["microphones"]), pip_why if pref == "pip" else ""


@router.get("/notes/record")
def note_record_status(req: Request) -> dict[str, Any]:
    """The note recording: idle, recording (seconds), transcribing / tidying (progress), saved, empty, failed, and
    the microphone a new one would use (`mic`: PIP, or this PC's when PIP isn't connected or isn't the default)."""
    s = svc(req)
    mic, pip_why = _note_mic(s)
    busy = s.pc_recorder.active and s.pc_recorder.kind != "note"
    ok = mic["kind"] != "none" and not (mic["kind"] == "pc" and busy)
    why = ("No microphone found. Plug one in and try again." if mic["kind"] == "none"
           else "A meeting is recording on this computer." if not ok else "")
    return {**s.note_recorder.recording(), "can_start": ok, "why": why, "mic": mic, "pip_why": pip_why,
            "firmware": s.link.telemetry.get("fw_ver") if s.link.linked else None}


@router.post("/notes/record/start")
async def note_record_start(req: Request, into: str | None = None) -> dict[str, Any]:
    """Record a note with no time limit until Stop: on PIP (or a KEY hold there) when PIP is the app's microphone and
    connected, else on this PC's microphone. `into` = a page id: dictation, the words are added to that page
    instead of becoming a new note."""
    s = svc(req)
    if into and _notes(req).get(into) is None:
        raise HTTPException(404, "note not found")
    mic, _ = await asyncio.to_thread(_note_mic, s)
    if mic["kind"] == "none":
        raise HTTPException(409, "No microphone found. Plug one in and try again.")
    if s.note_recorder.recording().get("state") == "recording":
        raise HTTPException(409, "A voice note is already recording. Stop it first.")
    s.note_recorder.into(into)
    try:
        if mic["kind"] == "pc":
            try:
                await asyncio.to_thread(s.pc_recorder.start, mic["id"], False, "", s.note_recorder)
            except RuntimeError as e:
                raise HTTPException(409, "A meeting is recording on this computer. Stop it first.") from e
            except Exception as e:  # no microphone, audio service down
                raise HTTPException(503, f"Couldn't open the microphone: {e}") from e
            return s.note_recorder.recording()
        status = await s.link.request(FrameType.LISTEN, struct.pack("<HHHH", 0, 0, 0, int(Activity.NOTE)))
        if status is None:
            raise HTTPException(503, "PIP didn't answer. Check the connection and try again.")
        if status == AckStatus.DENIED:
            raise HTTPException(409, "PIP is busy (recording, ringing or showing a menu). Finish that first.")
        if status != AckStatus.OK:
            raise HTTPException(502, f"PIP refused to record (status {int(status)}).")
    except HTTPException:
        s.note_recorder.into(None)
        raise
    with s.manager.lock:  # PIP pauses a running focus step for the note, as for a meeting - the host agrees
        if s.manager.timer.state == "RUNNING":
            s.manager.timer_pause()
    return s.note_recorder.recording()


@router.post("/notes/record/stop")
async def note_record_stop(req: Request) -> dict[str, Any]:
    """End the note recording (this PC's microphone or PIP's); the note is made from it (transcribed, then tidied)."""
    s = svc(req)
    if s.pc_recorder.active and s.pc_recorder.kind == "note":
        await asyncio.to_thread(s.pc_recorder.stop)
        return s.note_recorder.recording()
    status = await s.link.request(RECORD_STOP, struct.pack("<I", 0))
    if status is None:
        raise HTTPException(503, "PIP didn't answer. Hold KEY on PIP to stop it.")
    if status == AckStatus.DENIED:
        raise HTTPException(409, "PIP isn't recording.")
    if status != AckStatus.OK:
        raise HTTPException(502, f"PIP couldn't stop (status {int(status)}). Hold KEY on PIP to stop it.")
    return s.note_recorder.recording()


MAX_NOTE_IMPORT_BYTES = 1024 * 1024 * 1024


@router.post("/notes/import")
async def import_note_audio(req: Request, filename: str = "audio", folder_id: str | None = None,
                            summarize: bool = True) -> dict[str, Any]:
    """An audio file (wav, mp3, m4a, ogg...; the raw request body) -> a note: transcribed, tidied and summarised on
    this PC in the background, like a recording (note_recording events; the page is made when it is ready)."""
    s = svc(req)
    if s.note_recorder.busy():
        raise HTTPException(409, "A voice note is being recorded or made. Try again when it's done.")
    if folder_id and folder_id not in {f["id"] for f in s.notes.folders()}:
        raise HTTPException(404, "folder not found")
    tmp_path = await receive_to_temp(req, filename, MAX_NOTE_IMPORT_BYTES, "That audio file is too large (1 GB at most).",
                                     "The file is empty.")
    try:
        return await asyncio.to_thread(s.note_recorder.import_file, tmp_path, Path(filename).stem, folder_id,
                                       summarize)
    except Exception as e:
        raise HTTPException(422, f"Couldn't read that audio file: {str(e)[:160]}") from e
    finally:
        tmp_path.unlink(missing_ok=True)


# ---- pictures in notes (image blocks) -----------------------------------------------------------------------
MAX_IMAGE_BYTES = 15 * 1024 * 1024
IMAGE_TYPES = {b"\x89PNG": ("png", "image/png"), b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"GIF8": ("gif", "image/gif"),
               b"RIFF": ("webp", "image/webp")}
IMAGE_NAME = re.compile(r"^img_[0-9a-f]{16}\.(png|jpg|gif|webp)$")


@router.post("/notes/images")
async def upload_note_image(req: Request) -> dict[str, Any]:
    """A picture for a note (the raw request body: PNG, JPEG, GIF or WebP, 15 MB at most). Kept in
    <data>/note_images; the image block links to /api/v1/notes/images/<name>."""
    data = b""
    async for chunk in req.stream():
        data += chunk
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "That picture is too large (15 MB at most).")
    kind = next((v for k, v in IMAGE_TYPES.items() if data.startswith(k)), None)
    if kind is None or (kind[0] == "webp" and data[8:12] != b"WEBP"):
        raise HTTPException(415, "Only PNG, JPEG, GIF or WebP pictures.")
    folder: Path = svc(req).note_images
    folder.mkdir(parents=True, exist_ok=True)
    name = f"img_{secrets.token_hex(8)}.{kind[0]}"
    await asyncio.to_thread((folder / name).write_bytes, data)
    return {"name": name, "src": f"/api/v1/notes/images/{name}", "bytes": len(data)}


@router.get("/notes/images/{name}")
def note_image(name: str, req: Request) -> FileResponse:
    path = svc(req).note_images / name
    if not IMAGE_NAME.match(name) or not path.is_file():
        raise HTTPException(404, "picture not found")
    media = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}[name.rsplit(".", 1)[1]]
    return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=31536000, immutable"})


# ---- tasks, subtasks, reminders and events made inside a note (notes/items.py) -----------------------------------
class NoteItemIn(BaseModel):
    kind: Literal["task", "subtask", "reminder", "event"]
    title: str = Field(default="", max_length=200)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field(default="", pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")
    minutes: int | None = Field(default=None, ge=1, le=24 * 60)
    parent: str | None = Field(default=None, max_length=40)  # a subtask's task


class NoteItemPatch(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str | None = Field(default=None, pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")
    minutes: int | None = Field(default=None, ge=1, le=24 * 60)
    done: bool | None = None


@router.get("/notes/items")
def note_items(req: Request, refs: str = "") -> dict[str, Any]:
    """What item blocks show now: refs = "task:<id>,subtask:<id>,reminder:<id>,event:<id>" (at most 200)."""
    items = NoteItems(svc(req))
    out: dict[str, Any] = {}
    for ref in [r for r in refs.split(",") if ":" in r][:200]:
        kind, iid = ref.split(":", 1)
        if kind in ITEM_KINDS and re.fullmatch(r"[\w-]{1,40}", iid):
            out[ref] = items.describe(kind, iid)
    return {"items": out}


@router.post("/notes/{nid}/items")
def make_note_item(nid: str, body: NoteItemIn, req: Request) -> dict[str, Any]:
    """The user makes a task, a subtask (a step of the task above), a reminder or an event from a note's block."""
    if _notes(req).get(nid) is None:
        raise HTTPException(404, "note not found")
    try:
        return NoteItems(svc(req)).create(nid, body.kind, body.title, body.date, body.time, body.minutes, body.parent)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.patch("/notes/items/{kind}/{iid}")
def change_note_item(kind: Literal["task", "subtask", "reminder", "event"], iid: str, body: NoteItemPatch,
                     req: Request) -> dict[str, Any]:
    try:
        return NoteItems(svc(req)).update(kind, iid, body.title, body.date, body.time, body.minutes, body.done)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


@router.get("/notes/{nid}")
def get_note(nid: str, req: Request) -> dict[str, Any]:
    note = _notes(req).get(nid)
    if note is None:
        raise HTTPException(404, "note not found")
    note["tags"] = TagRepo(svc(req).db).for_items("note", [nid]).get(nid, [])
    wav = svc(req).note_recorder.folder / f"{nid}.wav"  # the kept recording of a voice note: its length
    note["recording_seconds"] = round(seconds(wav)) if wav.exists() else None
    return note


@router.post("/notes/{nid}/viewed")
def note_viewed(nid: str, req: Request) -> dict[str, bool]:
    """The app opened the page: it goes to the top of Recently viewed."""
    if not _notes(req).viewed(nid):
        raise HTTPException(404, "note not found")
    return {"ok": True}


@router.get("/notes/{nid}/tag-suggestions")
def note_tag_suggestions(nid: str, req: Request) -> dict[str, Any]:
    """Tags this page could carry: the voice-note pipeline's picks first, then the user's tags named in it, meeting
    topics it talks about and tags on similar pages. Offered only; nothing is applied."""
    s = svc(req)
    note = _notes(req).get(nid)
    if note is None:
        raise HTTPException(404, "note not found")
    from ..notes.markdown import plain_text
    current = {t["name"].lower() for t in TagRepo(s.db).for_items("note", [nid]).get(nid, [])}
    out = [{"name": h, "why": "picked for this voice note"} for h in note.get("tag_hints") or []
           if h.lower() not in current]
    for c in s.voice_notes.candidates(nid, note["title"], plain_text(note["body_md"])):
        if c["name"].lower() not in {o["name"].lower() for o in out}:
            out.append(c)
    return {"suggestions": out[:6]}


@router.patch("/notes/{nid}")
def patch_note(nid: str, body: NotePatch, req: Request) -> dict[str, Any]:
    try:
        note = _notes(req).update(nid, **body.model_dump(exclude_unset=True))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if note is None:
        raise HTTPException(404, "note not found")
    note["tags"] = TagRepo(svc(req).db).for_items("note", [nid]).get(nid, [])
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
    if body.as_kind == "event":
        e = s.calendar.events.create(title, day, body.time or "", 60, source="note", source_ref=nid)
        s.library.link("event", e["id"], "note", nid)
        s.manager.changed()
        return {"as": "event", "id": e["id"], "title": title}
    when = body.time or "09:00"
    local = datetime.strptime(f"{day}T{when}", "%Y-%m-%dT%H:%M").replace(tzinfo=s.manager.tz)
    due = local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    rid = s.manager.tasks.add_reminder(title, due, s.manager.tz.key)
    s.manager.changed()
    return {"as": "reminder", "id": rid, "title": title}


@router.get("/folders")
def list_folders(req: Request) -> dict[str, Any]:
    """Folders (shared by notes, tasks, reminders and meetings) with how many open items each holds: the sidebar lists them."""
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
    return {"folder": f, "notes": _notes(req).notes(fid), "tasks": tasks, "reminders": reminders,
            "meetings": s.library.folder_meetings(fid)}


class FolderPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=48)
    color: str | None = Field(default=None, max_length=12)


@router.patch("/folders/{fid}")
def rename_folder(fid: str, body: FolderPatch, req: Request) -> dict[str, bool]:
    """Rename a folder and/or give it a colour (red, green, blue, rose, sun, ink; none = plain)."""
    lib = svc(req).library
    if lib.folder(fid) is None:
        raise HTTPException(404, "folder not found")
    if body.name is not None:
        lib.rename_folder(fid, body.name)
    if body.color is not None:
        try:
            lib.set_folder_color(fid, body.color)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
    svc(req).manager.changed()
    return {"renamed": body.name is not None, "colored": body.color is not None}


@router.delete("/folders/{fid}")
def delete_folder(fid: str, req: Request) -> dict[str, bool]:
    """The folder goes; its notes, tasks, reminders and meetings stay, in no folder."""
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
    # saved chats are closed to connected apps' keys: a key may ask, but neither read nor add to a chat
    keep = (body.save or bool(body.chat_id)) and getattr(req.state, "app_key", None) is None
    earlier = s.chats.history(body.chat_id) if body.chat_id and keep else []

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
    if keep:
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


@router.post("/sync/calendars/link")
def link_connect(body: CalendarLinkIn, req: Request) -> dict[str, Any]:
    """A calendar by its private address (Google: "Secret address in iCal format"). Read only (ADR-077)."""
    try:
        return svc(req).calendar.connect_link(body.url)
    except ValueError as exc:  # LinkError: says what to do, never the address
        raise HTTPException(400, str(exc)) from exc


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
    return await asyncio.to_thread(svc(req).calendar.sync_all, now=True)


# ---- events made in the app (calendar/events.py) -------------------------------------------------------------
class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field(default="", pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")  # "" = all day
    minutes: int = Field(default=60, ge=5, le=24 * 60)
    location: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    tags: list[str] | None = Field(default=None, max_length=8)


class EventPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str | None = Field(default=None, pattern=r"^$|^([01]\d|2[0-3]):[0-5]\d$")
    minutes: int | None = Field(default=None, ge=5, le=24 * 60)
    location: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=2000)


def _event_out(s: Any, e: dict[str, Any]) -> dict[str, Any]:
    return {**e, "tags": TagRepo(s.db).for_items("event", [e["id"]]).get(e["id"], [])}


@router.post("/events")
def create_event(body: EventIn, req: Request) -> dict[str, Any]:
    """A calendar event made in the app. It goes to the phone with the next export (PIP's own calendar)."""
    s = svc(req)
    e = s.calendar.events.create(body.title, body.date, body.time, body.minutes, body.location, body.note)
    if body.tags:
        TagRepo(s.db).set_item("event", e["id"], body.tags)
    s.manager.changed()
    return _event_out(s, e)


@router.get("/events/{eid}")
def get_event(eid: str, req: Request) -> dict[str, Any]:
    s = svc(req)
    e = s.calendar.events.get(eid)
    if e is None:
        raise HTTPException(404, "event not found")
    return _event_out(s, e)


@router.patch("/events/{eid}")
def patch_event(eid: str, body: EventPatch, req: Request) -> dict[str, Any]:
    s = svc(req)
    try:
        e = s.calendar.events.update(eid, title=body.title, date=body.date, hhmm=body.time, duration_min=body.minutes,
                                     location=body.location, note=body.note)
    except ValueError as err:
        raise HTTPException(422, str(err)) from None
    if e is None:
        raise HTTPException(404, "event not found")
    s.manager.changed()
    return _event_out(s, e)


@router.delete("/events/{eid}")
def delete_event(eid: str, req: Request) -> dict[str, bool]:
    s = svc(req)
    if not s.calendar.events.delete(eid):
        raise HTTPException(404, "event not found")
    TagRepo(s.db).set_item("event", eid, [])
    s.library.forget("event", eid)
    s.manager.changed()
    return {"deleted": True}
