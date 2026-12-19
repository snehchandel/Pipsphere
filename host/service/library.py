"""Folders that hold notes, tasks, reminders and meetings, links between items (a task and a note), and what is related to a
task: the meeting it came from, the notes linked to it and the notes and tasks that share its tags. No AI here."""
from __future__ import annotations

from typing import Any

from .storage.db import Database, utcnow

KINDS = ("task", "note", "reminder", "meeting")
FOLDER_COLORS = ("none", "red", "green", "blue", "rose", "sun", "ink")


class Library:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---- folders (the note folders, shared) ----------------------------------------------------------------------
    def folders(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM note_folders ORDER BY name COLLATE NOCASE")
        counts: dict[str, dict[str, int]] = {}
        for kind, sql in (("notes", "SELECT folder_id, COUNT(*) n FROM notes GROUP BY folder_id"),
                          ("tasks", "SELECT folder_id, COUNT(*) n FROM tasks WHERE status NOT IN ('ARCHIVED','COMPLETED') "
                                    "GROUP BY folder_id"),
                          ("reminders", "SELECT folder_id, COUNT(*) n FROM reminders WHERE done=0 GROUP BY folder_id"),
                          ("meetings", "SELECT folder_id, COUNT(*) n FROM meetings WHERE COALESCE(archived,0)=0 "
                                       "GROUP BY folder_id")):
            for r in self.db.query(sql):
                if r["folder_id"]:
                    counts.setdefault(r["folder_id"], {})[kind] = r["n"]
        return [{**dict(r), "counts": {"notes": 0, "tasks": 0, "reminders": 0, "meetings": 0,
                                       **counts.get(r["id"], {})}} for r in rows]

    def folder(self, fid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM note_folders WHERE id=?", (fid,))
        return dict(r) if r else None

    def rename_folder(self, fid: str, name: str) -> bool:
        with self.db.tx() as c:
            return c.execute("UPDATE note_folders SET name=? WHERE id=?", (name.strip()[:48], fid)).rowcount == 1

    def set_folder_color(self, fid: str, color: str) -> bool:
        """The folder's colour in the Notes sidebar (FOLDER_COLORS; "none" = plain)."""
        if color not in FOLDER_COLORS:
            raise ValueError(f"unknown colour '{color}'")
        with self.db.tx() as c:
            return c.execute("UPDATE note_folders SET color=? WHERE id=?",
                             (None if color == "none" else color, fid)).rowcount == 1

    def delete_folder(self, fid: str) -> bool:
        """The folder goes; what was in it stays, in no folder."""
        with self.db.tx() as c:
            for table in ("notes", "tasks", "reminders", "meetings"):
                c.execute(f"UPDATE {table} SET folder_id=NULL WHERE folder_id=?", (fid,))
            return c.execute("DELETE FROM note_folders WHERE id=?", (fid,)).rowcount == 1

    def folder_reminders(self, fid: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query("SELECT * FROM reminders WHERE folder_id=? ORDER BY done, due_utc", (fid,))]

    def folder_meetings(self, fid: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query("SELECT id, title, started_at, duration_s, status FROM meetings WHERE "
                                               "folder_id=? AND COALESCE(archived,0)=0 ORDER BY started_at DESC", (fid,))]

    # ---- links ---------------------------------------------------------------------------------------------------
    @staticmethod
    def _pair(a: tuple[str, str], b: tuple[str, str]) -> tuple[str, str, str, str]:
        x, y = sorted([a, b])
        return (*x, *y)

    def link(self, a_kind: str, a_id: str, b_kind: str, b_id: str) -> None:
        if (a_kind, a_id) == (b_kind, b_id):
            return
        with self.db.tx() as c:
            c.execute("INSERT OR IGNORE INTO item_links(a_kind,a_id,b_kind,b_id,created_at) VALUES (?,?,?,?,?)",
                      (*self._pair((a_kind, a_id), (b_kind, b_id)), utcnow()))

    def unlink(self, a_kind: str, a_id: str, b_kind: str, b_id: str) -> bool:
        with self.db.tx() as c:
            return c.execute("DELETE FROM item_links WHERE a_kind=? AND a_id=? AND b_kind=? AND b_id=?",
                             self._pair((a_kind, a_id), (b_kind, b_id))).rowcount == 1

    def linked(self, kind: str, item_id: str) -> list[tuple[str, str]]:
        rows = self.db.query("SELECT b_kind k, b_id i FROM item_links WHERE a_kind=? AND a_id=? "
                             "UNION SELECT a_kind k, a_id i FROM item_links WHERE b_kind=? AND b_id=?",
                             (kind, item_id, kind, item_id))
        return [(r["k"], r["i"]) for r in rows]

    def forget(self, kind: str, item_id: str) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM item_links WHERE (a_kind=? AND a_id=?) OR (b_kind=? AND b_id=?)",
                      (kind, item_id, kind, item_id))

    # ---- what is related to a task -------------------------------------------------------------------------------
    def related(self, task: dict[str, Any], tag_ids: list[str], limit: int = 8) -> dict[str, Any]:
        """Linked notes, then notes and open tasks sharing a tag (most shared tags first), and the source meeting."""
        tid = task["id"]
        linked_notes = [i for k, i in self.linked("task", tid) if k == "note"]
        notes: list[dict[str, Any]] = []
        for nid in linked_notes:
            r = self.db.one("SELECT id, title, updated_at FROM notes WHERE id=?", (nid,))
            if r:
                notes.append({**dict(r), "linked": True})
        shared_notes: list[dict[str, Any]] = []
        shared_tasks: list[dict[str, Any]] = []
        if tag_ids:
            marks = ",".join("?" * len(tag_ids))
            for r in self.db.query(
                    f"SELECT n.id, n.title, n.updated_at, COUNT(*) shared FROM item_tags it JOIN notes n ON n.id = it.item_id "
                    f"WHERE it.item_kind='note' AND it.tag_id IN ({marks}) GROUP BY n.id ORDER BY shared DESC, n.updated_at DESC",
                    tuple(tag_ids)):
                if r["id"] not in linked_notes:
                    shared_notes.append({**dict(r), "linked": False})
            for r in self.db.query(
                    f"SELECT t.id, t.title, t.target_date, t.status, COUNT(*) shared FROM item_tags it "
                    f"JOIN tasks t ON t.id = it.item_id WHERE it.item_kind='task' AND it.tag_id IN ({marks}) "
                    f"AND t.id != ? AND t.status NOT IN ('ARCHIVED') GROUP BY t.id ORDER BY shared DESC, t.target_date",
                    (*tag_ids, tid)):
                shared_tasks.append(dict(r))
        meeting = None
        if task.get("source") == "meeting" and task.get("source_ref"):
            r = self.db.one("SELECT id, title, started_at FROM meetings WHERE id=?", (task["source_ref"],))
            meeting = dict(r) if r else None
        return {"meeting": meeting, "notes": (notes + shared_notes)[:limit], "tasks": shared_tasks[:limit]}
