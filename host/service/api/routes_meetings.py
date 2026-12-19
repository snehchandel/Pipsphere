"""REST: meeting recordings - list, transcript review (speakers, lines), summary (on this PC or Kimi), search and
questions across meetings, action items, Obsidian vault, exports, audio, voices; Settings -> Meetings."""
from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..meetings import models as model_catalog
from ..meetings.aliases import BUILTIN as BUILTIN_ALIASES
from ..meetings.graph import build_graph
from ..meetings.handoff import PROMPT as SUMMARY_PROMPT
from ..meetings.local_ai import LocalAIError
from ..meetings.obsidian import DEFAULT_FOLDER, detected_vaults
from ..meetings.service import trimmed
from ..planner import PlannerError
from .routes_core import svc
from .uploads import receive_to_temp

router = APIRouter(prefix="/api/v1")


def _meeting(req: Request, mid: str) -> dict[str, Any]:
    m = svc(req).meetings.repo.get(mid)
    if m is None:
        raise HTTPException(404, "meeting not found")
    return m


@contextmanager
def _folder_found() -> Iterator[None]:
    try:
        yield
    except KeyError as e:
        raise HTTPException(404, "folder not found") from e


@router.get("/meetings")
def list_meetings(req: Request) -> dict[str, Any]:
    s = svc(req)
    items = s.meetings.repo.list()
    for m in items:
        m["trimming"] = s.meetings.trimming(m["id"])
    return {"meetings": items, "status": s.meetings.status()}


@router.get("/meetings/search")
def search_meetings(req: Request, q: str, meeting_id: str | None = None, limit: int = 20,
                    folder: str | None = None) -> dict[str, Any]:
    """Full-text search over every transcript and summary (no AI): best passages first."""
    with _folder_found():
        return {"hits": svc(req).meetings.search(q[:300], meeting_id, max(1, min(limit, 50)), folder)}


class AskTurn(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(default="", max_length=6000)


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    engine: str = Field(default="local", pattern="^(local|kimi)$")
    # every question searches all meetings (ADR-053); a connected app may narrow it to one
    meeting_id: str | None = None
    # earlier turns of this conversation, oldest first, for follow-up questions (the last few are used); with
    # `chat_id` they come from the saved chat instead
    history: list[AskTurn] = Field(default_factory=list, max_length=20)
    # the app keeps the conversation as a chat under Recent (chats.py): `save` starts one, `chat_id` continues it
    save: bool = False
    chat_id: str | None = Field(default=None, max_length=80)
    # only the meetings of one topic, person or series (picked in Meetings -> Graph, ADR-064)
    topic: str | None = Field(default=None, max_length=120)
    person: str | None = Field(default=None, max_length=120)
    series: str | None = Field(default=None, max_length=120)
    # only the meetings in this folder (id or name; "none" = in no folder, ADR-076); a saved chat keeps its folder
    folder: str | None = Field(default=None, max_length=80)


def chat_history(lines: list[dict[str, Any]]) -> list[dict[str, str]]:
    """A saved chat's lines as question/answer pairs."""
    out: list[dict[str, str]] = []
    for ln in lines:
        if ln.get("who") == "you":
            out.append({"question": str(ln.get("text") or ""), "answer": ""})
        elif out and not out[-1]["answer"]:
            out[-1]["answer"] = str(ln.get("text") or "")
    return out


@router.post("/meetings/ask")
async def ask_meetings(body: AskIn, req: Request) -> dict[str, Any]:
    """Answer a question about the meetings (local AI by default), with the places it cites."""
    s = svc(req)
    # a connected app's key never writes into the user's chat list
    keep = (body.save or bool(body.chat_id)) and getattr(req.state, "app_key", None) is None
    history = [t.model_dump() for t in body.history]
    folder = body.folder or None
    if keep and body.chat_id:
        chat = s.chats.get(body.chat_id)
        folder = chat["folder"] if chat else folder
        # enough turns to find the meeting the chat named (ADR-070); the prompt still sends only the last few
        history = chat_history(s.chats.history(body.chat_id, last=2 * 12)) or history
    try:
        scope = s.meetings.scope_ids(body.topic or "", body.person or "", body.series or "")
        out = await asyncio.to_thread(s.meetings.ask, body.question, body.engine, body.meeting_id, history, scope,
                                      folder)
    except KeyError as e:
        raise HTTPException(404, "That folder is gone. Start a new conversation.") from e
    except LocalAIError as e:
        raise HTTPException(503, f"Local AI couldn't answer: {e}") from e
    except PlannerError as e:
        raise HTTPException(502, f"Kimi couldn't answer: {e}") from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    if keep:
        out["chat_id"] = s.chats.append(body.chat_id, [
            {"who": "you", "text": body.question},
            {"who": "pip", "text": str(out.get("answer") or ""), "engine": out.get("engine", ""),
             "sources": out.get("sources") or [], "corrections": out.get("corrections") or [],
             "scope": out.get("scope")}],
            title=body.question, kind="meeting", folder=folder)
    return out


@router.get("/meetings/mentions")
def meeting_mentions(req: Request, folder: str | None = None) -> dict[str, Any]:
    """People, meetings and series a question may @mention: the list the Ask box shows after "@" (ADR-067)."""
    with _folder_found():
        return svc(req).meetings.mention_list(folder)


class MoveIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=2000)
    folder_id: str | None = Field(default=None, max_length=80)  # None = in no folder


@router.put("/meetings/folder")
def move_meetings(body: MoveIn, req: Request) -> dict[str, int]:
    """Put meetings in a folder (the folders of notes, tasks and reminders), or take them out of theirs (ADR-076)."""
    with _folder_found():
        n = svc(req).meetings.move_to_folder(body.ids, body.folder_id)
    svc(req).manager.changed()
    return {"moved": n}


@router.get("/meetings/actions")
def meeting_actions(req: Request, archived: bool = False) -> dict[str, Any]:
    """Every action item from every summarised meeting: undecided first, mine first."""
    return {"items": svc(req).meetings.action_items(include_archived=archived), "my_name": svc(req).my_name()}


@router.get("/meetings/sources")
def meeting_sources(req: Request) -> dict[str, Any]:
    """Which items came from which meeting (ADR-071): item id -> {meeting_id, title, kind}. Every list in the app
    shows a clickable pill naming the meeting an item came from."""
    return {"items": svc(req).meetings.item_sources()}


@router.get("/meetings/graph")
def meetings_graph(req: Request, archived: bool = False, folder: str | None = None) -> dict[str, Any]:
    """Meetings, summaries, people and topics as a graph (the links the Obsidian notes make)."""
    s = svc(req)
    with _folder_found():
        ids = s.meetings.folder_ids(folder)
    note_rows = []
    for brief in s.notes.notes():
        full = s.notes.get(brief["id"])
        if full:
            note_rows.append({"id": full["id"], "title": full["title"],
                              "body": " ".join(b.get("body") or "" for b in full["blocks"])})
    rows = [m for m in s.meetings.repo.all_with_summaries() if ids is None or m["id"] in ids]
    return build_graph(rows, s.vocabulary(), include_archived=archived,
                       people=[p["name"] for p in s.meetings.repo.profiles()], notes=note_rows)


@router.post("/meetings/clean-transcripts")
def clean_transcripts(req: Request) -> dict[str, int]:
    """Remove fillers and stutters from transcripts made before the clean-up existed (originals are kept)."""
    return svc(req).meetings.clean_existing()


@router.post("/meetings/vault/sync")
def vault_sync(req: Request) -> dict[str, Any]:
    s = svc(req)
    if s.vault() is None:
        raise HTTPException(409, "choose an Obsidian vault in Settings first")
    return {"written": s.meetings.sync_vault_all()}


@router.get("/meetings/summary-prompt")
def summary_prompt() -> dict[str, str]:
    """The prompt to give another AI agent with a transcript; its Markdown reply can be uploaded back (ADR-036)."""
    return {"prompt": SUMMARY_PROMPT}


# ---- summary formats (meetings/templates.py) -------------------------------------------------------------
class SectionIn(BaseModel):
    title: str = Field(min_length=2, max_length=60)
    instruction: str = Field(min_length=5, max_length=500)
    format: str = Field(default="list", pattern="^(paragraph|list)$")


class TemplateIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=200)
    sections: list[SectionIn] = Field(min_length=1, max_length=10)


class TemplatePick(BaseModel):
    template: str = Field(min_length=1, max_length=40)


@router.get("/meetings/templates")
def list_templates(req: Request) -> dict[str, Any]:
    s = svc(req)
    return {"templates": [t.to_dict() for t in s.meetings.templates.all()], "default": s.meetings.default_template()}


@router.post("/meetings/templates")
def save_template(body: TemplateIn, req: Request) -> dict[str, Any]:
    """Add (or replace) one of the user's own summary formats."""
    try:
        return svc(req).meetings.templates.save(body.model_dump()).to_dict()
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.delete("/meetings/templates/{tid}")
def delete_template(tid: str, req: Request) -> dict[str, Any]:
    if not svc(req).meetings.templates.delete(tid):
        raise HTTPException(404, "only your own formats can be deleted")
    return {"ok": True}


@router.put("/meetings/{mid}/template")
def pick_template(mid: str, body: TemplatePick, req: Request) -> dict[str, Any]:
    """Show this meeting's summary in another format (only the format step reruns; ~20-60 s on this PC)."""
    _meeting(req, mid)
    try:
        return svc(req).meetings.set_template(mid, body.template)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/meetings/speech-models")
def speech_models(req: Request) -> dict[str, Any]:
    """The speech models a meeting can be transcribed with (for the re-transcribe dialog)."""
    s = svc(req)
    return {"models": [
        {"id": "parakeet-tdt-0.6b-v3", "name": "Parakeet (best for meetings)", "languages": "25 European languages"},
        {"id": "large-v3-turbo", "name": "Whisper large-v3 turbo", "languages": "99 languages"},
        {"id": "large-v3", "name": "Whisper large-v3 (slowest)", "languages": "99 languages"},
        {"id": "medium.en", "name": "Whisper medium", "languages": "English"},
        {"id": "small.en", "name": "Whisper small (fastest)", "languages": "English"}],
        "current": s.meetings.engine_label() or s.meeting_stt_model()}


@router.get("/meetings/{mid}")
def get_meeting(mid: str, req: Request) -> dict[str, Any]:
    m = _meeting(req, mid)
    m["segments"] = svc(req).meetings.repo.segments(mid)
    head, tail = trimmed(Path(m["audio_path"])) if m.get("audio_path") else (0.0, 0.0)
    m["trimmed"] = {"start_s": head, "end_s": tail}  # audio a trim removed before / after the meeting (can go back)
    m["trimming"] = svc(req).meetings.trimming(mid)
    return m


class MeetingPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=80)
    notes: str | None = Field(default=None, max_length=20_000)


@router.patch("/meetings/{mid}")
def patch_meeting(mid: str, body: MeetingPatch, req: Request) -> dict[str, Any]:
    _meeting(req, mid)
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if fields:
        svc(req).meetings.repo.update(mid, **fields)
        svc(req).meetings.touched(mid)
    return {"updated": bool(fields)}


@router.delete("/meetings/{mid}")
def delete_meeting(mid: str, req: Request) -> dict[str, bool]:
    _meeting(req, mid)
    if not svc(req).meetings.delete(mid):
        raise HTTPException(409, "the meeting is still recording")
    return {"deleted": True}


class SpeakerName(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    remember: bool = True  # learn this voice so future meetings name it automatically


@router.put("/meetings/{mid}/speakers/{key}")
def rename_speaker(mid: str, key: str, body: SpeakerName, req: Request) -> dict[str, Any]:
    _meeting(req, mid)
    try:
        return svc(req).meetings.rename_speaker(mid, key, body.name, body.remember)
    except KeyError as e:
        raise HTTPException(404, "speaker not found") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


class NewSpeaker(BaseModel):
    name: str | None = Field(default=None, max_length=60)


@router.post("/meetings/{mid}/speakers")
def add_speaker(mid: str, body: NewSpeaker, req: Request) -> dict[str, str]:
    """A speaker the detection missed: add one, then move their lines to it."""
    _meeting(req, mid)
    key = svc(req).meetings.repo.add_speaker(mid, body.name)
    svc(req).meetings.touched(mid)
    return {"key": key}


class Merge(BaseModel):
    into: str


@router.post("/meetings/{mid}/speakers/{key}/merge")
def merge_speaker(mid: str, key: str, body: Merge, req: Request) -> dict[str, bool]:
    _meeting(req, mid)
    if not svc(req).meetings.repo.merge_speakers(mid, key, body.into):
        raise HTTPException(404, "speaker not found")
    svc(req).meetings.touched(mid)
    return {"merged": True}


class SegmentPatch(BaseModel):
    speaker_key: str | None = None
    text: str | None = Field(default=None, min_length=1, max_length=4000)


@router.patch("/meetings/{mid}/segments/{seg_id}")
def patch_segment(mid: str, seg_id: int, body: SegmentPatch, req: Request) -> dict[str, bool]:
    _meeting(req, mid)
    repo = svc(req).meetings.repo
    ok = True
    if body.speaker_key is not None:
        ok = repo.set_segment_speaker(mid, seg_id, body.speaker_key)
    if ok and body.text is not None:
        ok = repo.set_segment_text(mid, seg_id, body.text.strip())
    if not ok:
        raise HTTPException(404, "line or speaker not found")
    svc(req).meetings.touched(mid)
    return {"updated": True}


class Rediarize(BaseModel):
    num_speakers: int | None = Field(default=None, ge=1, le=12)


@router.post("/meetings/{mid}/rediarize")
async def rediarize(mid: str, body: Rediarize, req: Request) -> dict[str, Any]:
    _meeting(req, mid)
    try:
        await asyncio.to_thread(svc(req).meetings.rediarize, mid, body.num_speakers)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"speakers": svc(req).meetings.repo.speakers(mid)}


@router.post("/meetings/{mid}/retry")
def retry(mid: str, req: Request) -> dict[str, bool]:
    m = _meeting(req, mid)
    if m["status"] not in ("FAILED", "READY"):
        raise HTTPException(409, f"meeting is {m['status'].lower()}")
    svc(req).meetings.enqueue(mid)
    return {"queued": True}


class RetranscribeIn(BaseModel):
    model: str | None = Field(default=None, max_length=40)  # None = the speech model set in Settings
    speakers: int | None = Field(default=None, ge=1, le=12)  # None = count them automatically


@router.post("/meetings/{mid}/retranscribe")
def retranscribe(mid: str, req: Request, body: RetranscribeIn | None = None) -> dict[str, Any]:
    """Transcribe again (e.g. with a bigger model); names you gave are carried over, the summary is redone."""
    _meeting(req, mid)
    body = body or RetranscribeIn()
    try:
        return svc(req).meetings.retranscribe(mid, body.model, body.speakers)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


class TrimIn(BaseModel):
    start_s: float = Field(default=0.0, ge=0, le=24 * 3600)  # the meeting started here (seconds into the recording)
    end_s: float | None = Field(default=None, gt=0, le=24 * 3600)  # ...and ended here; None = the end of the recording


@router.post("/meetings/{mid}/trim")
def trim(mid: str, body: TrimIn, req: Request) -> dict[str, Any]:
    """The recording started before or ran on after the meeting: keep only `start_s`..`end_s` (the lines kept move to
    the new start), redo the summary. The trimmed audio is kept beside the recording until `untrim` puts it back (or
    the meeting is deleted)."""
    _meeting(req, mid)
    try:
        return svc(req).meetings.trim(mid, body.start_s, body.end_s)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@router.post("/meetings/{mid}/untrim")
def untrim(mid: str, req: Request) -> dict[str, Any]:
    """Put the audio a trim removed back and transcribe the whole recording again (names carry over)."""
    _meeting(req, mid)
    try:
        return svc(req).meetings.untrim(mid)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


class MergeIn(BaseModel):
    ids: list[str] = Field(min_length=2, max_length=20)


@router.post("/meetings/merge")
async def merge(body: MergeIn, req: Request) -> dict[str, Any]:
    """One meeting recorded in parts (the recording stopped and was started again): join the parts in time order
    into the earliest one, note when the recording stopped and how long was not recorded, delete the other parts."""
    for mid in body.ids:
        _meeting(req, mid)
    try:
        return await asyncio.to_thread(svc(req).meetings.merge, body.ids)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


class SummarizeIn(BaseModel):
    engine: str | None = Field(default=None, pattern="^(local|kimi)$")
    template: str | None = Field(default=None, max_length=40)


@router.post("/meetings/{mid}/summarize")
async def summarize(mid: str, req: Request, engine: str = "local", body: SummarizeIn | None = None) -> dict[str, Any]:
    """engine=local: queued for this PC (answer at once, `meeting_updated` events follow); engine=kimi: Kimi now.
    `template` (optional) sets the meeting's summary format first."""
    _meeting(req, mid)
    engine = (body.engine if body and body.engine else engine)
    if engine not in ("local", "kimi"):
        raise HTTPException(422, "engine must be local or kimi")
    if body and body.template:
        if svc(req).meetings.templates.get(body.template).id != body.template:
            raise HTTPException(404, "no such summary format")
        svc(req).meetings.repo.update(mid, summary_template=body.template)
    try:
        return await asyncio.to_thread(svc(req).meetings.summarize, mid, engine)
    except PlannerError as e:
        raise HTTPException(502, f"Kimi couldn't summarize: {e}") from e
    except (ValueError, RuntimeError) as e:
        raise HTTPException(409, str(e)) from e


MAX_SUMMARY_BYTES = 512 * 1024


@router.post("/meetings/{mid}/summary/upload")
async def upload_summary(mid: str, req: Request, source: str = "") -> dict[str, Any]:
    """A summary another AI agent wrote (Markdown, raw request body) becomes the meeting's summary."""
    _meeting(req, mid)
    raw = await req.body()
    if len(raw) > MAX_SUMMARY_BYTES:
        raise HTTPException(413, "that file is too large for a summary (512 KB max)")
    text = raw.decode("utf-8", errors="replace")
    if not text.strip():
        raise HTTPException(422, "empty upload")
    try:
        return await asyncio.to_thread(svc(req).meetings.upload_summary, mid, text, source)
    except KeyError as e:
        raise HTTPException(404, "meeting not found") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


class ParkIn(BaseModel):
    indexes: list[int] | None = None  # which action items; default: every undecided one


@router.post("/meetings/{mid}/park-actions")
def park_actions(mid: str, req: Request, body: ParkIn | None = None) -> dict[str, Any]:
    """Send chosen (default: all undecided) action items to Parked tangents - each one only once."""
    s = svc(req)
    m = _meeting(req, mid)
    items = (m.get("summary") or {}).get("action_items") or []
    if not items:
        raise HTTPException(409, "summarize the meeting first")
    wanted = body.indexes if body and body.indexes is not None else range(len(items))
    picks = [{"index": i, "as": "park"} for i in wanted
             if 0 <= i < len(items) and items[i].get("status", "new") == "new" and not items[i].get("parked")
             and not items[i].get("done")]
    made = s.meetings.convert_actions(mid, picks)
    return {"parked_ids": [x["id"] for x in made]}


class ActionPatch(BaseModel):
    task: str | None = Field(default=None, min_length=2, max_length=200)
    owner: str | None = Field(default=None, max_length=60)
    due_date: str | None = Field(default=None, pattern=r"^(\d{4}-\d{2}-\d{2})?$")  # "" clears it
    due_time: str | None = Field(default=None, pattern=r"^(\d{2}:\d{2})?$")
    status: str | None = Field(default=None, pattern="^(new|dismissed)$")  # task/reminder/parked come from convert
    done: bool | None = None


@router.patch("/meetings/{mid}/actions/{index}")
def patch_action(mid: str, index: int, body: ActionPatch, req: Request) -> dict[str, Any]:
    _meeting(req, mid)
    fields = {k: (v or None) if k in ("due_date", "due_time", "owner") else v
              for k, v in body.model_dump(exclude_unset=True).items()}
    try:
        return svc(req).meetings.update_action(mid, index, **fields)
    except KeyError as e:
        raise HTTPException(404, "action item not found") from e


@router.delete("/meetings/{mid}/actions/{index}", status_code=204)
def delete_action(mid: str, index: int, req: Request, task: str | None = None) -> None:
    """Remove an action item for good. `task` = its words, so a list that changed meanwhile can't lose another one."""
    _meeting(req, mid)
    try:
        svc(req).meetings.delete_action(mid, index, task)
    except KeyError as e:
        raise HTTPException(404, "action item not found") from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


class Pick(BaseModel):
    index: int = Field(ge=0)
    as_: str = Field(alias="as", pattern="^(task|reminder|park)$")
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")


class ConvertIn(BaseModel):
    items: list[Pick] = Field(min_length=1, max_length=50)


@router.post("/meetings/{mid}/actions/convert")
def convert_actions(mid: str, body: ConvertIn, req: Request) -> dict[str, Any]:
    """Make chosen action items into tasks (on their date), reminders (date + time) or parked tangents."""
    _meeting(req, mid)
    picks = [{"index": p.index, "as": p.as_, "date": p.date, "time": p.time} for p in body.items]
    s = svc(req)
    made = s.meetings.convert_actions(mid, picks)
    if made:  # PIP confirms it too, like after a brain dump
        s.manager.set_ack(made_text(made))
        s.manager.changed()
    return {"made": made}


def made_text(made: list[dict[str, Any]]) -> str:
    """'2 reminders set', 'Task added', '1 task, 2 reminders set' - short enough for PIP's toast."""
    counts: dict[str, int] = {}
    for m in made:
        counts[m["as"]] = counts.get(m["as"], 0) + 1
    if len(made) == 1:
        return {"task": "Task added", "reminder": "Reminder set", "park": "Parked for later"}[made[0]["as"]]
    words = {"task": ("task", "tasks"), "reminder": ("reminder", "reminders"), "park": ("parked", "parked")}
    return ", ".join(f"{n} {words[k][n > 1]}" for k, n in counts.items()) + (" set" if "park" not in counts else "")


class ArchiveIn(BaseModel):
    archived: bool = True


@router.post("/meetings/{mid}/archive")
def archive_meeting(mid: str, body: ArchiveIn, req: Request) -> dict[str, Any]:
    """Archive (or restore) a meeting: kept on the PC, left out of search, questions, action lists, calendar."""
    _meeting(req, mid)
    svc(req).meetings.archive(mid, body.archived)
    return {"archived": body.archived}


@router.get("/meetings/{mid}/export")
def export(mid: str, req: Request, format: str = "md") -> Response:  # noqa: A002 - query parameter name
    try:
        body, media, name = svc(req).meetings.export(mid, format)
    except KeyError as e:
        raise HTTPException(404, "meeting not found") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return Response(body.encode("utf-8"), media_type=f"{media}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/meetings/{mid}/audio")
def audio(mid: str, req: Request, download: bool = False) -> FileResponse:
    from ..meetings.export import filename

    m = _meeting(req, mid)
    path = Path(m["audio_path"])
    if not path.exists():
        raise HTTPException(404, "audio file is gone")
    return FileResponse(path, media_type="audio/wav", filename=filename(m, "wav") if download else None)


MAX_IMPORT_BYTES = 1024 * 1024 * 1024


@router.post("/meetings/import")
async def import_audio(req: Request, filename: str = "audio", title: str = "") -> dict[str, str]:
    """Transcribe an existing recording (wav, mp3, m4a...; raw request body) with the same pipeline."""
    s = svc(req)
    tmp_path = await receive_to_temp(req, filename, MAX_IMPORT_BYTES, "audio file too large (1 GB max)", "empty upload")
    try:
        mid = await asyncio.to_thread(s.meetings.import_audio, tmp_path, title.strip()[:80])
    except Exception as e:
        raise HTTPException(422, f"couldn't read that audio file: {str(e)[:160]}") from e
    finally:
        tmp_path.unlink(missing_ok=True)
    return {"id": mid}


@router.get("/voices")
def voices(req: Request) -> list[dict[str, Any]]:
    """Remembered voices (named speakers PIP recognises in new meetings)."""
    return svc(req).meetings.repo.profiles()


@router.delete("/voices/{pid}")
def forget_voice(pid: str, req: Request) -> dict[str, bool]:
    if not svc(req).meetings.repo.delete_profile(pid):
        raise HTTPException(404, "voice not found")
    return {"deleted": True}


# ---- Settings -> Meetings: summaries, local AI, Obsidian ----------------------------------------------------
def _meeting_settings(req: Request) -> dict[str, Any]:
    s = svc(req)
    p = s.settings.prefs()
    vault = str(p.get("obsidian_vault") or "")
    from ..speech.stt import cuda_usable
    return {"summary_quality": s.meeting_summary_quality(), "my_name": s.my_name(),
            "my_name_set": bool(str(p.get("my_name") or "").strip()),
            "speech_model": str(p.get("meeting_stt_model") or "auto"), "speech_model_active": s.meeting_stt_model(),
            "speech_models": list(s.MEETING_STT_MODELS), "gpu_speech": cuda_usable(),
            "transcript_cleanup": s.transcript_cleanup(),
            "summary_template": s.meetings.default_template(),
            "recordings_dir": str(s.meetings.dir), "recordings_dir_default": str(s.meetings.data_dir / "meetings"),
            "recordings_dir_custom": bool(p.get("recordings_dir")), "can_pick_folder": s.pick_folder is not None,
            "local_ai": s.local_ai.status(),
            "search": {"aliases": list(p.get("search_aliases") or []),
                       "aliases_builtin": bool(p.get("search_aliases_builtin", True)),
                       "builtin_groups": [" = ".join(g) for g in BUILTIN_ALIASES],
                       "vectors": s.meetings.vectors.status() if s.meetings.vectors else None},
            "obsidian": {"vault": vault, "folder": str(p.get("obsidian_folder") or DEFAULT_FOLDER),
                         "enabled": s.vault() is not None, "detected": detected_vaults()}}


@router.get("/settings/meetings")
def meeting_settings(req: Request) -> dict[str, Any]:
    return _meeting_settings(req)


class MeetingSettingsIn(BaseModel):
    local_ai_model: str | None = Field(default=None, min_length=2, max_length=80, pattern=r"^[\w.:/-]+$")
    obsidian_vault: str | None = Field(default=None, max_length=400)  # "" turns the vault off
    obsidian_folder: str | None = Field(default=None, min_length=1, max_length=60)
    summary_quality: str | None = Field(default=None, pattern="^(careful|fast)$")
    my_name: str | None = Field(default=None, max_length=60)  # "" = guess from the voices
    speech_model: str | None = Field(default=None,
                                     pattern="^(auto|parakeet-tdt-0.6b-v3|small.en|medium.en|large-v3-turbo|large-v3)$")
    transcript_cleanup: bool | None = None
    summary_template: str | None = Field(default=None, min_length=1, max_length=40)
    recordings_dir: str | None = Field(default=None, max_length=400)  # "" = back to the default folder
    move_existing: bool = False  # also move the recordings already made into the new folder
    # search (ADR-064): alias groups, one per line ("PO = purchase order"); built-in groups on/off; by meaning
    search_aliases: list[str] | None = Field(default=None, max_length=200)
    search_aliases_builtin: bool | None = None
    search_vectors: bool | None = None
    embed_model: str | None = Field(default=None, min_length=2, max_length=80, pattern=r"^[\w.:/-]+$")


@router.put("/settings/meetings")
def set_meeting_settings(body: MeetingSettingsIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    vault_changed = False
    if body.obsidian_vault is not None:
        path = body.obsidian_vault.strip()
        if path and not Path(path).is_dir():
            raise HTTPException(404, "that folder does not exist")
        vault_changed = path != str(s.settings.prefs().get("obsidian_vault") or "")
        s.settings.save_prefs(obsidian_vault=path)
    if body.obsidian_folder is not None:
        vault_changed = vault_changed or body.obsidian_folder.strip() != s.settings.prefs().get("obsidian_folder")
        s.settings.save_prefs(obsidian_folder=body.obsidian_folder.strip())
    if body.local_ai_model is not None:
        s.settings.save_prefs(local_ai_model=body.local_ai_model)
    if body.summary_quality is not None:
        s.settings.save_prefs(meeting_summary_quality=body.summary_quality)
    if body.speech_model is not None:
        s.settings.save_prefs(meeting_stt_model=body.speech_model)
        s.meetings.set_speech_model(s.meeting_stt_model())  # from the next transcription on
    if body.recordings_dir is not None:
        target = Path(body.recordings_dir.strip()) if body.recordings_dir.strip() else s.meetings.data_dir / "meetings"
        if not target.is_absolute():
            raise HTTPException(422, r"Use a full folder path, like D:\Meetings")
        try:
            if body.move_existing:
                moved = s.meetings.move_recordings(target)
                s.db.log("INFO", "meetings", f"recordings moved to {target} ({moved})")
            else:
                s.meetings.set_recordings_dir(target)
        except OSError as e:
            raise HTTPException(409, f"PIP can't write to that folder: {e.strerror or e}") from e
        s.settings.save_prefs(recordings_dir=body.recordings_dir.strip())
    if body.summary_template is not None:
        if s.meetings.templates.get(body.summary_template).id != body.summary_template:
            raise HTTPException(404, "no such summary format")
        s.settings.save_prefs(summary_template=body.summary_template)
    if body.transcript_cleanup is not None:
        s.settings.save_prefs(transcript_cleanup=body.transcript_cleanup)
        s.stt.cleanup = body.transcript_cleanup
    if body.my_name is not None:
        s.settings.save_prefs(my_name=" ".join(body.my_name.split()) or "")
        threading.Thread(target=s.meetings.reenrich_all, name="pip-mine", daemon=True).start()
    if body.search_aliases is not None:
        lines = [" ".join(str(x).split())[:300] for x in body.search_aliases]
        s.settings.save_prefs(search_aliases=[x for x in lines if x])
    if body.search_aliases_builtin is not None:
        s.settings.save_prefs(search_aliases_builtin=body.search_aliases_builtin)
    if body.search_vectors is not None or body.embed_model is not None:
        if body.search_vectors is not None:
            s.settings.save_prefs(search_vectors=body.search_vectors)
        if body.embed_model is not None:
            s.settings.save_prefs(embed_model=body.embed_model)
        if s.meetings.vectors is not None:
            s.meetings.vectors.forget_ready()
            threading.Thread(target=s.meetings.backfill_vectors, name="pip-vectors", daemon=True).start()
    if vault_changed and s.vault() is not None:  # write every meeting there now, in the background
        threading.Thread(target=s.meetings.sync_vault_all, name="pip-vault-sync", daemon=True).start()
    return _meeting_settings(req)


@router.post("/settings/pick-folder")
async def pick_folder(req: Request, start: str = "") -> dict[str, Any]:
    """Windows' folder dialog (only in the desktop app's own window)."""
    s = svc(req)
    if s.pick_folder is None:
        raise HTTPException(501, "type the folder path instead")
    return {"path": await asyncio.to_thread(s.pick_folder, start) or ""}


@router.post("/app/open-folder")  # this PC only: not under /meetings, which keys can reach
def open_folder(req: Request, mid: str | None = None) -> dict[str, Any]:
    """Show the recordings folder (or one meeting's recording) in Explorer / Finder."""
    from ..reveal import show_in_file_manager

    s = svc(req)
    target = s.meetings.dir
    if mid:
        m = _meeting(req, mid)
        if m.get("audio_path") and Path(m["audio_path"]).exists():
            show_in_file_manager(Path(m["audio_path"]), select=True)
            return {"opened": str(m["audio_path"])}
    show_in_file_manager(Path(target))
    return {"opened": str(target)}


MODEL_NAME = r"^[\w][\w.:/-]{1,79}$"  # an Ollama model name, e.g. qwen3:8b or hf.co/org/model:Q4_K_M


@router.get("/settings/local-ai/models")
def local_models(req: Request) -> dict[str, Any]:
    """Models to choose from: the curated catalog marked downloaded / fits this PC / recommended / in use, plus any
    other downloaded model, the PC's GPU and RAM, and the download in progress."""
    s = svc(req)
    try:
        installed, running = s.local_ai.installed(), True
    except LocalAIError:
        installed, running = [], False
    out = model_catalog.listing(installed, s.local_ai.model, model_catalog.hardware())
    return {**out, "running": running, "pull": dict(s.local_ai.pull_state)}


class PullIn(BaseModel):
    model: str | None = Field(default=None, pattern=MODEL_NAME)  # default: the model in use
    use: bool = False  # switch to it once it is downloaded


@router.post("/settings/local-ai/pull")
def pull_local_model(req: Request, body: PullIn | None = None) -> dict[str, Any]:
    """Download a local AI model through Ollama (GBs; progress in GET /settings/local-ai/models)."""
    s = svc(req)
    model = (body.model if body and body.model else s.local_ai.model).strip()
    if not s.local_ai.status()["running"]:
        raise HTTPException(409, "Ollama is not running on this PC - install it from ollama.com first")
    use = bool(body and body.use)

    def done(m: str) -> None:
        if use:
            s.settings.save_prefs(local_ai_model=m)
        if s.meetings.vectors is not None and model_catalog.same_model(m, s.embed_model()):
            s.meetings.vectors.forget_ready()  # the embedding model arrived: index every meeting for search
            s.meetings.backfill_vectors()

    if not s.local_ai.pull(model, on_done=done):
        raise HTTPException(409, "a download is already running")
    return local_models(req)


@router.delete("/settings/local-ai/models")
def remove_local_model(req: Request, name: str) -> dict[str, Any]:
    """Delete a downloaded model from disk (the one in use can't be removed - pick another first)."""
    s = svc(req)
    if not re.match(MODEL_NAME, name):
        raise HTTPException(422, "not a model name")
    if model_catalog.same_model(name, s.local_ai.model):
        raise HTTPException(409, "that model is in use - choose another one first")
    try:
        s.local_ai.delete(name)
    except LocalAIError as e:
        raise HTTPException(409, str(e)) from e
    return local_models(req)
