"""One list of chats for the app's Recent: Ask PIP conversations (kind "ask"), spoken day readouts (kind "day") and
questions about meetings (kind "meeting": PIP's lines keep the meetings and times they cite, ADR-053).

Kept in the database, so the PIP window, a browser on this PC and every restart see the same chats. A removed chat
keeps its id (deleted = 1): a readout that finishes later, or an old copy being imported, never brings it back."""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from .storage.db import Database, new_id, utcnow

KINDS = ("ask", "day", "meeting")
KEEP = 50  # chats listed under Recent (older ones stay until removed)
MAX_LINES = 200
MAX_TEXT = 4000

Publish = Callable[[str, dict[str, Any]], None]


def _lines(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ln in raw if isinstance(raw, list) else []:
        if not isinstance(ln, dict):
            continue
        text = str(ln.get("text") or "").strip()[:MAX_TEXT]
        if not text:
            continue
        line: dict[str, Any] = {"who": "you" if ln.get("who") == "you" else "pip", "text": text}
        if ln.get("engine"):
            line["engine"] = str(ln["engine"])[:40]
        if isinstance(ln.get("sources"), list) and line["who"] == "pip":
            line["sources"] = [_source(x) for x in ln["sources"][:8] if isinstance(x, dict) and x.get("meeting_id")]
        if isinstance(ln.get("corrections"), list) and line["who"] == "pip":  # typos the search read (ADR-068)
            fixes = [{"typed": str(x.get("typed") or "")[:40], "used": str(x.get("used") or "")[:80],
                      "kind": str(x.get("kind") or "word")[:10]}
                     for x in ln["corrections"][:8] if isinstance(x, dict) and x.get("typed") and x.get("used")]
            if fixes:
                line["corrections"] = fixes
        sc = ln.get("scope")
        if isinstance(sc, dict) and line["who"] == "pip" and sc.get("carried"):  # kept from earlier (ADR-070)
            names = [str(x)[:120] for x in (sc.get("meetings") or [])[:5] if str(x).strip()]
            if names:
                line["scope"] = {"meetings": names, "carried": True, "detail": bool(sc.get("detail"))}
        out.append(line)
    return out[-MAX_LINES:]


def _source(x: dict[str, Any]) -> dict[str, Any]:
    """A place an answer about meetings cites: which meeting, and where in it (seconds, "mm:ss")."""
    start = x.get("start_s")
    return {"meeting_id": str(x["meeting_id"])[:80], "title": str(x.get("title") or "")[:200],
            "date": str(x.get("date") or "")[:20], "kind": str(x.get("kind") or "")[:12],
            "start_s": float(start) if isinstance(start, (int, float)) else None, "at": str(x.get("at") or "")[:12]}


class ChatStore:
    def __init__(self, db: Database, publish: Publish | None = None) -> None:
        self.db = db
        self.publish = publish

    def _changed(self, chat_id: str) -> None:
        if self.publish:
            self.publish("chats_updated", {"id": chat_id})

    def list(self, limit: int = KEEP) -> list[dict[str, Any]]:
        """Newest first, without the lines (the sidebar only needs titles)."""
        rows = self.db.query("SELECT id, kind, title, created_at, updated_at, lines_json FROM chats WHERE deleted = 0 "
                             "ORDER BY updated_at DESC LIMIT ?", (max(1, min(limit, 200)),))
        return [{"id": r["id"], "kind": r["kind"], "title": r["title"], "at": r["created_at"],
                 "updated_at": r["updated_at"], "count": len(json.loads(r["lines_json"] or "[]"))} for r in rows]

    def get(self, chat_id: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM chats WHERE id = ? AND deleted = 0", (chat_id,))
        if r is None:
            return None
        return {"id": r["id"], "kind": r["kind"], "title": r["title"], "at": r["created_at"],
                "updated_at": r["updated_at"], "lines": json.loads(r["lines_json"] or "[]"),
                "folder": r["folder_id"]}

    def removed(self, chat_id: str) -> bool:
        return self.db.one("SELECT 1 FROM chats WHERE id = ? AND deleted = 1", (chat_id,)) is not None

    def put(self, chat_id: str, kind: str, title: str, lines: Any, at: str = "", *, replace: bool = True) -> bool:
        """Save a whole chat (a day readout as it ends, an imported one). False when the user removed it, or when
        it exists and `replace` is off."""
        if kind not in KINDS:
            raise ValueError(f"unknown chat kind: {kind}")
        clean = _lines(lines)
        if not clean:
            return False
        now = utcnow()
        with self.db.tx() as c:
            row = c.execute("SELECT deleted FROM chats WHERE id = ?", (chat_id,)).fetchone()
            if row is not None and (row[0] or not replace):
                return False
            c.execute("INSERT INTO chats(id, kind, title, created_at, updated_at, lines_json) VALUES (?,?,?,?,?,?) "
                      "ON CONFLICT(id) DO UPDATE SET title = excluded.title, updated_at = excluded.updated_at, "
                      "lines_json = excluded.lines_json",
                      (chat_id, kind, (title.strip() or "Chat")[:100], at or now, now,
                       json.dumps(clean, ensure_ascii=False)))
        self._changed(chat_id)
        return True

    def append(self, chat_id: str | None, lines: list[dict[str, Any]], title: str = "", kind: str = "ask",
               folder: str | None = None) -> str:
        """Add lines to a chat; a missing or removed id starts a new one (titled by `title`; `folder`: the meeting
        folder its questions keep to). Returns its id."""
        clean = _lines(lines)
        now = utcnow()
        with self.db.tx() as c:
            row = c.execute("SELECT lines_json FROM chats WHERE id = ? AND deleted = 0", (chat_id or "",)).fetchone()
            if row is None:
                chat_id = new_id("chat")
                c.execute("INSERT INTO chats(id, kind, title, created_at, updated_at, lines_json, folder_id) "
                          "VALUES (?,?,?,?,?,?,?)", (chat_id, kind, (title.strip() or "Chat")[:100], now, now,
                                                     json.dumps(clean, ensure_ascii=False), folder))
            else:
                old = json.loads(row[0] or "[]")
                c.execute("UPDATE chats SET lines_json = ?, updated_at = ? WHERE id = ?",
                          (json.dumps((old + clean)[-MAX_LINES:], ensure_ascii=False), now, chat_id))
        assert chat_id is not None
        self._changed(chat_id)
        return chat_id

    def delete(self, chat_id: str) -> None:
        now = utcnow()
        with self.db.tx() as c:
            c.execute("INSERT INTO chats(id, kind, title, created_at, updated_at, deleted) VALUES (?, 'ask', '', ?, ?, 1) "
                      "ON CONFLICT(id) DO UPDATE SET deleted = 1, lines_json = '[]', updated_at = excluded.updated_at",
                      (chat_id[:80], now, now))
        self._changed(chat_id)

    def history(self, chat_id: str, last: int = 6) -> list[dict[str, Any]]:
        """The last lines of a chat, for a follow-up question."""
        chat = self.get(chat_id) if chat_id else None
        return (chat or {}).get("lines", [])[-last:]
