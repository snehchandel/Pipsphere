"""Meetings, their transcript segments, speakers and remembered voices (SQLite CRUD)."""
from __future__ import annotations

import json
from typing import Any

from ..storage.db import Database, new_id, utcnow
from .export import speaker_turns


def speaker_label(n: int) -> str:
    return f"Speaker {n:02d}"


class MeetingRepo:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---- meetings ------------------------------------------------------------------------
    def create(self, title: str, started_at: str, tz: str, audio_path: str, source: str = "DEVICE",
               status: str = "RECORDING") -> str:
        mid = new_id("meet")
        now = utcnow()
        with self.db.tx() as c:
            c.execute("INSERT INTO meetings(id,title,started_at,timezone,status,source,audio_path,created_at,updated_at)"
                      " VALUES (?,?,?,?,?,?,?,?,?)", (mid, title, started_at, tz, status, source, audio_path, now, now))
        return mid

    def update(self, mid: str, **fields: Any) -> bool:
        allowed = {"title", "started_at", "ended_at", "duration_s", "status", "progress", "error", "notes", "summary_json", "gaps_s",
                   "audio_path", "summary_status", "summary_engine", "summary_error", "vault_note", "archived",
                   "archived_at", "speech_model", "summary_template", "folder_id"}
        cols = {k: v for k, v in fields.items() if k in allowed}
        if not cols:
            return False
        sets = ",".join(f"{k}=?" for k in cols)
        with self.db.tx() as c:
            return c.execute(f"UPDATE meetings SET {sets},updated_at=? WHERE id=?",  # noqa: S608 - column names are whitelisted
                             (*cols.values(), utcnow(), mid)).rowcount == 1

    def get(self, mid: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM meetings WHERE id=?", (mid,))
        if r is None:
            return None
        m = dict(r)
        m["summary"] = json.loads(m.pop("summary_json") or "null")
        m["speakers"] = self.speakers(mid)
        return m

    def list(self) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT m.*, (SELECT COUNT(*) FROM meeting_speakers s WHERE s.meeting_id=m.id) AS speaker_count, "
            "(SELECT COUNT(*) FROM meeting_segments g WHERE g.meeting_id=m.id) AS segment_count "
            "FROM meetings m ORDER BY started_at DESC")
        out = []
        for r in rows:
            m = dict(r)
            summary = json.loads(m.pop("summary_json") or "null")
            m["has_summary"] = summary is not None
            m["speaker_names"] = [s["name"] for s in self.speakers(m["id"])]
            out.append(m)
        return out

    def with_status(self, *status: str) -> list[dict[str, Any]]:
        marks = ",".join("?" for _ in status)
        return [dict(r) for r in self.db.query(f"SELECT * FROM meetings WHERE status IN ({marks})"  # noqa: S608
                                                " ORDER BY started_at", status)]

    def delete(self, mid: str) -> bool:
        with self.db.tx() as c:
            c.execute("DELETE FROM meeting_fts WHERE meeting_id=?", (mid,))
            return c.execute("DELETE FROM meetings WHERE id=?", (mid,)).rowcount == 1

    def all_with_summaries(self) -> list[dict[str, Any]]:
        """Every meeting, newest first, with its summary and speakers (the Obsidian index, action items)."""
        out = []
        for r in self.db.query("SELECT * FROM meetings ORDER BY started_at DESC"):
            m = dict(r)
            m["summary"] = json.loads(m.pop("summary_json") or "null")
            m["speakers"] = self.speakers(m["id"])
            out.append(m)
        return out

    # ---- full-text search (FTS5: one row per speaker turn + the summary's parts) --------------------
    def reindex(self, mid: str) -> None:
        m = self.get(mid)
        if m is None:
            return
        names = {sp["key"]: sp["name"] for sp in m["speakers"]}
        rows: list[tuple[str, float, str, str]] = [("title", 0.0, "", m["title"])]
        summary = m.get("summary") or {}
        if summary.get("summary"):
            rows.append(("summary", 0.0, "", summary["summary"]))
        rows += [("decision", 0.0, "", d) for d in summary.get("decisions") or []]
        rows += [("change", 0.0, "", f"{c.get('area') or 'other'}: {c['change']}")
                 for c in summary.get("changes") or [] if isinstance(c, dict) and c.get("change")]
        for a in summary.get("action_items") or []:
            rows.append(("action", 0.0, a.get("owner") or "", a["task"] + (f" (due {a['due']})" if a.get("due") else "")))
        if summary.get("topics"):
            rows.append(("topics", 0.0, "", ", ".join(summary["topics"])))
        if m.get("notes"):
            rows.append(("notes", 0.0, "", m["notes"]))
        rows += [("turn", t, name, text) for name, t, text in speaker_turns(self.segments(mid), names)]
        with self.db.tx() as c:
            c.execute("DELETE FROM meeting_fts WHERE meeting_id=?", (mid,))
            for kind, t, who, text in rows:
                c.execute("INSERT INTO meeting_fts(meeting_id,kind,start_s,speaker,text) VALUES (?,?,?,?,?)",
                          (mid, kind, round(t, 2), who, text))

    def index_is_empty(self) -> bool:
        r = self.db.one("SELECT COUNT(*) FROM meeting_fts")
        return not r or int(r[0]) == 0

    def has_term(self, word: str) -> bool:
        """Whether the index holds this word (through the same tokenizer and stemming as the search)."""
        if not word or '"' in word:
            return False
        return self.db.one("SELECT 1 FROM meeting_fts WHERE meeting_fts MATCH ? LIMIT 1", (f'"{word}"',)) is not None

    def terms_from(self, first: str) -> list[tuple[str, int]]:
        """Indexed words (stemmed, as stored) starting with `first`, with how many rows hold each (ADR-066)."""
        rows = self.db.query("SELECT term, doc FROM meeting_fts_vocab WHERE term >= ? AND term < ?",
                             (first, first + "￿"))
        return [(str(r[0]), int(r[1])) for r in rows]

    def match_rows(self, match: str, meeting_id: str | None = None, limit: int = 5000) -> list[dict[str, Any]]:
        """Every row FTS5 query `match` hits (meeting, kind, bm25; no text): ranks whole meetings for questions."""
        where = "meeting_fts MATCH ? AND m.archived = 0" + (" AND meeting_fts.meeting_id = ?" if meeting_id else "")
        args: tuple[Any, ...] = (match, meeting_id, limit) if meeting_id else (match, limit)
        rows = self.db.query(
            "SELECT meeting_fts.meeting_id AS meeting_id, meeting_fts.kind AS kind, bm25(meeting_fts) AS score "
            f"FROM meeting_fts JOIN meetings m ON m.id = meeting_fts.meeting_id WHERE {where} LIMIT ?", args)  # noqa: S608
        return [dict(r) for r in rows]

    def search(self, match: str, limit: int = 20, meeting_id: str | None = None) -> list[dict[str, Any]]:
        """FTS5 query `match` -> best hits first (summary parts weigh more than a single line of talk)."""
        where = "meeting_fts MATCH ? AND m.archived = 0" + (" AND meeting_fts.meeting_id = ?" if meeting_id else "")
        args: tuple[Any, ...] = (match, meeting_id, limit) if meeting_id else (match, limit)
        rows = self.db.query(
            "SELECT meeting_fts.meeting_id AS meeting_id, meeting_fts.kind AS kind, meeting_fts.start_s AS start_s, "
            "meeting_fts.speaker AS speaker, meeting_fts.text AS text, "
            "snippet(meeting_fts, 4, '**', '**', '…', 24) AS snippet, m.title AS title, m.started_at AS started_at, "
            "m.timezone AS timezone, bm25(meeting_fts) * (CASE meeting_fts.kind WHEN 'turn' THEN 1.0 ELSE 1.6 END) AS score "
            f"FROM meeting_fts JOIN meetings m ON m.id = meeting_fts.meeting_id WHERE {where} "  # noqa: S608 - fixed text
            "ORDER BY score LIMIT ?", args)
        return [dict(r) for r in rows]

    # ---- transcript -------------------------------------------------------------------------
    def replace_transcript(self, mid: str, segments: list[dict[str, Any]], speakers: list[dict[str, Any]]) -> None:
        """segments: {start_s, end_s, text, speaker_key, embedding?}; speakers: {key, name, profile_id?, auto?}."""
        with self.db.tx() as c:
            c.execute("DELETE FROM meeting_segments WHERE meeting_id=?", (mid,))
            c.execute("DELETE FROM meeting_speakers WHERE meeting_id=?", (mid,))
            for i, s in enumerate(segments):
                emb = s.get("embedding")
                c.execute("INSERT INTO meeting_segments(meeting_id,idx,start_s,end_s,text,speaker_key,embedding,raw_text)"
                          " VALUES (?,?,?,?,?,?,?,?)", (mid, i, float(s["start_s"]), float(s["end_s"]), s["text"],
                                                         s["speaker_key"], json.dumps(emb) if emb is not None else None,
                                                         s.get("raw_text")))
            for sp in speakers:
                c.execute("INSERT INTO meeting_speakers(meeting_id,key,name,profile_id,auto) VALUES (?,?,?,?,?)",
                          (mid, sp["key"], sp["name"], sp.get("profile_id"), int(bool(sp.get("auto")))))

    def trim_transcript(self, mid: str, start_s: float, end_s: float | None) -> None:
        """Keep the lines said between `start_s` and `end_s` (None = to the end) and move them to the new start (a
        line running over an edge is clipped to it); drop the speakers who only spoke outside. Speakers the user added
        by hand keep their place."""
        with self.db.tx() as c:
            def keys() -> set[str]:
                return {r[0] for r in c.execute("SELECT DISTINCT speaker_key FROM meeting_segments WHERE meeting_id=?", (mid,))}
            before = keys()
            if end_s is not None:
                c.execute("DELETE FROM meeting_segments WHERE meeting_id=? AND start_s>=?", (mid, end_s))
                c.execute("UPDATE meeting_segments SET end_s=? WHERE meeting_id=? AND end_s>?", (end_s, mid, end_s))
            if start_s > 0:
                c.execute("DELETE FROM meeting_segments WHERE meeting_id=? AND end_s<=?", (mid, start_s))
                c.execute("UPDATE meeting_segments SET start_s=? WHERE meeting_id=? AND start_s<?", (start_s, mid, start_s))
                c.execute("UPDATE meeting_segments SET start_s=ROUND(start_s-?,2), end_s=ROUND(end_s-?,2) WHERE meeting_id=?",
                          (start_s, start_s, mid))
                first = c.execute("SELECT MIN(idx) FROM meeting_segments WHERE meeting_id=?", (mid,)).fetchone()[0]
                if first:  # lines are numbered from 0 again (a subquery here would be re-read after each row)
                    c.execute("UPDATE meeting_segments SET idx=idx-? WHERE meeting_id=?", (first, mid))
            for key in before - keys():
                c.execute("DELETE FROM meeting_speakers WHERE meeting_id=? AND key=?", (mid, key))

    def set_embeddings(self, rows: list[tuple[int, list[float] | None]]) -> None:
        """New voiceprints for existing lines (segment id, embedding); text and speakers stay as they are."""
        with self.db.tx() as c:
            for sid, e in rows:
                c.execute("UPDATE meeting_segments SET embedding=? WHERE id=?",
                          (json.dumps(e) if e is not None else None, sid))

    def segments(self, mid: str, with_embeddings: bool = False) -> list[dict[str, Any]]:
        # with_embeddings is what re-detection reads to rewrite the transcript: raw_text must come along or the
        # words the speech model heard are lost (ADR-063)
        cols = "id,idx,start_s,end_s,text,speaker_key" + (",embedding,raw_text" if with_embeddings else "")
        out = []
        for r in self.db.query(f"SELECT {cols} FROM meeting_segments WHERE meeting_id=? ORDER BY idx", (mid,)):  # noqa: S608
            s = dict(r)
            if with_embeddings:
                s["embedding"] = json.loads(s["embedding"]) if s["embedding"] else None
            out.append(s)
        return out

    def speakers(self, mid: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT s.key, s.name, s.profile_id, s.auto, (SELECT COUNT(*) FROM meeting_segments g WHERE "
            "g.meeting_id=s.meeting_id AND g.speaker_key=s.key) AS segments, (SELECT COALESCE(SUM(g.end_s-g.start_s),0) "
            "FROM meeting_segments g WHERE g.meeting_id=s.meeting_id AND g.speaker_key=s.key) AS talk_s "
            "FROM meeting_speakers s WHERE s.meeting_id=? ORDER BY s.key", (mid,))
        out = [dict(r) for r in rows]
        for s in out:
            s["auto"] = bool(s["auto"])
        return sorted(out, key=lambda s: int(s["key"][1:]) if s["key"][1:].isdigit() else 999)

    def rename_speaker(self, mid: str, key: str, name: str, profile_id: str | None) -> bool:
        with self.db.tx() as c:
            return c.execute("UPDATE meeting_speakers SET name=?, profile_id=?, auto=0 WHERE meeting_id=? AND key=?",
                             (name, profile_id, mid, key)).rowcount == 1

    def add_speaker(self, mid: str, name: str | None = None) -> str:
        keys = [s["key"] for s in self.speakers(mid)]
        n = max([int(k[1:]) for k in keys if k[1:].isdigit()] or [0]) + 1
        with self.db.tx() as c:
            c.execute("INSERT INTO meeting_speakers(meeting_id,key,name,auto) VALUES (?,?,?,0)",
                      (mid, f"S{n}", name or speaker_label(n)))
        return f"S{n}"

    def set_segment_speaker(self, mid: str, seg_id: int, key: str) -> bool:
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM meeting_speakers WHERE meeting_id=? AND key=?", (mid, key)).fetchone() is None:
                return False
            return c.execute("UPDATE meeting_segments SET speaker_key=? WHERE meeting_id=? AND id=?",
                             (key, mid, seg_id)).rowcount == 1

    def clean_segments(self, mid: str, clean: Any) -> tuple[int, int]:
        """Clean every line with clean(text). First-time clean-ups (raw_text NULL) keep the original in raw_text and
        drop lines that come back empty; lines already cleaned only update text (vocabulary near-misses, etc.) and
        keep the stored raw_text. Returns (changed, removed)."""
        changed = removed = 0
        with self.db.tx() as c:
            rows = c.execute("SELECT id, text, raw_text FROM meeting_segments WHERE meeting_id=?", (mid,)).fetchall()
            for seg_id, text, raw in rows:
                new = clean(text)
                if raw is None:
                    if not new:
                        c.execute("DELETE FROM meeting_segments WHERE id=?", (seg_id,))
                        removed += 1
                    elif new != text:
                        c.execute("UPDATE meeting_segments SET text=?, raw_text=? WHERE id=?", (new, text, seg_id))
                        changed += 1
                elif new and new != text:
                    c.execute("UPDATE meeting_segments SET text=? WHERE id=?", (new, seg_id))
                    changed += 1
        return changed, removed

    def set_segment_text(self, mid: str, seg_id: int, text: str) -> bool:
        """The user's wording of a line. What the speech model heard stays in raw_text (set on the first change),
        so corrected meetings can train and test a speech model (ADR-039)."""
        with self.db.tx() as c:
            return c.execute("UPDATE meeting_segments SET raw_text=CASE WHEN text=? THEN raw_text "
                             "ELSE COALESCE(raw_text, text) END, text=? WHERE meeting_id=? AND id=?",
                             (text, text, mid, seg_id)).rowcount == 1

    def merge_speakers(self, mid: str, src: str, dst: str) -> bool:
        if src == dst:
            return False
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM meeting_speakers WHERE meeting_id=? AND key=?", (mid, dst)).fetchone() is None:
                return False
            c.execute("UPDATE meeting_segments SET speaker_key=? WHERE meeting_id=? AND speaker_key=?", (dst, mid, src))
            return c.execute("DELETE FROM meeting_speakers WHERE meeting_id=? AND key=?", (mid, src)).rowcount == 1

    # ---- remembered voices --------------------------------------------------------------------
    def profiles(self, with_embeddings: bool = False) -> list[dict[str, Any]]:
        out = []
        for r in self.db.query("SELECT * FROM speaker_profiles ORDER BY name COLLATE NOCASE"):
            p = dict(r)
            if with_embeddings:
                p["embedding"] = json.loads(p["embedding"])
            else:
                p.pop("embedding")
            out.append(p)
        return out

    def profile_by_name(self, name: str) -> dict[str, Any] | None:
        r = self.db.one("SELECT * FROM speaker_profiles WHERE name=? COLLATE NOCASE", (name,))
        if r is None:
            return None
        p = dict(r)
        p["embedding"] = json.loads(p["embedding"])
        return p

    def learn_profile(self, name: str, embedding: list[float], samples: int) -> str:
        """Create or update the remembered voice `name` with a weighted running mean of its features."""
        p = self.profile_by_name(name)
        now = utcnow()
        with self.db.tx() as c:
            if p is None:
                pid = new_id("voice")
                c.execute("INSERT INTO speaker_profiles(id,name,embedding,samples,updated_at) VALUES (?,?,?,?,?)",
                          (pid, name, json.dumps(embedding), samples, now))
                return pid
            old, n = p["embedding"], int(p["samples"])
            if len(old) == len(embedding):
                total = max(1, n + samples)
                merged = [(a * n + b * samples) / total for a, b in zip(old, embedding, strict=True)]
            else:  # feature layout changed: start over
                merged, total = embedding, samples
            c.execute("UPDATE speaker_profiles SET embedding=?, samples=?, updated_at=? WHERE id=?",
                      (json.dumps(merged), total, now, p["id"]))
            return str(p["id"])

    def set_profile_embedding(self, pid: str, embedding: list[float], samples: int) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE speaker_profiles SET embedding=?, samples=?, updated_at=? WHERE id=?",
                      (json.dumps(embedding), samples, utcnow(), pid))

    def profile_segments(self, pid: str) -> list[dict[str, Any]]:
        """Every line of every meeting speaker linked to this remembered voice (start, end, embedding)."""
        rows = self.db.query(
            "SELECT g.start_s, g.end_s, g.embedding FROM meeting_segments g JOIN meeting_speakers s "
            "ON s.meeting_id=g.meeting_id AND s.key=g.speaker_key WHERE s.profile_id=? AND g.embedding IS NOT NULL",
            (pid,))
        return [{"start_s": r["start_s"], "end_s": r["end_s"], "embedding": json.loads(r["embedding"])} for r in rows]

    def delete_profile(self, pid: str) -> bool:
        with self.db.tx() as c:
            c.execute("UPDATE meeting_speakers SET profile_id=NULL WHERE profile_id=?", (pid,))
            return c.execute("DELETE FROM speaker_profiles WHERE id=?", (pid,)).rowcount == 1
