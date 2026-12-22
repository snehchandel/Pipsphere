"""The Plan tab (ADR-072): everything that still needs a day, in one list, and how fast things come in and get done.

The backlog gathers what tends to sit unplanned: overdue tasks and reminders, parked notes, and the action items of
recent meetings - the user's and other people's, undecided, declined, or already made into a task or reminder (then
shown as that task or reminder, `accepted`). Each row carries where it came from and the day it was created, so the
app can sort by age or priority and filter by source. `schedule` puts any row on a day (and a time) in one call:
a task or reminder moves, a parked note becomes a task (no AI, the step templates), a meeting item becomes a task.

`burn` counts per day what came in (tasks, reminders, parked notes and undecided meeting items of the user's) and what
got finished (tasks and reminders, by their completed_at / done_at), so the chart shows whether the pile grows."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from .rituals import today_of, week_start

if TYPE_CHECKING:
    from ..meetings.service import MeetingService
    from ..state.manager import DeviceStateManager

SOURCE_LABEL = {"brain_dump": "Brain dump", "voice": "Voice", "manual": "Typed", "app": "Typed", "text": "Typed",
                "pip": "Pipsphere", "note": "Note", "reminder": "Reminder", "timer": "Timer"}


def _local(ts: str | None, tz: Any) -> datetime | None:
    try:
        return datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(tz)
    except ValueError:
        return None


def _day(ts: str | None, tz: Any) -> date | None:
    d = _local(ts, tz)
    return d.date() if d else None


def _since(scope: str, today: date) -> date | None:
    """Which meetings' action items to show: this week (from Monday), the last 14 days, or all (None)."""
    if scope == "all":
        return None
    if scope == "14d":
        return today - timedelta(days=13)
    return week_start(today)


def backlog(m: DeviceStateManager, meetings: MeetingService | None, scope: str = "week",
            now: datetime | None = None) -> dict[str, Any]:
    tz = m.tz
    today = today_of(m, now)
    since = _since(scope, today)
    actions = []
    if meetings is not None:
        try:
            actions = meetings.action_items()
        except Exception:  # meetings are optional: never fail the plan on them
            actions = []

    def recent(a: dict[str, Any]) -> bool:
        d = _day(a.get("started_at"), tz)
        return since is None or (d is not None and d >= since)

    by_ref = {str(a["ref_id"]): a for a in actions if a.get("ref_id") and a.get("status") in ("task", "reminder", "parked")}
    rows: list[dict[str, Any]] = []

    def src(a: dict[str, Any] | None, raw: str | None) -> dict[str, Any]:
        if a is not None:
            return {"kind": "meeting", "label": a.get("meeting") or "Meeting", "meeting_id": a["meeting_id"]}
        return {"kind": raw or "other", "label": SOURCE_LABEL.get(raw or "", "")}

    def row(kind: str, rid: str, title: str, created: date | None, day: date | None, hhmm: str, state: str,
            a: dict[str, Any] | None, raw_source: str | None = None, important: bool = False, **extra: Any) -> None:
        rows.append({
            "key": f"{kind}:{rid}", "type": kind, "id": rid, "title": title,
            "created": created.isoformat() if created else None,
            "age_days": (today - created).days if created else 0,
            "date": day.isoformat() if day else None, "hhmm": hhmm or "", "state": state,
            "accepted": a is not None, "important": important,
            "source": src(a, raw_source),
            "owner": (a or {}).get("owner") or None, "mine": bool((a or {}).get("mine", True)) if a else True,
            **extra})

    # tasks: overdue ones, plus the ones made from a recent meeting (accepted) wherever they are now
    for t in m.tasks.list_tasks():
        if t.get("rrule_days") or t["status"] == "ARCHIVED":
            continue
        a = by_ref.get(t["id"])
        a_recent = a if a is not None and recent(a) else None
        day = date.fromisoformat(t["target_date"]) if t.get("target_date") else None
        done = t["status"] == "COMPLETED"
        overdue = not done and day is not None and day < today
        if not (overdue or a_recent is not None):
            continue
        state = "done" if done else "overdue" if overdue else "planned"
        row("task", t["id"], t["title"], _day(t.get("created_at"), tz), day, t.get("start_hhmm") or "", state,
            a, t.get("source"), important=int(t.get("priority") or 0) > 0)
    # reminders: overdue ones, plus the ones made from a recent meeting
    for r in m.tasks.reminders(include_done=True):
        a = by_ref.get(r["id"])
        a_recent = a if a is not None and recent(a) else None
        due = _local(r.get("due_utc"), tz)
        done = bool(r.get("done"))
        overdue = not done and due is not None and due.date() < today
        if not (overdue or a_recent is not None):
            continue
        state = "done" if done else "overdue" if overdue else "planned"
        row("reminder", r["id"], r["title"], _day(r.get("created_at"), tz), due.date() if due else None,
            due.strftime("%H:%M") if due else "", state, a, None)
    # parked notes: all of them (they have no day yet)
    for p in m.tasks.parked():
        a = by_ref.get(p["id"])
        row("parked", p["id"], p["title"], _day(p.get("created_at"), tz), None, "", "parked", a, None,
            note=(p.get("source_text") or "")[:200])
    # meeting items not made into anything yet (undecided, declined, done in the meeting itself)
    for a in actions:
        if not recent(a) or a.get("status", "new") not in ("new", "dismissed"):
            continue
        state = "done" if a.get("done") else "not_for_me" if a.get("status") == "dismissed" else "to_decide"
        due = date.fromisoformat(a["due_date"]) if a.get("due_date") else None
        rows.append({
            "key": f"action:{a['meeting_id']}:{a['index']}", "type": "action", "id": f"{a['meeting_id']}:{a['index']}",
            "meeting_id": a["meeting_id"], "index": a["index"], "title": a.get("task") or "",
            "created": (d.isoformat() if (d := _day(a.get("started_at"), tz)) else None),
            "age_days": (today - d).days if d else 0,
            "date": due.isoformat() if due else None, "hhmm": a.get("due_time") or "", "state": state,
            "accepted": False, "important": False,
            "source": {"kind": "meeting", "label": a.get("meeting") or "Meeting", "meeting_id": a["meeting_id"]},
            "owner": a.get("owner") or None, "mine": bool(a.get("mine")) or not a.get("owner")})
    rows.sort(key=lambda x: (x["created"] or "9999", x["title"].lower()))
    counts: dict[str, int] = {}
    for x in rows:
        counts[x["state"]] = counts.get(x["state"], 0) + 1
    counts["accepted"] = sum(1 for x in rows if x["accepted"])
    counts["others"] = sum(1 for x in rows if not x["mine"])
    return {"today": today.isoformat(), "week_start": week_start(today).isoformat(),
            "next_week": (week_start(today) + timedelta(days=7)).isoformat(),
            "scope": scope if scope in ("week", "14d", "all") else "week", "items": rows, "counts": counts}


def _open_count(b: dict[str, Any]) -> tuple[int, int]:
    """Unplanned and the user's: overdue, parked, meeting items to decide. And the oldest one's age in days."""
    open_ = [x for x in b["items"] if x["mine"] and x["state"] in ("overdue", "parked", "to_decide")]
    return len(open_), max((x["age_days"] for x in open_), default=0)


def burn(m: DeviceStateManager, meetings: MeetingService | None, days: int = 14,
         now: datetime | None = None) -> dict[str, Any]:
    tz = m.tz
    today = today_of(m, now)
    days = max(7, min(days, 90))
    start = today - timedelta(days=days - 1)
    added: dict[str, int] = {}
    finished: dict[str, int] = {}

    def bump(box: dict[str, int], d: date | None) -> None:
        if d is not None and start <= d <= today:
            box[d.isoformat()] = box.get(d.isoformat(), 0) + 1

    for t in m.tasks.db.query("SELECT created_at, completed_at, status, source FROM tasks WHERE rrule_days IS NULL"):
        if t["source"] != "meeting":  # a meeting's item is counted once, when the meeting brought it in (below)
            bump(added, _day(t["created_at"], tz))
        if t["status"] == "COMPLETED":
            bump(finished, _day(t["completed_at"], tz))
    for r in m.tasks.db.query("SELECT created_at, done, done_at, if_then_cue FROM reminders"):
        if not str(r["if_then_cue"] or "").startswith("From meeting"):
            bump(added, _day(r["created_at"], tz))
        if r["done"]:
            bump(finished, _day(r["done_at"], tz))
    for p in m.tasks.db.query("SELECT created_at, source_text FROM parked_tasks"):
        if not str(p["source_text"] or "").startswith("From meeting"):
            bump(added, _day(p["created_at"], tz))
    if meetings is not None:
        try:
            for a in meetings.action_items():
                if a.get("mine") or not a.get("owner"):
                    bump(added, _day(a.get("started_at"), tz))
        except Exception:
            pass
    series = [{"date": (d := (start + timedelta(days=i)).isoformat()), "added": added.get(d, 0),
               "finished": finished.get(d, 0)} for i in range(days)]
    monday = week_start(today).isoformat()
    week = [s for s in series if s["date"] >= monday]
    open_n, oldest = _open_count(backlog(m, meetings, "all", now))
    return {"days": series, "week": {"added": sum(s["added"] for s in week), "finished": sum(s["finished"] for s in week)},
            "open": open_n, "oldest_days": oldest}


def schedule(m: DeviceStateManager, meetings: MeetingService | None, key: str, day: date,
             hhmm: str | None = None) -> dict[str, Any]:
    """Put one backlog row on `day` (and at `hhmm`). Returns what it is now: {type, id}. Raises KeyError."""
    kind, _, rid = key.partition(":")
    if kind == "task":
        if not m.move_task(rid, day.isoformat()):
            raise KeyError(key)
        if hhmm is not None:
            m.tasks.update_task(rid, start_hhmm=hhmm)
            m.changed()
        return {"type": "task", "id": rid}
    if kind == "reminder":
        with m.lock:
            r = next((x for x in m.tasks.reminders(include_done=True) if x["id"] == rid), None)
            if r is None:
                raise KeyError(key)
            local = _local(r["due_utc"], m.tz) or datetime.now(m.tz)
            hh, mm = (int(x) for x in (hhmm or local.strftime("%H:%M")).split(":"))
            new = datetime.combine(day, datetime.min.time(), tzinfo=m.tz).replace(hour=hh, minute=mm)
            m.tasks.update_reminder(rid, due_utc=new.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
            m.changed()
        return {"type": "reminder", "id": rid}
    if kind == "parked":
        with m.lock:
            p = m.tasks.get_parked(rid)
            if p is None or p["status"] != "PARKED":
                raise KeyError(key)
            tid = p.get("task_id")
            if tid and m.tasks.get_task(tid) is not None:  # a parked task keeps its steps
                m.tasks.update_task(tid, status="SCHEDULED", target_date=day.isoformat(),
                                    **({"start_hhmm": hhmm} if hhmm is not None else {}))
            else:
                from ..planner.step_templates import steps_for

                title = (p["title"] or "").strip()[:120] or "Parked note"
                tid = m.tasks.create_task(title, steps_for(p.get("source_text") or title), day.isoformat(), m.tz.key,
                                          start_hhmm=hhmm or None, source="manual")
            m.tasks.set_parked_status(rid, "PROMOTED")
            m.changed()
        if meetings is not None:
            meetings.reopen_orphans(moved={rid: ("task", str(tid))})
        return {"type": "task", "id": str(tid)}
    if kind == "action":
        if meetings is None:
            raise KeyError(key)
        mid, _, idx = rid.rpartition(":")
        made = meetings.convert_actions(mid, [{"index": int(idx), "as": "task", "date": day.isoformat(),
                                               **({"time": hhmm} if hhmm else {})}])
        if not made:
            raise KeyError(key)
        return {"type": "task", "id": made[0]["id"]}
    raise KeyError(key)
