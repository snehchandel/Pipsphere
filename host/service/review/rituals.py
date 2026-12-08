"""The end-of-day shutdown and the weekly review: what they show (facts) and what saving them does.

Shutdown (Newport's "shutdown complete"; Masicampo & Baumeister 2011: a concrete plan for an unfinished goal stops
it from nagging): see what got done, decide each open item, note where you left off, and set the first thing for
tomorrow as an implementation intention ("When it's 09:00, I'll start: ..." - Gollwitzer & Sheeran 2006).

Weekly review (Allen's GTD weekly review, trimmed for ADHD): celebrate the week, empty the parked inbox (keep, do
today, let go), see undecided meeting action items, look at the next 7 days, pick up to three intentions."""
from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from ..calendar.agenda import day_items, logical_today
from ..storage.db import Database, utcnow
from .stats import done_steps, focus_stats

if TYPE_CHECKING:
    from ..state.manager import DeviceStateManager

KINDS = ("shutdown", "weekly")


class RitualRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, kind: str, period: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM rituals WHERE kind=? AND period=?", (kind, period))
        return self._out(r) if r else None

    def before(self, kind: str, period: str) -> dict[str, Any] | None:
        """The latest one before `period` (yesterday's shutdown, last week's review)."""
        r = self.db.one("SELECT * FROM rituals WHERE kind=? AND period<? ORDER BY period DESC LIMIT 1", (kind, period))
        return self._out(r) if r else None

    def save(self, kind: str, period: str, data: dict[str, Any]) -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError(kind)
        with self.db.tx() as c:
            c.execute("INSERT INTO rituals(kind, period, data_json, done_at) VALUES (?,?,?,?) "
                      "ON CONFLICT(kind, period) DO UPDATE SET data_json=excluded.data_json, done_at=excluded.done_at",
                      (kind, period, json.dumps(data), utcnow()))
        return self.get(kind, period) or {}

    def recent(self, kind: str, limit: int = 8) -> list[dict[str, Any]]:
        return [self._out(r) for r in self.db.query(
            "SELECT * FROM rituals WHERE kind=? ORDER BY period DESC LIMIT ?", (kind, limit))]

    @staticmethod
    def _out(r: Any) -> dict[str, Any]:
        try:
            data = json.loads(r["data_json"] or "{}")
        except ValueError:
            data = {}
        return {"kind": r["kind"], "period": r["period"], "done_at": r["done_at"], **data}


def today_of(m: DeviceStateManager, now: datetime | None = None) -> date:
    """The user's today (before their day starts it is still yesterday, ADR-051)."""
    return logical_today(now or datetime.now(m.tz), m.day_window[1])


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _open_items(m: DeviceStateManager, day: date) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Today's done and open tasks/reminders (the shutdown decides each open one), overdue tasks first."""
    tasks = m.tasks.list_tasks()
    items = day_items(tasks, m.tasks.reminders(include_done=True), m.alarms.list(), day, m.tz)
    done = [i for i in items if i["done"] and i["kind"] in (0, 1)]
    open_ = [{**i, "overdue": False} for i in items if not i["done"] and i["kind"] in (0, 1)]
    overdue = [{"id": t["id"], "title": t["title"], "hhmm": "", "kind": 0, "done": False, "active": False,
                "overdue": True, "date": t["target_date"]}
               for t in tasks if not t.get("rrule_days") and t["status"] not in ("COMPLETED", "ARCHIVED")
               and str(t.get("target_date") or "") < day.isoformat()]
    return done, overdue + open_


def _agenda(m: DeviceStateManager, day: date, kinds: tuple[int, ...] = (0, 1, 2)) -> list[dict[str, Any]]:
    items = day_items(m.tasks.list_tasks(), m.tasks.reminders(include_done=True), m.alarms.list(), day, m.tz)
    return [{"id": i["id"], "title": i["title"], "hhmm": i["hhmm"], "kind": i["kind"]}
            for i in items if not i["done"] and i["kind"] in kinds]


def _mine_undecided(actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Meeting action items still waiting for a decision that are the user's (or nobody's)."""
    return [{"meeting_id": a["meeting_id"], "meeting": a.get("meeting") or "", "index": a["index"],
             "task": a.get("task") or "", "due_date": a.get("due_date"), "mine": bool(a.get("mine"))}
            for a in actions if a.get("status", "new") == "new" and not a.get("done")
            and (a.get("mine") or not a.get("owner"))]


def shutdown_facts(m: DeviceStateManager, repo: RitualRepo, actions: list[dict[str, Any]],
                   now: datetime | None = None) -> dict[str, Any]:
    today = today_of(m, now)
    done, open_ = _open_items(m, today)
    steps = done_steps(m.db, m.tz, today, today)
    parked_today = [p for p in m.tasks.parked()
                    if _created_local(p.get("created_at"), m) == today]
    tomorrow = today + timedelta(days=1)
    return {
        "date": today.isoformat(),
        "tomorrow": tomorrow.isoformat(),
        "done": done,
        "steps_done": [{"title": s["title"], "task": s["task_title"], "minutes": s["duration_min"]} for s in steps],
        "minutes_done": sum(int(s["duration_min"] or 0) for s in steps),
        "open": open_,
        "parked_today": [{"id": p["id"], "title": p["title"]} for p in parked_today],
        "loose_ends": len(_mine_undecided(actions)),
        "tomorrow_items": _agenda(m, tomorrow),
        "timer_running": m.timer.state == "RUNNING",
        "record": repo.get("shutdown", today.isoformat()),
        "previous": repo.before("shutdown", today.isoformat()),
    }


def _created_local(created_at: str | None, m: DeviceStateManager) -> date | None:
    try:
        return datetime.strptime(str(created_at), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(m.tz).date()
    except ValueError:
        return None


def intention(title: str, hhmm: str | None, where: str | None) -> str:
    """The if-then plan PIP shows as the task's cue: "When it's 09:00 at my desk, I'll start: Write the intro"."""
    when = f"When it's {hhmm}" if hhmm else "First thing"
    place = f" at {where.strip()}" if where and where.strip() else ""
    return f"{when}{place}, I'll start: {title.strip()}"[:200]


def close_day(m: DeviceStateManager, repo: RitualRepo, *, left_off: str = "", carry_over: bool = False,
              first_title: str | None = None, first_task_id: str | None = None, first_hhmm: str | None = None,
              first_where: str | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Save today's shutdown. Pauses a running timer, moves what is still open to tomorrow when asked (one-off
    tasks and reminders; repeating tasks come back by themselves) and makes the first thing for tomorrow: an
    existing task moved to tomorrow, or a new one, with its start time and the if-then cue. Returns the record and
    what was made, so the app can say it ("Tomorrow 09:00: Write the intro")."""
    today = today_of(m, now)
    tomorrow = today + timedelta(days=1)
    moved: list[str] = []
    first: dict[str, Any] | None = None
    with m.lock:
        if m.timer.state == "RUNNING":
            m.timer_pause()
        if carry_over:
            _, open_ = _open_items(m, today)
            for i in open_:
                if i.get("recurring"):
                    continue
                if i["kind"] == 0 and m.move_task(i["id"], tomorrow.isoformat()):
                    moved.append(i["title"])
                elif i["kind"] == 1 and _move_reminder(m, i["id"], tomorrow):
                    moved.append(i["title"])
        if first_task_id:
            t = m.tasks.get_task(first_task_id)
            if t is not None and t["status"] not in ("COMPLETED", "ARCHIVED"):
                if t["target_date"] != tomorrow.isoformat():
                    m.move_task(first_task_id, tomorrow.isoformat())
                m.tasks.update_task(first_task_id, start_hhmm=first_hhmm or "",
                                    if_then_cue=intention(t["title"], first_hhmm, first_where))
                first = {"id": first_task_id, "title": t["title"], "date": tomorrow.isoformat(), "hhmm": first_hhmm,
                         "new": False}
        elif first_title and first_title.strip():
            from ..planner.step_templates import steps_for

            title = first_title.strip()[:120]
            tid = m.tasks.create_task(title, steps_for(title), tomorrow.isoformat(), m.tz.key, start_hhmm=first_hhmm,
                                      if_then_cue=intention(title, first_hhmm, first_where), source="manual")
            first = {"id": tid, "title": title, "date": tomorrow.isoformat(), "hhmm": first_hhmm, "new": True}
        data = {"left_off": left_off.strip()[:500], "first": first, "moved": moved}
        record = repo.save("shutdown", today.isoformat(), data)
        m.set_ack("Shutdown complete")
        m.changed("review_saved", ritual="shutdown", period=today.isoformat())
    return {"record": record, "first": first, "moved": moved}


def _move_reminder(m: DeviceStateManager, rid: str, day: date) -> bool:
    r = next((x for x in m.tasks.reminders(include_done=True) if x["id"] == rid), None)
    if r is None:
        return False
    local = datetime.strptime(r["due_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(m.tz)
    new = datetime.combine(day, local.time(), tzinfo=m.tz)
    return m.tasks.update_reminder(rid, due_utc=new.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))


def weekly_facts(m: DeviceStateManager, repo: RitualRepo, actions: list[dict[str, Any]],
                 now: datetime | None = None) -> dict[str, Any]:
    today = today_of(m, now)
    monday = week_start(today)
    _, open_ = _open_items(m, today)
    parked = []
    for p in m.tasks.parked():
        made = _created_local(p.get("created_at"), m)
        parked.append({"id": p["id"], "title": p["title"], "has_steps": bool(p.get("task_id")),
                       "age_days": (today - made).days if made else 0, "note": (p.get("source_text") or "")[:200]})
    upcoming = []
    for i in range(1, 8):
        d = today + timedelta(days=i)
        upcoming.append({"date": d.isoformat(), "items": _agenda(m, d)})
    undecided = _mine_undecided(actions)
    last = repo.before("weekly", monday.isoformat())
    return {
        "week_start": monday.isoformat(),
        "today": today.isoformat(),
        "stats": focus_stats(m.db, m.tz, today, 14),
        "parked": parked,
        "overdue": [i for i in open_ if i.get("overdue")],
        "meeting_items": undecided[:8],
        "meeting_items_total": len(undecided),
        "upcoming": upcoming,
        "last_week": last,
        "record": repo.get("weekly", monday.isoformat()),
    }


def save_week(m: DeviceStateManager, repo: RitualRepo, intentions: list[str], note: str = "",
              now: datetime | None = None) -> dict[str, Any]:
    monday = week_start(today_of(m, now)).isoformat()
    picks = [x.strip()[:120] for x in intentions if x and x.strip()][:3]
    record = repo.save("weekly", monday, {"intentions": picks, "note": note.strip()[:1000]})
    m.set_ack("Weekly review done")
    m.changed("review_saved", ritual="weekly", period=monday)
    return record
