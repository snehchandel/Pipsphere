"""Focus progress from finished steps (steps.completed_at): per day, this week and a kind sentence.

No streaks on purpose: a broken streak makes people stop (Silverman & Barasch, JCR 2023), and self-blame after a
slip predicts more procrastination (Wohl et al. 2010). So progress is counted ("on 4 of the last 7 days"), never
lost, and the wording never points at a gap."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..storage.db import Database


def _local_date(utc_iso: str, tz: ZoneInfo) -> date | None:
    try:
        return datetime.strptime(utc_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(tz).date()
    except (TypeError, ValueError):
        return None


def done_steps(db: Database, tz: ZoneInfo, start: date, end: date) -> list[dict[str, Any]]:
    """Finished steps whose local finishing day is in [start, end], with their task's title and local day."""
    lo = datetime.combine(start - timedelta(days=1), datetime.min.time(), tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = db.query("SELECT s.id, s.task_id, s.title, s.duration_min, s.completed_at, t.title AS task_title, "
                    "t.status AS task_status FROM steps s JOIN tasks t ON t.id = s.task_id "
                    "WHERE s.status = 'COMPLETED' AND s.completed_at IS NOT NULL AND s.completed_at >= ? "
                    "ORDER BY s.completed_at", (lo,))
    out = []
    for r in rows:
        d = _local_date(r["completed_at"], tz)
        if d is not None and start <= d <= end:
            out.append({**dict(r), "day": d.isoformat()})
    return out


def finished_tasks(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tasks completed in the window: COMPLETED, dated by their last finished step there (newest first)."""
    last: dict[str, dict[str, Any]] = {}
    for s in steps:
        if s["task_status"] == "COMPLETED":
            last[s["task_id"]] = {"id": s["task_id"], "title": s["task_title"], "day": s["day"]}
    return sorted(last.values(), key=lambda t: t["day"], reverse=True)


def kind_words(active_days: int, steps_today: int) -> str:
    """One sentence about the week. Counts what happened; a quiet week is a fresh start, never a failure."""
    if steps_today and active_days >= 5:
        return f"You moved things forward on {active_days} of the last 7 days, today too. That's a real rhythm."
    if active_days >= 3:
        return f"You moved things forward on {active_days} of the last 7 days."
    if active_days:
        return (f"You got steps done on {active_days} day{'s' if active_days > 1 else ''} this week. "
                "Every one of them counts.")
    return "A quiet week so far. One 2-minute step is enough to start again."


def focus_stats(db: Database, tz: ZoneInfo, today: date, days: int = 14) -> dict[str, Any]:
    """Steps and minutes per day for the last `days` days (oldest first), the last 7 days in sum, today, the
    tasks finished this week and a kind sentence. Minutes are the steps' planned lengths (what was sized and done)."""
    days = max(7, min(days, 90))
    start = today - timedelta(days=days - 1)
    steps = done_steps(db, tz, start, today)
    per: dict[str, dict[str, int]] = {}
    for s in steps:
        d = per.setdefault(s["day"], {"steps": 0, "minutes": 0})
        d["steps"] += 1
        d["minutes"] += int(s["duration_min"] or 0)
    series = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        series.append({"date": d, **per.get(d, {"steps": 0, "minutes": 0})})
    week = series[-7:]
    week_start = (today - timedelta(days=6)).isoformat()
    in_week = [s for s in steps if s["day"] >= week_start]
    tasks = finished_tasks(in_week)
    active_days = sum(1 for d in week if d["steps"])
    best = max(series, key=lambda d: (d["steps"], d["date"]))
    return {
        "today": series[-1],
        "days": series,
        "week": {"steps": sum(d["steps"] for d in week), "minutes": sum(d["minutes"] for d in week),
                 "active_days": active_days, "tasks_done": len(tasks)},
        "best_day": best if best["steps"] else None,
        "finished": tasks[:20],
        "words": kind_words(active_days, series[-1]["steps"]),
    }
