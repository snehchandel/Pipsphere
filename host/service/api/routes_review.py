"""REST: review rituals (review/) - focus progress, the end-of-day shutdown, the weekly review and the "stuck?" moves.

Not listed in access/apps.py RULES, so closed to connected apps' keys: these are the user's own reflections."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..review import rituals, unstick
from ..review.stats import focus_stats
from .routes_core import svc

router = APIRouter(prefix="/api/v1/review")
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


def _repo(req: Request) -> rituals.RitualRepo:
    return rituals.RitualRepo(svc(req).db)


def _actions(req: Request) -> list[dict[str, Any]]:
    try:
        return svc(req).meetings.action_items()
    except Exception:  # meetings are optional for a review: never fail the whole page on them
        return []


@router.get("/stats")
def stats(req: Request, days: int = 14) -> dict[str, Any]:
    """Steps and minutes per day, the last 7 days, tasks finished this week and a kind sentence (no streaks)."""
    m = svc(req).manager
    return focus_stats(m.db, m.tz, rituals.today_of(m), days)


@router.get("/shutdown")
def shutdown(req: Request) -> dict[str, Any]:
    """Today for the shutdown: done, still open (overdue first), tomorrow, and yesterday's note."""
    return rituals.shutdown_facts(svc(req).manager, _repo(req), _actions(req))


class ShutdownIn(BaseModel):
    left_off: str = Field(default="", max_length=500)
    carry_over: bool = False  # the rest of today's open items go to tomorrow
    first_title: str | None = Field(default=None, max_length=120)  # a new first thing for tomorrow
    first_task_id: str | None = Field(default=None, max_length=80)  # or an existing task
    first_hhmm: str | None = Field(default=None, pattern=HHMM)
    first_where: str | None = Field(default=None, max_length=60)


@router.post("/shutdown")
def close_day(body: ShutdownIn, req: Request) -> dict[str, Any]:
    return rituals.close_day(svc(req).manager, _repo(req), left_off=body.left_off, carry_over=body.carry_over,
                             first_title=body.first_title, first_task_id=body.first_task_id,
                             first_hhmm=body.first_hhmm, first_where=body.first_where)


@router.get("/weekly")
def weekly(req: Request) -> dict[str, Any]:
    """The week for the review: progress, the parked inbox, overdue tasks, meeting items, the next 7 days."""
    return rituals.weekly_facts(svc(req).manager, _repo(req), _actions(req))


class WeeklyIn(BaseModel):
    intentions: list[str] = Field(default_factory=list, max_length=3)
    note: str = Field(default="", max_length=1000)


@router.post("/weekly")
def save_week(body: WeeklyIn, req: Request) -> dict[str, Any]:
    return rituals.save_week(svc(req).manager, _repo(req), body.intentions, body.note)


@router.get("/history")
def history(req: Request) -> dict[str, Any]:
    r = _repo(req)
    return {"shutdown": r.recent("shutdown"), "weekly": r.recent("weekly")}


class StarterIn(BaseModel):
    step_id: str | None = Field(default=None, max_length=80)  # default: the step in focus
    run: bool = True


@router.post("/unstick/starter")
def starter(req: Request, body: StarterIn | None = None) -> dict[str, Any]:
    body = body or StarterIn()
    step = unstick.add_starter(svc(req).manager, body.step_id, body.run)
    if step is None:
        raise HTTPException(409, "No open step to start.")
    return {"step": step, "state": svc(req).manager.full_state()}


class CaptureIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/unstick/capture")
def capture(body: CaptureIn, req: Request) -> dict[str, Any]:
    if not body.text.strip():
        raise HTTPException(422, "Write the thought down first.")
    return {"parked_id": unstick.capture(svc(req).manager, body.text)}


class CueIn(BaseModel):
    task_id: str = Field(min_length=1, max_length=80)
    cue: str = Field(min_length=1, max_length=200)


@router.post("/unstick/cue")
def cue(body: CueIn, req: Request) -> dict[str, Any]:
    if not unstick.set_cue(svc(req).manager, body.task_id, body.cue):
        raise HTTPException(404, "task not found")
    return {"ok": True}
