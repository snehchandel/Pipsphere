"""REST: the Plan tab (review/plan.py, ADR-072) - the backlog of everything without a day, the added-vs-finished
chart, and putting a row on a day.

Not listed in access/apps.py RULES, so closed to connected apps' keys, like the review routes."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..review import plan
from .routes_core import svc

router = APIRouter(prefix="/api/v1/plan")


def _meetings(req: Request) -> Any:
    return getattr(svc(req), "meetings", None)


@router.get("/backlog")
def backlog(req: Request, scope: str = "week") -> dict[str, Any]:
    """Overdue, parked and recent meeting items (scope: week | 14d | all, for the meetings), with source and age."""
    return plan.backlog(svc(req).manager, _meetings(req), scope)


@router.get("/burn")
def burn(req: Request, days: int = 14) -> dict[str, Any]:
    """Per day: items that came in and items finished; this week's sums; how many are open and the oldest's age."""
    return plan.burn(svc(req).manager, _meetings(req), days)


class ScheduleIn(BaseModel):
    key: str = Field(min_length=3, max_length=200)  # a backlog row's key: task:<id>, reminder:<id>, parked:<id>, action:<meeting>:<i>
    date: date
    time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


@router.post("/schedule")
def schedule(body: ScheduleIn, req: Request) -> dict[str, Any]:
    try:
        return plan.schedule(svc(req).manager, _meetings(req), body.key, body.date, body.time)
    except KeyError as e:
        raise HTTPException(404, "That item isn't there any more.") from e
