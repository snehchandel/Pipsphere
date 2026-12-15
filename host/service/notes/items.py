"""Items made from inside a note: tasks, their subtasks (steps of the task above), reminders and events.

A note's item block (notes/markdown.py) holds the item's id; this module makes the item, reads what it looks like
now (title, day, time, done, steps done) and changes it when the user edits the block. The item is a real PIP
item: Today, the calendar, PIP itself and the phone calendar all see it. Deleting the block never deletes the item.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from ..calendar.events import EventStore
from ..tags import TagRepo

KINDS = ("task", "subtask", "reminder", "event")


def _local_due(due_utc: str, tz: Any) -> tuple[str, str]:
    d = datetime.strptime(due_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(tz)
    return d.date().isoformat(), d.strftime("%H:%M")


def _due_utc(day: str, hhmm: str, tz: Any) -> str:
    local = datetime.strptime(f"{day}T{hhmm or '09:00'}", "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
    return local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class NoteItems:
    def __init__(self, s: Any) -> None:
        self.s = s
        self.m = s.manager
        self.events = EventStore(s.db)

    # ---- make ------------------------------------------------------------------------------------------------
    def create(self, nid: str, kind: str, title: str, day: str | None = None, hhmm: str = "",
               minutes: int | None = None, parent: str | None = None) -> dict[str, Any]:
        """Make the item a block stands for. A subtask needs `parent`, the task it is a step of."""
        title = " ".join(title.split())[:120] or {"event": "Event", "reminder": "Reminder"}.get(kind, "Task")
        note = self.s.notes.get(nid) or {}
        day = day or datetime.now(self.m.tz).date().isoformat()
        if kind == "subtask":
            if not parent or self.m.tasks.get_task(parent) is None:
                raise LookupError("the task above is gone")
            r = self.m.add_step(parent, title, max(1, min(480, minutes or 10)))
            if r is None:
                raise LookupError("the task above is gone")
            step = next((x for x in reversed((self.m.tasks.get_task(parent) or {}).get("steps", []))
                         if x["title"] == title), None)
            self.m.changed()
            if step is None:
                raise LookupError("the step was not made")
            return self.describe("subtask", step["id"])
        if kind == "task":
            tid = self.m.tasks.create_task(title, [{"title": title, "duration_min": 25}], day, self.m.tz.key,
                                           start_hhmm=hhmm or None, source="note", source_ref=nid,
                                           folder_id=note.get("folder_id"))
            if minutes:
                self.m.tasks.update_task(tid, block_min=minutes)
            self.s.library.link("task", tid, "note", nid)
            tags = [t["name"] for t in TagRepo(self.s.db).for_items("note", [nid]).get(nid, [])]
            if tags:
                TagRepo(self.s.db).set_item("task", tid, tags)
            self.m.changed()
            return self.describe("task", tid)
        if kind == "reminder":
            rid = self.m.tasks.add_reminder(title, _due_utc(day, hhmm, self.m.tz), self.m.tz.key)
            if note.get("folder_id"):
                self.m.tasks.update_reminder(rid, folder_id=note["folder_id"])
            self.s.library.link("reminder", rid, "note", nid)
            self.m.changed()
            return self.describe("reminder", rid)
        if kind == "event":
            e = self.events.create(title, day, hhmm, minutes or 60, source="note", source_ref=nid)
            self.m.changed()
            return self.describe("event", e["id"])
        raise ValueError("unknown kind")

    # ---- read ------------------------------------------------------------------------------------------------
    def describe(self, kind: str, iid: str) -> dict[str, Any]:
        """What the block shows: {kind, id, title, date, hhmm, minutes, done, ...}; {gone: true} when deleted."""
        out: dict[str, Any] = {"kind": kind, "id": iid}
        if kind == "task":
            t = self.m.tasks.get_task(iid)
            if t is None:
                return {**out, "gone": True}
            steps = t.get("steps") or []
            folder = next((f["name"] for f in self.s.notes.folders() if f["id"] == t.get("folder_id")), None)
            return {**out, "title": t["title"], "date": t.get("target_date") or "", "hhmm": t.get("start_hhmm") or "",
                    "minutes": int(t.get("block_min") or 0), "done": t["status"] == "COMPLETED",
                    "priority": int(t.get("priority") or 0), "folder": folder, "recurring": bool(t.get("rrule_days")),
                    "steps": [{"id": x["id"], "title": x["title"], "done": x["status"] == "COMPLETED"} for x in steps]}
        if kind == "subtask":
            st = self.m.tasks.get_step(iid)
            if st is None:
                return {**out, "gone": True}
            return {**out, "title": st["title"], "done": st["status"] == "COMPLETED", "task_id": st["task_id"],
                    "minutes": int(st.get("duration_min") or 0)}
        if kind == "reminder":
            r = next((x for x in self.m.tasks.reminders(include_done=True) if x["id"] == iid), None)
            if r is None:
                return {**out, "gone": True}
            d, hhmm = _local_due(r["due_utc"], self.m.tz)
            return {**out, "title": r["title"], "date": d, "hhmm": hhmm, "done": bool(r["done"])}
        if kind == "event":
            e = self.events.get(iid)
            if e is None:
                return {**out, "gone": True}
            return {**out, "title": e["title"], "date": e["date"], "hhmm": e["hhmm"], "minutes": e["duration_min"],
                    "location": e.get("location") or "", "done": False}
        raise ValueError("unknown kind")

    # ---- change ----------------------------------------------------------------------------------------------
    def update(self, kind: str, iid: str, title: str | None = None, day: str | None = None, hhmm: str | None = None,
               minutes: int | None = None, done: bool | None = None) -> dict[str, Any]:
        if self.describe(kind, iid).get("gone"):
            raise LookupError(f"that {kind} is gone")
        title = " ".join(title.split())[:120] if title is not None else None
        if day is not None:
            date.fromisoformat(day)  # ValueError on a bad date
        if kind == "task":
            status = None if done is None else ("COMPLETED" if done else "SCHEDULED")
            prev = self.m.tasks.get_task(iid) or {}
            self.m.tasks.update_task(iid, title=title or None, target_date=day, start_hhmm=hhmm, block_min=minutes,
                                     status=status)
            if done is False and prev.get("status") == "COMPLETED":
                self.m.tasks.reset_steps(iid)
        elif kind == "subtask":
            st = self.m.tasks.get_step(iid) or {}
            if title:
                self.m.tasks.rename_step(iid, title)
            if minutes and st.get("status") != "COMPLETED":
                self.m.set_step_minutes(iid, minutes)
            if done is True and st.get("status") != "COMPLETED":
                self.m.complete_step(iid)
            elif done is False and st.get("status") == "COMPLETED":
                self.m.tasks.set_step_status(iid, "PENDING", int(st.get("duration_min") or 10) * 60)
                task = self.m.tasks.get_task(st["task_id"]) or {}
                if task.get("status") == "COMPLETED":
                    self.m.tasks.update_task(st["task_id"], status="SCHEDULED")
        elif kind == "reminder":
            r = self.describe("reminder", iid)
            due = _due_utc(day or r["date"], hhmm if hhmm is not None else r["hhmm"], self.m.tz) \
                if day is not None or hhmm is not None else None
            self.m.tasks.update_reminder(iid, title=title or None, due_utc=due,
                                         done=None if done is None else int(done))
        elif kind == "event":
            self.events.update(iid, title=title or None, date=day, hhmm=hhmm, duration_min=minutes)
        self.m.changed()
        return self.describe(kind, iid)
