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
    note: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = Field(default=None, max_length=8)


@router.get("/reminders")
def reminders(req: Request) -> list[dict[str, Any]]:
    """Every reminder, done ones too, each with its tags (the Reminders page lists and filters by them)."""
    from ..tags import TagRepo
    s = svc(req)
    out = s.manager.tasks.reminders(include_done=True)
    tags = TagRepo(s.db).for_items("reminder", [r["id"] for r in out])
    for r in out:
        r["tags"] = tags.get(r["id"], [])
    return out


@router.post("/reminders")
def add_reminder(body: ReminderIn, req: Request) -> dict[str, Any]:
    s = svc(req)
    local = body.due_local if body.due_local.tzinfo else body.due_local.replace(tzinfo=s.manager.tz)
    rid = s.manager.tasks.add_reminder(body.title, local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                       s.manager.tz.key, body.if_then_cue)
    if body.note:
        s.manager.tasks.update_reminder(rid, note=body.note)
    if body.tags:
        from ..tags import TagRepo
        TagRepo(s.db).set_item("reminder", rid, body.tags)
    s.manager.changed()
    return {"id": rid}


class ReminderPatch(BaseModel):
    title: str | None = None
    due_local: datetime | None = None
    done: bool | None = None
    folder_id: str | None = None  # "" takes it out of its folder
    note: str | None = Field(default=None, max_length=2000)  # "" clears it


@router.patch("/reminders/{rid}")
def patch_reminder(rid: str, body: ReminderPatch, req: Request) -> dict[str, bool]:
    s = svc(req)
    due = None
    if body.due_local:
        local = body.due_local if body.due_local.tzinfo else body.due_local.replace(tzinfo=s.manager.tz)
        due = local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    ok = s.manager.tasks.update_reminder(rid, title=body.title, due_utc=due,
                                         done=None if body.done is None else int(body.done),
                                         folder_id=body.folder_id, note=body.note)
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
    s.library.forget("reminder", rid)
    s.meetings.reopen_orphans()  # a reminder made from a meeting's action item: the item is undecided again
    return {"deleted": True}


class ToTaskIn(BaseModel):
    focus: bool = True  # put it on the timer (the Today page's Focus button); else a task on the reminder's day


@router.post("/reminders/{rid}/task")
def reminder_to_task(rid: str, body: ToTaskIn, req: Request) -> dict[str, Any]:
    """A reminder becomes a task: one 25-minute step (Break into steps asks Kimi for smaller ones) and the reminder
    is gone, so the item is listed once. An open task of the same title on that day is reused, not doubled. A
    meeting's action item that became the reminder now points at the task."""
    s = svc(req)
    m = s.manager
    with m.lock:
        r = next((x for x in m.tasks.reminders(include_done=True) if x["id"] == rid), None)
        if r is None:
            raise HTTPException(404, "reminder not found")
        today = datetime.now(m.tz).date().isoformat()
        due = datetime.fromisoformat(r["due_utc"].replace("Z", "+00:00")).astimezone(m.tz).date().isoformat()
        day = today if body.focus else due
        same = next((t for t in m.tasks.list_tasks(date_from=day, date_to=day, include_done=False)
                     if t["title"].strip().lower() == r["title"].strip().lower() and not t.get("rrule_days")), None)
        if same:
            tid = same["id"]
        else:
            tid = m.tasks.create_task(r["title"], [{"title": r["title"], "duration_min": 25}], day,
                                      m.tz.key, if_then_cue=r.get("if_then_cue"), source="reminder",
                                      folder_id=r.get("folder_id"))
        m.tasks.delete_reminder(rid)
        m.set_ack(f"Now a task: {r['title']}")
        m.changed()
    s.meetings.reopen_orphans(moved={rid: ("task", tid)})
    if body.focus and m.device.state().get("active_task_id") != tid:
        m.activate_task(tid)
    return {"task_id": tid, "title": r["title"], "reused": same is not None}


class BreakDownIn(BaseModel):
    minutes: int | None = Field(default=None, ge=2, le=480)  # the time the steps must fit; default: the open steps'


def fit_minutes(steps: list[dict[str, Any]], budget: int) -> list[dict[str, Any]]:
    """Scale the steps' minutes so they add up to the time the user set (each at least 1 minute; a 2-minute starter
    keeps its 2 minutes when there is room)."""
    if not steps or budget < len(steps):
        return steps
    fixed = [bool(x.get("is_starter")) and int(x["duration_min"]) <= 2 for x in steps]
    room = budget - sum(int(x["duration_min"]) for x, f in zip(steps, fixed, strict=True) if f)
    flex = [int(x["duration_min"]) for x, f in zip(steps, fixed, strict=True) if not f]
    if not flex or room < len(flex):
        fixed, room, flex = [False] * len(steps), budget, [int(x["duration_min"]) for x in steps]
    total = sum(flex) or 1
    out, given, k = [], 0, 0
    n_flex = len(flex)
    for x, f in zip(steps, fixed, strict=True):
        if f:
            out.append(x)
            continue
        k += 1
        mins = room - given if k == n_flex else max(1, round(int(x["duration_min"]) * room / total))
        mins = max(1, min(mins, room - given - (n_flex - k)))
        given += mins
        out.append({**x, "duration_min": mins})
    return out


@router.post("/tasks/{tid}/breakdown")
def break_down(tid: str, req: Request, body: BreakDownIn | None = None) -> dict[str, Any]:
    """Kimi breaks a task into small steps, on the user's request (a button). Finished steps stay, the open ones
    are replaced by steps that fit the time the user set (default: the open steps' time). Not while its timer
    runs: the step being timed would disappear."""
    s = svc(req)
    m = s.manager
    task = m.tasks.get_task(tid)
    if task is None:
        raise HTTPException(404, "task not found")
    on_timer = m.device.state().get("active_step_id")
    budget = (body.minutes if body else None) or sum(
        max(1, round((m.timer.remaining_ms / 1000 if x["id"] == on_timer else x["remaining_sec"]) / 60))
        for x in task["steps"] if x["status"] != "COMPLETED") or None
    active = m.device.state().get("active_task_id") == tid
    if active and m.timer.state == "RUNNING":
        raise HTTPException(409, "Pause the timer first, then break it into steps.")
    done = [x["title"] for x in task["steps"] if x["status"] == "COMPLETED"]
    text = task["title"]
    for extra in (task.get("note"), task.get("if_then_cue")):
        if extra and extra.strip() and extra.strip() != task["title"]:
            text += f"\n{extra.strip()}"
    if done:
        text += "\nAlready done: " + "; ".join(done)
    if budget:
        text += f"\nTime available: about {budget} minutes in total for the steps."
    s.voice._set_overlay("THINKING", "Breaking into steps...")
    try:
        t = s.plan_task(text)
    except PlannerError as e:
        raise HTTPException(502, f"Kimi couldn't break this into steps: {e}") from e
    finally:
        s.voice._set_overlay(None)
    steps = [x.model_dump() for x in t.steps]
    if budget:
        steps = fit_minutes(steps, budget)
    with m.lock:
        if active and m.timer.state == "RUNNING":
            raise HTTPException(409, "The timer was started meanwhile: pause it, then try again.")
        if not m.tasks.replace_unfinished_steps(tid, steps):
            raise HTTPException(404, "task not found")
        m.set_ack(f"{len(steps)} steps: {task.get('short_title') or task['title']}")
        if m.device.state().get("active_task_id") == tid:
            m.activate_task(tid)  # the step in focus was replaced: load the first new one
        else:
            m.changed("task_refined", task_id=tid)
    return {"task_id": tid, "title": task["title"], "steps": len(steps),
            "minutes": sum(int(x["duration_min"]) for x in steps)}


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
                                      short_title=t.short_title, start_hhmm=t.start_local[11:16] if t.start_local else None,
                                      source="brain_dump")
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
    events = s.calendar.events_for(start.isoformat(), days) if getattr(s, "calendar", None) else []
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        items = day_items(tasks, rems, alarms, d, m.tz, events) + from_meetings.get(d.isoformat(), [])
        out.append({"date": d.isoformat(), "items": items})
    # tasks and reminders show their tags on the calendar (the day panel edits them)
    from ..tags import TagRepo
    repo = TagRepo(s.db)
    by_kind = {k: repo.for_items(name, [i["id"] for d in out for i in d["items"] if i["kind"] == k])
               for k, name in ((0, "task"), (1, "reminder"), (4, "event"))}
    for d in out:
        for i in d["items"]:
            if i["kind"] in by_kind:
                i["tags"] = by_kind[i["kind"]].get(i["id"], [])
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
