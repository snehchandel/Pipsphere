"""Tasks, micro-steps, parked tangents and reminders (transactional CRUD)."""
from __future__ import annotations

from typing import Any

from .db import Database, new_id, utcnow


def _row(r: Any) -> dict[str, Any]:
    return dict(r) if r is not None else {}


class TaskRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---- tasks -------------------------------------------------------------------------
    def create_task(self, title: str, steps: list[dict[str, Any]], target_date: str, tz: str,
                    status: str = "SCHEDULED", if_then_cue: str | None = None, priority: int = 0,
                    start_hhmm: str | None = None, short_title: str | None = None, source: str | None = None,
                    source_ref: str | None = None, folder_id: str | None = None) -> str:
        """source: where it came from (manual, voice, meeting, note, reminder); source_ref: the meeting or note."""
        tid = new_id("task")
        now = utcnow()
        with self.db.tx() as c:
            c.execute("INSERT INTO tasks(id,title,status,target_date,timezone,if_then_cue,priority,created_at,updated_at,short_title,"
                      "start_hhmm,source,source_ref,folder_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (tid, title, status, target_date, tz, if_then_cue, priority, now, now, short_title or None,
                       start_hhmm or None, source, source_ref, folder_id or None))
            for i, s in enumerate(steps):
                dur = int(s["duration_min"])
                c.execute("INSERT INTO steps(id,task_id,position,title,duration_min,is_starter,remaining_sec,status,"
                          "activity) VALUES (?,?,?,?,?,?,?,?,?)",
                          (new_id("step"), tid, i, s["title"], dur, int(bool(s.get("is_starter"))), dur * 60,
                           "PENDING", s.get("activity") or None))
        return tid

    def replace_open_steps(self, tid: str, steps: list[dict[str, Any]]) -> bool:
        """Swap a not-yet-started task's steps for better ones (Kimi refining placeholder steps)."""
        with self.db.tx() as c:
            done = c.execute("SELECT COUNT(*) FROM steps WHERE task_id=? AND status='COMPLETED'", (tid,)).fetchone()[0]
            if done:
                return False
            c.execute("DELETE FROM steps WHERE task_id=?", (tid,))
            for i, s in enumerate(steps):
                dur = int(s["duration_min"])
                c.execute("INSERT INTO steps(id,task_id,position,title,duration_min,is_starter,remaining_sec,status,"
                          "activity) VALUES (?,?,?,?,?,?,?,?,?)",
                          (new_id("step"), tid, i, s["title"], dur, int(bool(s.get("is_starter"))), dur * 60,
                           "PENDING", s.get("activity") or None))
            c.execute("UPDATE tasks SET updated_at=? WHERE id=?", (utcnow(), tid))
        return True

    def replace_unfinished_steps(self, tid: str, steps: list[dict[str, Any]]) -> bool:
        """Break a task into smaller steps on request: the finished steps stay, the open ones are replaced."""
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM tasks WHERE id=?", (tid,)).fetchone() is None:
                return False
            c.execute("DELETE FROM steps WHERE task_id=? AND status != 'COMPLETED'", (tid,))
            start = c.execute("SELECT IFNULL(MAX(position), -1) + 1 FROM steps WHERE task_id=?", (tid,)).fetchone()[0]
            for i, s in enumerate(steps):
                dur = int(s["duration_min"])
                c.execute("INSERT INTO steps(id,task_id,position,title,duration_min,is_starter,remaining_sec,status,"
                          "activity) VALUES (?,?,?,?,?,?,?,?,?)",
                          (new_id("step"), tid, start + i, s["title"], dur, int(bool(s.get("is_starter"))), dur * 60,
                           "PENDING", s.get("activity") or None))
            c.execute("UPDATE tasks SET revision=revision+1, updated_at=? WHERE id=?", (utcnow(), tid))
        return True

    def get_task(self, tid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM tasks WHERE id=?", (tid,))
        if r is None:
            return None
        t = _row(r)
        t["steps"] = self.steps(tid)
        self._attach_done([t])
        return t

    def list_tasks(self, date_from: str | None = None, date_to: str | None = None,
                   include_done: bool = True, overdue: bool = False) -> list[dict[str, Any]]:
        """Tasks that are not archived. `date_from` drops earlier days, except repeating tasks and, with
        `overdue`, one-off tasks left open on an earlier day (the app lists those as Overdue)."""
        sql, args = "SELECT * FROM tasks WHERE status != 'ARCHIVED'", []
        if not include_done:
            sql += " AND status != 'COMPLETED'"
        if date_from:
            keep = " OR status != 'COMPLETED'" if overdue else ""
            sql += f" AND (target_date >= ? OR IFNULL(rrule_days, '') != ''{keep})"
            args.append(date_from)
        if date_to:
            sql += " AND (target_date <= ? OR IFNULL(rrule_days, '') != '')"
            args.append(date_to)
        sql += " ORDER BY target_date, priority DESC, created_at"
        out = []
        for r in self.db.query(sql, tuple(args)):
            t = _row(r)
            t["steps"] = self.steps(t["id"])
            out.append(t)
        self._attach_done(out)
        return out

    def update_task(self, tid: str, **fields: Any) -> bool:
        allowed = {"title", "status", "target_date", "if_then_cue", "priority", "start_hhmm", "block_min",
                   "note", "rrule_days", "board", "folder_id", "source", "source_ref"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        for k in ("board", "folder_id"):
            if sets.get(k) == "":
                sets[k] = None  # "" clears it
        if sets.get("note") == "":
            sets["note"] = None
        if sets.get("rrule_days") == "":
            sets["rrule_days"] = None
        if sets.get("start_hhmm") == "":
            sets["start_hhmm"] = None  # "" clears the time (task becomes "anytime")
        if sets.get("block_min") == 0:
            sets["block_min"] = None  # 0 = back to the length of the open steps
        if not sets:
            return self.db.one("SELECT 1 FROM tasks WHERE id=?", (tid,)) is not None
        if "status" in sets:  # when it was finished (Plan's added-vs-finished chart); reopening clears it
            sets["completed_at"] = utcnow() if sets["status"] == "COMPLETED" else None
        cols = ", ".join(f"{k}=?" for k in sets)
        with self.db.tx() as c:
            cur = c.execute(f"UPDATE tasks SET {cols}, revision=revision+1, updated_at=? WHERE id=?",
                            (*sets.values(), utcnow(), tid))
            return cur.rowcount == 1

    def _attach_done(self, tasks: list[dict[str, Any]]) -> None:
        ids = [t["id"] for t in tasks if t.get("rrule_days")]
        found: dict[str, list[str]] = {}
        if ids:
            marks = ",".join("?" * len(ids))
            for r in self.db.query(
                    f"SELECT task_id, occur_date FROM task_occurrences WHERE done=1 AND task_id IN ({marks})", tuple(ids)):
                found.setdefault(r["task_id"], []).append(r["occur_date"])
        for t in tasks:
            t["done_dates"] = found.get(t["id"], [])

    def mark_occurrence(self, tid: str, day: str, done: bool) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO task_occurrences(task_id, occur_date, done) VALUES (?,?,?) "
                      "ON CONFLICT(task_id, occur_date) DO UPDATE SET done=excluded.done",
                      (tid, day, int(done)))

    def reset_steps(self, tid: str) -> None:
        """A recurring task finished today's pass: steps are open again for the next day."""
        with self.db.tx() as c:
            c.execute("UPDATE steps SET status='PENDING', remaining_sec=duration_min*60, completed_at=NULL WHERE task_id=?",
                      (tid,))
            c.execute("UPDATE tasks SET status='SCHEDULED', updated_at=? WHERE id=?", (utcnow(), tid))

    def delete_task(self, tid: str) -> bool:
        with self.db.tx() as c:
            return c.execute("DELETE FROM tasks WHERE id=?", (tid,)).rowcount == 1

    def set_active(self, tid: str) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE tasks SET status='SCHEDULED', updated_at=? WHERE status='ACTIVE' AND id != ?",
                      (utcnow(), tid))
            c.execute("UPDATE tasks SET status='ACTIVE', updated_at=? WHERE id=?", (utcnow(), tid))

    # ---- steps ---------------------------------------------------------------------------
    def steps(self, tid: str) -> list[dict[str, Any]]:
        return [_row(r) for r in self.db.query("SELECT * FROM steps WHERE task_id=? ORDER BY position", (tid,))]

    def get_step(self, sid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM steps WHERE id=?", (sid,))
        return _row(r) if r else None

    def set_step_status(self, sid: str, status: str, remaining_sec: int | None = None) -> None:
        with self.db.tx() as c:
            if remaining_sec is None:
                c.execute("UPDATE steps SET status=?, completed_at=? WHERE id=?",
                          (status, utcnow() if status == "COMPLETED" else None, sid))
            else:
                c.execute("UPDATE steps SET status=?, remaining_sec=?, completed_at=? WHERE id=?",
                          (status, remaining_sec, utcnow() if status == "COMPLETED" else None, sid))

    def set_step_minutes(self, sid: str, minutes: int, remaining_sec: int) -> None:
        """A new length chosen by the user: no longer a 2-minute starter unless it still is 2 minutes or less."""
        with self.db.tx() as c:
            c.execute("UPDATE steps SET duration_min=?, remaining_sec=?, is_starter=CASE WHEN ? <= 2 THEN is_starter "
                      "ELSE 0 END WHERE id=?", (minutes, max(0, remaining_sec), minutes, sid))

    def set_step_remaining(self, sid: str, remaining_sec: int) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE steps SET remaining_sec=? WHERE id=?", (max(0, remaining_sec), sid))

    def split_step(self, sid: str, current_sec: int, next_sec: int) -> str:
        """Rescue: shrink current step, insert the remainder right after it. Nothing is deleted."""
        s = self.get_step(sid)
        if s is None:
            raise KeyError(sid)
        base = s["title"].removesuffix(" (first half)")
        new_sid = new_id("step")
        with self.db.tx() as c:
            c.execute("UPDATE steps SET position=position+1 WHERE task_id=? AND position>?", (s["task_id"], s["position"]))
            c.execute("UPDATE steps SET title=?, remaining_sec=?, duration_min=? WHERE id=?",
                      (f"{base} (first half)", current_sec, max(1, min(60, -(-current_sec // 60))), sid))
            c.execute("INSERT INTO steps(id,task_id,position,title,duration_min,is_starter,remaining_sec,status,activity)"
                      " VALUES (?,?,?,?,?,0,?,'PENDING',?)",
                      (new_sid, s["task_id"], s["position"] + 1, f"{base} (second half)",
                       max(1, min(60, -(-next_sec // 60))), next_sec, s.get("activity")))
        return new_sid

    def add_step(self, tid: str, title: str, minutes: int) -> str:
        """A step the user adds by hand, after the others."""
        sid = new_id("step")
        with self.db.tx() as c:
            pos = c.execute("SELECT IFNULL(MAX(position), -1) + 1 FROM steps WHERE task_id=?", (tid,)).fetchone()[0]
            c.execute("INSERT INTO steps(id,task_id,position,title,duration_min,is_starter,remaining_sec,status) "
                      "VALUES (?,?,?,?,?,0,?,'PENDING')", (sid, tid, pos, title, minutes, minutes * 60))
            c.execute("UPDATE tasks SET revision=revision+1, updated_at=? WHERE id=?", (utcnow(), tid))
        return sid

    def rename_step(self, sid: str, title: str) -> bool:
        with self.db.tx() as c:
            return c.execute("UPDATE steps SET title=? WHERE id=?", (title, sid)).rowcount == 1

    def delete_step(self, sid: str) -> bool:
        """Remove one step; the others close the gap in their order."""
        s = self.get_step(sid)
        if s is None:
            return False
        with self.db.tx() as c:
            c.execute("DELETE FROM steps WHERE id=?", (sid,))
            c.execute("UPDATE steps SET position=position-1 WHERE task_id=? AND position>?", (s["task_id"], s["position"]))
            c.execute("UPDATE tasks SET revision=revision+1, updated_at=? WHERE id=?", (utcnow(), s["task_id"]))
        return True

    def reorder_steps(self, tid: str, ordered_ids: list[str]) -> None:
        current = {s["id"] for s in self.steps(tid)}
        if set(ordered_ids) != current:
            raise ValueError("reorder must contain exactly the task's steps")
        with self.db.tx() as c:
            for i, sid in enumerate(ordered_ids):
                c.execute("UPDATE steps SET position=? WHERE id=?", (i, sid))

    # ---- parked tangents ------------------------------------------------------------------
    def park(self, title: str, source_text: str | None, target_date: str | None = None,
             task_id: str | None = None) -> str:
        pid = new_id("park")
        with self.db.tx() as c:
            c.execute("INSERT INTO parked_tasks(id,title,source_text,target_date,status,created_at,task_id)"
                      " VALUES (?,?,?,?,'PARKED',?,?)", (pid, title, source_text, target_date, utcnow(), task_id))
        return pid

    def parked(self) -> list[dict[str, Any]]:
        return [_row(r) for r in self.db.query(
            "SELECT * FROM parked_tasks WHERE status='PARKED' ORDER BY created_at")]

    def set_parked_status(self, pid: str, status: str) -> bool:
        with self.db.tx() as c:
            return c.execute("UPDATE parked_tasks SET status=? WHERE id=?", (status, pid)).rowcount == 1

    def get_parked(self, pid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM parked_tasks WHERE id=?", (pid,))
        return _row(r) if r else None

    # ---- reminders --------------------------------------------------------------------------
    def add_reminder(self, title: str, due_utc: str, tz: str, cue: str | None = None) -> str:
        rid = new_id("rem")
        with self.db.tx() as c:
            c.execute("INSERT INTO reminders(id,title,due_utc,timezone,if_then_cue,created_at) VALUES (?,?,?,?,?,?)",
                      (rid, title, due_utc, tz, cue, utcnow()))
        return rid

    def reminders(self, include_done: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM reminders" + ("" if include_done else " WHERE done=0") + " ORDER BY due_utc"
        return [_row(r) for r in self.db.query(sql)]

    def update_reminder(self, rid: str, **fields: Any) -> bool:
        allowed = {"title", "due_utc", "done", "if_then_cue", "folder_id", "note"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        for k in ("folder_id", "note"):
            if sets.get(k) == "":
                sets[k] = None  # "" clears it
        if not sets:
            return False
        if "done" in sets:
            sets["done_at"] = utcnow() if sets["done"] else None
        with self.db.tx() as c:
            return c.execute(f"UPDATE reminders SET {', '.join(f'{k}=?' for k in sets)} WHERE id=?",
                             (*sets.values(), rid)).rowcount == 1

    def delete_reminder(self, rid: str) -> bool:
        with self.db.tx() as c:
            return c.execute("DELETE FROM reminders WHERE id=?", (rid,)).rowcount == 1
