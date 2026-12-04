"""REST: reminders, parked tangents, confirmations, calendar, device mirror, settings."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..calendar.agenda import day_items
from ..planner import PlannerError
from .routes_core import health, svc

router = APIRouter(prefix="/api/v1")


class ReminderIn(BaseModel):
    title: str = Field(min_length=1, max_length=64)
    due_local: datetime
    if_then_cue: str | None = None


@router.get("/reminders")
def reminders(req: Request) -> list[dict[str, Any]]:
    return svc(req).manager.tasks.reminders(include_done=True)


@router.post("/reminders")
def add_reminder(body: ReminderIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    local = body.due_local if body.due_local.tzinfo else body.due_local.replace(tzinfo=s.manager.tz)
    rid = s.manager.tasks.add_reminder(body.title, local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                       s.manager.tz.key, body.if_then_cue)
    s.manager.changed()
    return {"id": rid}


class ReminderPatch(BaseModel):
    title: str | None = None
    due_local: datetime | None = None
    done: bool | None = None


@router.patch("/reminders/{rid}")
def patch_reminder(rid: str, body: ReminderPatch, req: Request) -> dict[str, bool]:
    s = svc(req)
    due = None
    if body.due_local:
        local = body.due_local if body.due_local.tzinfo else body.due_local.replace(tzinfo=s.manager.tz)
        due = local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    ok = s.manager.tasks.update_reminder(rid, title=body.title, due_utc=due,
                                         done=None if body.done is None else int(body.done))
    if not ok:
        raise HTTPException(404, "reminder not found")
    s.manager.changed()
    return {"updated": True}


@router.delete("/reminders/{rid}")
def delete_reminder(rid: str, req: Request) -> dict[str, bool]:
    s = svc(req)
    if not s.manager.tasks.delete_reminder(rid):
        raise HTTPException(404, "reminder not found")
    s.manager.changed()
    s.meetings.reopen_orphans()  # a reminder made from a meeting's action item: the item is undecided again
    return {"deleted": True}


class AgendaRef(BaseModel):
    kind: Literal["task", "reminder", "alarm"]
    id: str


class AgendaMove(AgendaRef):
    date: date


@router.post("/agenda/move")
def agenda_move(body: AgendaMove, req: Request) -> dict[str, Any]:
    """Drag on Today: an item to another day, same time of day (tasks, reminders, one-time alarms)."""
    s = svc(req)
    m = s.manager
    if body.kind == "task":
        if not m.move_task(body.id, body.date.isoformat()):
            raise HTTPException(404, "task not found")
        return {"moved": True}
    with m.lock:
        if body.kind == "reminder":
            r = next((x for x in m.tasks.reminders(include_done=True) if x["id"] == body.id), None)
            if r is None:
                raise HTTPException(404, "reminder not found")
            local = datetime.strptime(r["due_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(m.tz)
            new = datetime.combine(body.date, local.time(), tzinfo=m.tz)
            m.tasks.update_reminder(body.id, due_utc=new.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        else:
            a = m.alarms.get(body.id)
            if a is None:
                raise HTTPException(404, "alarm not found")
            if a["schedule_kind"] != "ONCE":
                raise HTTPException(409, "a weekly alarm can't move to one day - edit it in Alarms")
            hh, mm = (int(x) for x in a["local_hhmm"].split(":"))
            new = datetime.combine(body.date, datetime.min.time(), tzinfo=m.tz).replace(hour=hh, minute=mm)
            m.alarms.update(body.id, fire_utc=new.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), ack_state="IDLE")
        m.changed()
    return {"moved": True}


@router.post("/agenda/park")
def agenda_park(body: AgendaRef, req: Request) -> dict[str, Any]:
    """Drag on Today: an item onto Parked tangents. A task keeps its steps (Resume brings it back)."""
    s = svc(req)
    m = s.manager
    if body.kind == "task":
        pid = m.park_active_task(body.id)
        if pid is None:
            raise HTTPException(404, "no open task with that id")
        return {"parked_id": pid}
    with m.lock:
        if body.kind == "reminder":
            r = next((x for x in m.tasks.reminders(include_done=True) if x["id"] == body.id), None)
            if r is None:
                raise HTTPException(404, "reminder not found")
            title, note = r["title"], f"Reminder (was {r['due_utc']}): {r['title']}"
            m.tasks.delete_reminder(body.id)
        else:
            a = m.alarms.get(body.id)
            if a is None:
                raise HTTPException(404, "alarm not found")
            title, note = a["title"], f"Alarm (was {a['local_hhmm']}): {a['title']}"
            m.alarms.delete(body.id)
        pid = m.tasks.park(title[:64], note)
        m.set_ack("Parked for later")
        m.changed()
    if body.kind == "reminder":  # a reminder made from a meeting's action item: the item is parked now
        s.meetings.reopen_orphans(moved={body.id: ("parked", pid)})
    return {"parked_id": pid}


@router.post("/parked/{pid}/promote")
def promote(pid: str, req: Request) -> dict[str, Any]:
    """A parked task resumes with its steps; a parked thought is broken into concrete steps by Kimi
    (the device shows "Planning..." meanwhile). If Kimi fails the note stays parked."""
    s = svc(req)
    p = s.manager.tasks.get_parked(pid)
    if p is None or p["status"] != "PARKED":
        raise HTTPException(404, "parked item not found")
    resumed = s.manager.resume_parked_task(pid)
    if resumed:
        s.manager.set_ack(f"Back in today: {p['title']}")
        s.manager.changed()
        return {"task_id": resumed, "resumed": True, "title": p["title"]}
    s.voice._set_overlay("THINKING", "Breaking into steps...")
    try:
        t = s.plan_task(p["source_text"] or p["title"])
    except PlannerError as e:
        raise HTTPException(502, f"Kimi couldn't plan this: {e}") from e
    finally:
        s.voice._set_overlay(None)
    day = t.start_local[:10] if t.start_local else datetime.now(s.manager.tz).date().isoformat()
    tid = s.manager.tasks.create_task(t.title or p["title"], [x.model_dump() for x in t.steps], day, s.manager.tz.key,
                                      short_title=t.short_title, start_hhmm=t.start_local[11:16] if t.start_local else None)
    s.manager.tasks.set_parked_status(pid, "PROMOTED")
    title = t.title or p["title"]
    s.manager.set_ack(f"Added to today: {t.short_title or title}")  # PIP's toast and the app's banner
    if s.manager.active_step() is None:
        s.manager.activate_task(tid)
    else:
        s.manager.changed()
    return {"task_id": tid, "title": title, "steps": len(t.steps)}


@router.delete("/parked/{pid}")
def dismiss_parked(pid: str, req: Request) -> dict[str, bool]:
    s = svc(req)
    if not s.manager.tasks.set_parked_status(pid, "DISMISSED"):
        raise HTTPException(404, "parked item not found")
    s.manager.changed()
    s.meetings.reopen_orphans()  # parked from a meeting's action item: the item is undecided again
    return {"dismissed": True}


class ConfirmIn(BaseModel):
    items: list[dict[str, Any]] | None = None


@router.post("/confirmation/confirm")
def confirm(body: ConfirmIn, req: Request) -> dict[str, Any]:
    return {"scheduled_ids": svc(req).manager.confirm_pending(body.items)}


@router.post("/confirmation/dismiss")
def dismiss(req: Request) -> dict[str, bool]:
    svc(req).manager.dismiss_pending()
    return {"dismissed": True}


@router.get("/calendar")
def calendar(req: Request, start: date, days: int = 7, others: bool = False) -> list[dict[str, Any]]:
    """Tasks, reminders, alarms - plus meeting action items that have a date and are still undecided (kind 3:
    the user's own and unowned ones; `others=true` adds other people's)."""
    from ..meetings.actions import calendar_items

    s = svc(req)
    m = s.manager
    days = min(days, 42)
    tasks, rems, alarms = m.tasks.list_tasks(), m.tasks.reminders(include_done=True), m.alarms.list()
    from_meetings = calendar_items(s.meetings.repo.all_with_summaries(), start, days, others)
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        items = day_items(tasks, rems, alarms, d, m.tz) + from_meetings.get(d.isoformat(), [])
        out.append({"date": d.isoformat(), "items": items})
    return out


@router.get("/device/framebuffer.png")
async def framebuffer(req: Request) -> Response:
    png = await svc(req).link.framebuffer_png()
    if png is None:
        raise HTTPException(503, "device not connected")
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


class ButtonIn(BaseModel):
    button: Literal["KEY", "BOOT"]
    gesture: Literal["SHORT", "DOUBLE", "HOLD"]
    hold_ms: int = Field(default=0, ge=0, le=65000)


@router.post("/device/simulate-button")
def simulate_button(body: ButtonIn, req: Request) -> dict[str, Any]:
    action = {"SHORT": 0, "DOUBLE": 1, "HOLD": 2}[body.gesture]
    hold = body.hold_ms or (1300 if body.button == "BOOT" else 800)
    try:
        sent = svc(req).link.simulate_button(0 if body.button == "KEY" else 1, action, hold if action == 2 else 0)
    except PermissionError as e:
        raise HTTPException(409, str(e)) from None
    if not sent:
        raise HTTPException(503, "simulator not connected")
    return {"sent": True}


@router.get("/device/diagnostics")
async def diagnostics(req: Request) -> dict[str, Any]:
    s = svc(req)
    diag = await s.link.diagnostics() if s.link.linked else None
    return {"linked": s.link.linked, "transport": s.link.transport_kind, "diag": diag,
            "heartbeat": s.link.last_heartbeat}


@router.get("/voice/sessions")
def voice_sessions(req: Request) -> list[dict[str, Any]]:
    return svc(req).manager.device.voice_sessions()


@router.get("/diagnostics/export")
async def export(req: Request) -> dict[str, Any]:
    from .routes_settings import settings  # local import: routes_settings imports this module's peers

    s = svc(req)
    return {"settings": settings(req), "health": health(req),
            "device": await diagnostics(req), "events": [dict(r) for r in s.db.query(
                "SELECT ts_utc, level, category, message FROM event_log ORDER BY id DESC LIMIT 200")]}
