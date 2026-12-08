"""Tags on tasks, reminders, notes and imported events. Colour is a brand role, not a hex."""
from __future__ import annotations

import re
from typing import Any

from .storage.db import Database, new_id, utcnow

COLORS = ("neutral", "task", "event", "reminder", "alarm")
_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    ("health", "task", ("run", "pushup", "gym", "doctor", "sleep", "walk", "stretch", "meds")),
    ("work", "event", ("meeting", "email", "review", "report", "invoice", "standup", "client")),
    ("ideas", "reminder", ("idea", "brainstorm", "maybe", "someday")),
]


def suggest(title: str, vocabulary: list[str] | None = None) -> list[tuple[str, str]]:
    """(name, color) guesses. Earliest keyword wins. The user's vocabulary words are their own tags."""
    text = title.lower()
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for name, color, words in _RULES:
        if any(re.search(rf"\b{re.escape(w)}s?\b", text) for w in words):
            out.append((name, color))
            seen.add(name)
    for word in vocabulary or []:
        w = word.strip()
        if len(w) >= 3 and w.lower() not in seen and re.search(rf"\b{re.escape(w)}\b", title, re.I):
            out.append((w, "neutral"))
            seen.add(w.lower())
    return out[:4]


class TagRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    def ensure(self, name: str, color: str = "neutral") -> dict[str, Any]:
        name = name.strip()[:32]
        if not name:
            raise ValueError("tag needs a name")
        color = color if color in COLORS else "neutral"
        row = self.db.one("SELECT * FROM tags WHERE name = ? COLLATE NOCASE", (name,))
        if row:
            return dict(row)
        tid = new_id("tag")
        with self.db.tx() as c:
            c.execute("INSERT INTO tags(id, name, color, created_at) VALUES (?,?,?,?)", (tid, name, color, utcnow()))
        return {"id": tid, "name": name, "color": color, "created_at": utcnow()}

    def list(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query("SELECT * FROM tags ORDER BY name COLLATE NOCASE")]

    def rename(self, tid: str, name: str | None = None, color: str | None = None) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM tags WHERE id=?", (tid,))
        if row is None:
            return None
        name = (name or row["name"]).strip()[:32]
        color = color if color in COLORS else row["color"]
        with self.db.tx() as c:
            c.execute("UPDATE tags SET name=?, color=? WHERE id=?", (name, color, tid))
        return {"id": tid, "name": name, "color": color}

    def set_item(self, kind: str, item_id: str, names: list[str]) -> list[dict[str, Any]]:
        cleaned = []
        seen: set[str] = set()
        for n in names:
            key = n.strip().lower()
            if key and key not in seen:
                seen.add(key)
                cleaned.append(n.strip()[:32])
        with self.db.tx() as c:
            c.execute("DELETE FROM item_tags WHERE item_kind=? AND item_id=?", (kind, item_id))
        tags = [self.ensure(n) for n in cleaned[:8]]
        with self.db.tx() as c:
            for t in tags:
                c.execute("INSERT OR IGNORE INTO item_tags(item_kind, item_id, tag_id) VALUES (?,?,?)",
                          (kind, item_id, t["id"]))
        return tags

    def for_items(self, kind: str, ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        rows = self.db.query(
            f"SELECT it.item_id, t.id, t.name, t.color FROM item_tags it JOIN tags t ON t.id = it.tag_id "
            f"WHERE it.item_kind=? AND it.item_id IN ({marks}) ORDER BY t.name", (kind, *ids))
        out: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            out.setdefault(r["item_id"], []).append({"id": r["id"], "name": r["name"], "color": r["color"]})
        return out

    def apply_suggestions(self, kind: str, item_id: str, title: str, vocabulary: list[str] | None = None) -> None:
        existing = self.for_items(kind, [item_id]).get(item_id) or []
        if existing:
            return
        guessed = suggest(title, vocabulary)
        if guessed:
            self.set_item(kind, item_id, [n for n, _ in guessed])
            for name, color in guessed:
                row = self.db.one("SELECT id, color FROM tags WHERE name=? COLLATE NOCASE", (name,))
                if row and row["color"] == "neutral" and color != "neutral":
                    with self.db.tx() as c:
                        c.execute("UPDATE tags SET color=? WHERE id=?", (color, row["id"]))
