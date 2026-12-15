"""Notes as Markdown pages (ADR-054): folders (shared with tasks and reminders), pages inside pages, [[links]] with
backlinks, @mentions of tasks and reminders, favourites, recently viewed and full-text search.

`notes.body_md` is the page. The editor sends blocks; `markdown.py` turns them into Markdown and back. The search
index (note_fts) and the link table (note_links) are rebuilt from the Markdown on every save."""
from __future__ import annotations

import json
import re
from typing import Any

from ..storage.db import Database, new_id, utcnow
from . import markdown as md

COVERS = ("none", "red", "ink", "mint", "sky", "sun")
ICONS = ("note", "star", "pin", "book", "bulb", "flag", "heart", "home", "work", "mic", "calendar", "check", "leaf",
         "music", "people", "idea")
SOURCES = ("app", "pip", "dictation", "import", "upload")  # upload: an audio file made into a note
BRIEF_COLS = ("id, title, folder_id, parent_id, icon, cover, starred, source, created_at, updated_at, viewed_at")
TITLE_MAX = 120


def _title(t: Any) -> str:
    # [[ ]] and | would break links to the page
    return re.sub(r"[\[\]|#]", "", " ".join(str(t or "").split()))[:TITLE_MAX].strip() or "Untitled"


class NoteStore:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._upgrade_legacy()

    # ---- folders -----------------------------------------------------------------------------------------------
    def folders(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.query("SELECT * FROM note_folders ORDER BY name COLLATE NOCASE")]

    def add_folder(self, name: str, parent_id: str | None = None) -> dict[str, Any]:
        fid = new_id("fld")
        name = name.strip()[:48] or "Folder"
        with self.db.tx() as c:
            c.execute("INSERT INTO note_folders(id, name, parent_id, created_at) VALUES (?,?,?,?)",
                      (fid, name, parent_id, utcnow()))
        return {"id": fid, "name": name, "parent_id": parent_id}

    # ---- lists -------------------------------------------------------------------------------------------------
    def _briefs(self, where: str = "", args: tuple[Any, ...] = (), order: str = "updated_at DESC",
                limit: int | None = None) -> list[dict[str, Any]]:
        sql = f"SELECT {BRIEF_COLS} FROM notes {where} ORDER BY {order}" + (f" LIMIT {int(limit)}" if limit else "")
        rows = [dict(r) for r in self.db.query(sql, args)]
        names = {f["id"]: f["name"] for f in self.folders()}
        for r in rows:
            r["folder"] = names.get(r.get("folder_id") or "")
            r["source"] = r.get("source") or "app"
        return rows

    def notes(self, folder_id: str | None = None) -> list[dict[str, Any]]:
        return self._briefs("WHERE folder_id=?", (folder_id,)) if folder_id else self._briefs()

    def recent(self, limit: int = 6) -> list[dict[str, Any]]:
        return self._briefs("WHERE viewed_at IS NOT NULL", order="viewed_at DESC", limit=limit)

    def viewed(self, nid: str) -> bool:
        with self.db.tx() as c:
            return c.execute("UPDATE notes SET viewed_at=? WHERE id=?", (utcnow(), nid)).rowcount == 1

    def children(self, nid: str) -> list[dict[str, Any]]:
        return self._briefs("WHERE parent_id=?", (nid,), order="title COLLATE NOCASE")

    def ancestors(self, nid: str) -> list[dict[str, Any]]:
        """The pages this one sits inside, outermost first (the breadcrumb)."""
        out: list[dict[str, Any]] = []
        seen = {nid}
        row = self.db.one("SELECT parent_id FROM notes WHERE id=?", (nid,))
        pid = row["parent_id"] if row else None
        while pid and pid not in seen and len(out) < 12:
            seen.add(pid)
            r = self.db.one("SELECT id, title, icon, parent_id FROM notes WHERE id=?", (pid,))
            if r is None:
                break
            out.insert(0, {"id": r["id"], "title": r["title"], "icon": r["icon"]})
            pid = r["parent_id"]
        return out

    # ---- one page ----------------------------------------------------------------------------------------------
    def get(self, nid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM notes WHERE id=?", (nid,))
        if r is None:
            return None
        note = {k: r[k] for k in r.keys()}
        note["folder"] = next((f["name"] for f in self.folders() if f["id"] == note.get("folder_id")), None)
        note["source"] = note.get("source") or "app"
        note["body_md"] = note.get("body_md") or ""
        note["blocks"] = md.from_markdown(note["body_md"])
        try:
            note["tag_hints"] = json.loads(note.get("tag_hints") or "[]")
        except ValueError:
            note["tag_hints"] = []
        note["children"] = self.children(nid)
        note["path"] = self.ancestors(nid)
        note["backlinks"] = self.backlinks(nid)
        return note

    def by_title(self, title: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT id, title FROM notes WHERE title=? COLLATE NOCASE ORDER BY created_at LIMIT 1",
                        (title.strip(),))
        return dict(r) if r else None

    def create(self, title: str = "Untitled", folder_id: str | None = None, icon: str = "note",
               cover: str = "none", parent_id: str | None = None, body_md: str = "", source: str = "app",
               raw_transcript: str | None = None, tag_hints: list[str] | None = None) -> dict[str, Any]:
        nid = new_id("note")
        now = utcnow()
        icon = icon if icon in ICONS else "note"
        cover = cover if cover in COVERS else "none"
        if parent_id and not self.db.one("SELECT 1 FROM notes WHERE id=?", (parent_id,)):
            parent_id = None
        if parent_id and not folder_id:  # a page inside a page lives in the same folder
            row = self.db.one("SELECT folder_id FROM notes WHERE id=?", (parent_id,))
            folder_id = row["folder_id"] if row else None
        with self.db.tx() as c:
            c.execute("INSERT INTO notes(id, title, folder_id, parent_id, icon, cover, starred, body_md, source, "
                      "raw_transcript, tag_hints, created_at, updated_at) VALUES (?,?,?,?,?,?,0,?,?,?,?,?,?)",
                      (nid, _title(title), folder_id, parent_id, icon, cover, body_md or "",
                       source if source in SOURCES else "app", raw_transcript,
                       json.dumps(tag_hints or []), now, now))
        self._reindex(nid)
        return self.get(nid) or {}

    def update(self, nid: str, **fields: Any) -> dict[str, Any] | None:
        old = self.db.one("SELECT title FROM notes WHERE id=?", (nid,))
        if old is None:
            return None
        allowed: dict[str, Any] = {}
        if fields.get("title") is not None:
            allowed["title"] = _title(fields["title"])
        if "folder_id" in fields:
            allowed["folder_id"] = fields["folder_id"] or None
        if "parent_id" in fields:
            pid = fields["parent_id"] or None
            if pid and not self.can_nest(nid, pid):
                raise ValueError("a page can't sit inside itself or one of its own pages")
            allowed["parent_id"] = pid
        if fields.get("icon") in ICONS:
            allowed["icon"] = fields["icon"]
        if fields.get("cover") in COVERS:
            allowed["cover"] = fields["cover"]
        if fields.get("starred") is not None:
            allowed["starred"] = int(bool(fields["starred"]))
        if isinstance(fields.get("blocks"), list):
            allowed["body_md"] = md.to_markdown([b for b in fields["blocks"] if isinstance(b, dict)])
        elif isinstance(fields.get("body_md"), str):
            allowed["body_md"] = fields["body_md"].replace("\r\n", "\n")[:200_000]
        if "tag_hints" in fields and isinstance(fields["tag_hints"], list):
            allowed["tag_hints"] = json.dumps([str(t)[:32] for t in fields["tag_hints"]][:8])
        if allowed:
            cols = ", ".join(f"{k}=?" for k in allowed)
            with self.db.tx() as c:
                c.execute(f"UPDATE notes SET {cols}, updated_at=? WHERE id=?", (*allowed.values(), utcnow(), nid))
        if "title" in allowed and allowed["title"].lower() != str(old["title"]).lower():
            self._rename_links(old["title"], allowed["title"])
        self._reindex(nid)
        return self.get(nid)

    def can_nest(self, nid: str, parent_id: str) -> bool:
        if parent_id == nid or not self.db.one("SELECT 1 FROM notes WHERE id=?", (parent_id,)):
            return False
        return all(a["id"] != nid for a in self.ancestors(parent_id))

    def append_block(self, nid: str, kind: str, body: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT body_md FROM notes WHERE id=?", (nid,))
        if row is None:
            return None
        blocks = md.from_markdown(row["body_md"] or "")
        blocks.append(md.block(md.LEGACY.get(kind, kind), body[:md.MAX_TEXT]))
        return self.update(nid, blocks=blocks)

    def delete(self, nid: str) -> bool:
        """The page goes; pages inside it move up a level (nothing the user wrote disappears with a parent)."""
        row = self.db.one("SELECT parent_id FROM notes WHERE id=?", (nid,))
        if row is None:
            return False
        with self.db.tx() as c:
            c.execute("UPDATE notes SET parent_id=? WHERE parent_id=?", (row["parent_id"], nid))
            c.execute("DELETE FROM note_links WHERE src_id=?", (nid,))
            c.execute("DELETE FROM note_fts WHERE note_id=?", (nid,))
            c.execute("DELETE FROM item_links WHERE (a_kind='note' AND a_id=?) OR (b_kind='note' AND b_id=?)",
                      (nid, nid))
            n = c.execute("DELETE FROM notes WHERE id=?", (nid,)).rowcount
        return n == 1

    # ---- links, backlinks, mentions ---------------------------------------------------------------------------
    def _reindex(self, nid: str) -> None:
        r = self.db.one("SELECT title, body_md FROM notes WHERE id=?", (nid,))
        if r is None:
            return
        body = r["body_md"] or ""
        with self.db.tx() as c:
            c.execute("DELETE FROM note_fts WHERE note_id=?", (nid,))
            c.execute("INSERT INTO note_fts(note_id, title, body) VALUES (?,?,?)", (nid, r["title"], md.plain_text(body)))
            c.execute("DELETE FROM note_links WHERE src_id=?", (nid,))
            for target in md.links(body):
                c.execute("INSERT OR IGNORE INTO note_links(src_id, target) VALUES (?,?)", (nid, target))
            # an @mention links the task or reminder to this page both ways (their panels list the page)
            for kind, item, _ in md.mentions(body):
                x, y = sorted([(kind, item), ("note", nid)])
                c.execute("INSERT OR IGNORE INTO item_links(a_kind,a_id,b_kind,b_id,created_at) VALUES (?,?,?,?,?)",
                          (*x, *y, utcnow()))

    def backlinks(self, nid: str) -> list[dict[str, Any]]:
        """Pages that link here with [[Title]], with the line that does."""
        r = self.db.one("SELECT title FROM notes WHERE id=?", (nid,))
        if r is None:
            return []
        rows = self.db.query(
            "SELECT n.id, n.title, n.icon, n.body_md FROM note_links l JOIN notes n ON n.id = l.src_id "
            "WHERE l.target = ? COLLATE NOCASE AND n.id != ? ORDER BY n.updated_at DESC", (r["title"], nid))
        return [{"id": x["id"], "title": x["title"], "icon": x["icon"],
                 "context": md.context_line(x["body_md"] or "", r["title"])} for x in rows]

    def _rename_links(self, old: str, new: str) -> None:
        rows = self.db.query("SELECT DISTINCT src_id FROM note_links WHERE target=? COLLATE NOCASE", (old,))
        for row in rows:
            src = self.db.one("SELECT body_md FROM notes WHERE id=?", (row["src_id"],))
            if src is None:
                continue
            body = md.rename_links(src["body_md"] or "", old, new)
            with self.db.tx() as c:
                c.execute("UPDATE notes SET body_md=? WHERE id=?", (body, row["src_id"]))
            self._reindex(row["src_id"])

    def mention_candidates(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Open tasks and reminders whose title holds the words typed after @ (newest first)."""
        like = f"%{query.strip()}%"
        tasks = self.db.query("SELECT id, title, target_date d FROM tasks WHERE status IN ('ACTIVE','SCHEDULED') "
                              "AND title LIKE ? ORDER BY updated_at DESC LIMIT ?", (like, limit))
        rems = self.db.query("SELECT id, title, due_utc d FROM reminders WHERE done=0 AND title LIKE ? "
                             "ORDER BY due_utc LIMIT ?", (like, limit))
        out = [{"kind": "task", "id": r["id"], "title": r["title"], "date": str(r["d"] or "")[:10]} for r in tasks]
        out += [{"kind": "reminder", "id": r["id"], "title": r["title"], "date": str(r["d"] or "")[:10]} for r in rems]
        return out[:limit]

    # ---- search ------------------------------------------------------------------------------------------------
    @staticmethod
    def _words(query: str) -> list[str]:
        return [w for w in re.findall(r"[\w'-]+", query.lower()) if len(w) > 1][:8]

    def find(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Full-text search for the Notes page: every word must match (as a word start), titles first."""
        words = self._words(query)
        if not words:
            return []
        match = " AND ".join(f'"{w}"*' for w in words)
        try:
            rows = self.db.query(
                "SELECT note_id, snippet(note_fts, 2, '', '', '...', 14) snip, bm25(note_fts, 0.0, 6.0, 1.0) score "
                "FROM note_fts WHERE note_fts MATCH ? ORDER BY score LIMIT ?", (match, limit))
        except Exception:  # an FTS syntax corner case: plain LIKE on the title instead
            rows = self.db.query("SELECT id note_id, '' snip, 0 score FROM notes WHERE title LIKE ? LIMIT ?",
                                 (f"%{query.strip()}%", limit))
        briefs = {b["id"]: b for b in self._briefs()}
        return [{**briefs[r["note_id"]], "snippet": r["snip"]} for r in rows if r["note_id"] in briefs]

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Any of the words (questions about the day read notes this way, calendar/ask.py)."""
        words = [w for w in query.replace('"', " ").split() if len(w) > 1][:8]
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in words)
        rows = self.db.query(
            "SELECT note_id FROM note_fts WHERE note_fts MATCH ? ORDER BY rank LIMIT ?", (match, limit))
        out = []
        for r in rows:
            row = self.db.one("SELECT id, title, body_md FROM notes WHERE id=?", (r["note_id"],))
            if row:
                out.append({"id": row["id"], "title": row["title"], "snippet": md.plain_text(row["body_md"] or "")[:240]})
        return out

    def texts(self, exclude: str | None = None, limit: int = 300) -> list[dict[str, Any]]:
        """Titles and plain text of pages (newest first): what tag suggestions compare a page with."""
        rows = self.db.query("SELECT id, title, body_md FROM notes WHERE id != ? ORDER BY updated_at DESC LIMIT ?",
                             (exclude or "", limit))
        return [{"id": r["id"], "title": r["title"], "text": md.plain_text(r["body_md"] or "")} for r in rows]

    # ---- the first notes were rows of blocks: turn them into Markdown once ------------------------------------
    def _upgrade_legacy(self) -> None:
        try:
            rows = self.db.query("SELECT id FROM notes WHERE body_md IS NULL")
        except Exception:  # migration 020 not applied (should not happen): leave the old shape alone
            return
        for r in rows:
            blocks = [{"kind": md.LEGACY.get(b["kind"], b["kind"]), "body": b["body"]} for b in self.db.query(
                "SELECT kind, body FROM note_blocks WHERE note_id=? ORDER BY position, id", (r["id"],))]
            with self.db.tx() as c:
                c.execute("UPDATE notes SET body_md=? WHERE id=?", (md.to_markdown(blocks), r["id"]))
            self._reindex(r["id"])
