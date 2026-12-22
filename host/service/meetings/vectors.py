"""Search meetings by meaning (ADR-064): local embeddings next to the FTS5 index, fused by rank in ask.py.

FTS5 finds words; a question in other words than the talk ("what did we say about spend?" when people said
"budget") found nothing. Each meeting is cut into passages - a few speaker turns, about PASSAGE_CHARS, plus one
passage of its notes - and every passage gets a vector from a small embedding model in Ollama on this PC
(`nomic-embed-text` by default, ~270 MB, prefs `embed_model`). A question gets a vector the same way; the passages
closest to it (cosine) are a second ranked list that ask.py fuses with FTS5's by Reciprocal Rank Fusion.

Why not sqlite-vec: it is a native SQLite extension that Pipsphere.exe and the Mac app would have to ship and load for
each platform. Vectors are kept as float32 BLOBs in an ordinary table instead, and the search is one numpy matrix
product over all passages (a few thousand x 768 is a millisecond, exact). If the corpus ever reaches hundreds of
thousands of passages, an ANN index can replace `search()` without touching anything else.

Embedding is background work at the lowest priority: the meetings worker runs it only when no transcription or
summary is waiting and no voice command is being captured, in small batches, and stops between batches. Nothing
here is required: without Ollama or the model, ask.py uses FTS5 alone. Passages carry alias annotations ("purchase
order (PO)", aliases.py) so the model sees what a short form means. Text never leaves the PC."""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from ..storage.db import Database
from .aliases import Aliases
from .export import speaker_turns
from .local_ai import LocalAI, LocalAIError

log = logging.getLogger("pip.meetings.vectors")

EMBED_MODEL = "nomic-embed-text"
DOC_PREFIX, QUERY_PREFIX = "search_document: ", "search_query: "  # nomic-embed-text's task prefixes
PASSAGE_CHARS = 900    # like ask.py's passages: what a question's answer usually needs
TURN_CHARS = 900       # a very long turn is cut into pieces of about this size
BATCH = 16             # passages per embedding call (the worker can step aside between calls)
TOP = 40               # passages returned per question
MIN_SCORE = 0.45       # cosine below this is "not about the question" (nomic-embed-text; untuned on real meetings)
FORMAT = "3"           # what a passage's indexed text looks like: a new number re-indexes every meeting
READY_TTL_S = 60.0     # how long "the model is installed" is believed


def _hash(model: str, text: str) -> str:
    return hashlib.sha1(f"{model}\n{text}".encode(), usedforsecurity=False).hexdigest()


def summary_text(m: dict[str, Any]) -> str:
    sm = m.get("summary") or {}
    parts = [str(m.get("title") or "")]
    for key in ("outcome", "summary"):
        if sm.get(key):
            parts.append(str(sm[key]))
    parts += [str(d) for d in sm.get("decisions") or []]
    parts += [str(c.get("change")) for c in sm.get("changes") or [] if isinstance(c, dict) and c.get("change")]
    parts += [str(a.get("task")) for a in sm.get("action_items") or [] if isinstance(a, dict) and a.get("task")]
    if sm.get("topics"):
        parts.append("Topics: " + ", ".join(str(t) for t in sm["topics"]))
    return "\n".join(p for p in parts if p.strip())


def context(m: dict[str, Any]) -> str:
    """Put before each passage in the index: alone, "yes, remove the second one" says nothing about which meeting it
    is from. Title and date took the right meeting from first in 59 % of the questions to 72 % (ADR-075)."""
    return f'From the meeting "{m.get("title") or "Meeting"}" on {str(m.get("started_at") or "")[:10]}.'


def passages(m: dict[str, Any], segments: list[dict[str, Any]]) -> list[tuple[str, float, str]]:
    """(kind, start_s, text): consecutive speaker turns up to about PASSAGE_CHARS, then the notes."""
    names = {sp["key"]: sp["name"] for sp in m.get("speakers") or []}
    out: list[tuple[str, float, str]] = []
    cur: list[str] = []
    start = 0.0
    size = 0
    for name, t, text in speaker_turns(segments, names):
        pieces = [text[i:i + TURN_CHARS] for i in range(0, len(text), TURN_CHARS)] or [""]
        for piece in pieces:
            line = f"{name}: {piece}"
            if cur and size + len(line) > PASSAGE_CHARS:
                out.append(("turn", start, "\n".join(cur)))
                cur, size = [], 0
            if not cur:
                start = t
            cur.append(line)
            size += len(line)
    if cur:
        out.append(("turn", start, "\n".join(cur)))
    if m.get("summary"):
        out.append(("summary", 0.0, summary_text(m)))
    return out


class VectorIndex:
    def __init__(self, db: Database, local_ai: LocalAI | None, model: Callable[[], str] = lambda: EMBED_MODEL,
                 aliases: Callable[[], Aliases] = Aliases, enabled: Callable[[], bool] = lambda: True) -> None:
        self.db = db
        self.local_ai = local_ai
        self.model = model
        self.aliases = aliases
        self.enabled = enabled
        self._ready: tuple[float, str, bool] = (0.0, "", False)
        self._lock = threading.Lock()
        self._version = 0
        self._cache: tuple[tuple[str, int], dict[str, Any]] | None = None

    def _key(self) -> str:
        """What the vectors are stored under: the model and the format of the indexed text."""
        return f"{self.model()}/{FORMAT}"

    # ---- state -----------------------------------------------------------------------------------------
    def ready(self) -> bool:
        """On, Ollama running and the embedding model downloaded (checked at most once a minute)."""
        if self.local_ai is None or not self.enabled():
            return False
        model = self.model()
        at, which, ok = self._ready
        if which == model and time.monotonic() - at < READY_TTL_S:
            return ok
        try:
            names = self.local_ai.models()
            ok = model in names or (":" not in model and f"{model}:latest" in names)
        except LocalAIError:
            ok = False
        self._ready = (time.monotonic(), model, ok)
        return ok

    def forget_ready(self) -> None:
        self._ready = (0.0, "", False)

    def status(self) -> dict[str, Any]:
        model = self.model()
        row = self.db.one("SELECT COUNT(DISTINCT meeting_id), COUNT(*) FROM meeting_vectors WHERE model=?",
                          (self._key(),))
        return {"enabled": self.enabled(), "model": model, "ready": self.ready(),
                "meetings": int(row[0]) if row else 0, "passages": int(row[1]) if row else 0}

    def missing(self, meeting_ids: list[str]) -> list[str]:
        """Meetings with no vectors from the current model."""
        have = {r[0] for r in self.db.query("SELECT DISTINCT meeting_id FROM meeting_vectors WHERE model=?",
                                            (self._key(),))}
        return [mid for mid in meeting_ids if mid not in have]

    # ---- indexing (the meetings worker) ------------------------------------------------------------------
    def index(self, m: dict[str, Any], segments: list[dict[str, Any]], should_stop: Callable[[], bool]) -> bool:
        """(Re)build one meeting's vectors, reusing those of unchanged passages. False = stopped for more urgent
        work (nothing written; it is asked again later)."""
        assert self.local_ai is not None
        model, key, al = self.model(), self._key(), self.aliases()
        parts = [(kind, start, DOC_PREFIX + (context(m) + "\n" if kind == "turn" else "") + al.annotate(text))
                 for kind, start, text in passages(m, segments)]
        old = {r["text_hash"]: r["vec"] for r in self.db.query(
            "SELECT text_hash, vec FROM meeting_vectors WHERE meeting_id=? AND model=?", (m["id"], key))}
        hashes = [_hash(model, text) for _, _, text in parts]
        if parts and set(hashes) == set(old) and len(old) == len(set(hashes)):
            return True
        todo = [i for i, h in enumerate(hashes) if h not in old]
        new: dict[str, bytes] = {}
        for b in range(0, len(todo), BATCH):
            if should_stop():
                return False
            idx = todo[b:b + BATCH]
            vecs = self.local_ai.embed([parts[i][2] for i in idx], model)
            for i, v in zip(idx, vecs, strict=True):
                a = np.asarray(v, dtype=np.float32)
                n = float(np.linalg.norm(a))
                new[hashes[i]] = (a / n if n else a).astype(np.float32).tobytes()
        with self.db.tx() as c:
            c.execute("DELETE FROM meeting_vectors WHERE meeting_id=?", (m["id"],))  # also another model's vectors
            for (kind, start, _), h in zip(parts, hashes, strict=True):
                blob = new.get(h) or old[h]
                c.execute("INSERT INTO meeting_vectors(meeting_id,kind,start_s,model,text_hash,dim,vec) "
                          "VALUES (?,?,?,?,?,?,?)", (m["id"], kind, round(start, 2), key, h, len(blob) // 4, blob))
        self._version += 1
        return True

    def drop(self, mid: str) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM meeting_vectors WHERE meeting_id=?", (mid,))
        self._version += 1

    # ---- search (questions) ------------------------------------------------------------------------------
    def _matrix(self, model: str) -> dict[str, Any]:
        key = (model, self._version)
        with self._lock:
            if self._cache is None or self._cache[0] != key:
                rows = self.db.query("SELECT meeting_id, kind, start_s, dim, vec FROM meeting_vectors WHERE model=?",
                                     (model,))
                dim = int(rows[0]["dim"]) if rows else 0
                rows = [r for r in rows if int(r["dim"]) == dim]
                mat = (np.frombuffer(b"".join(r["vec"] for r in rows), dtype=np.float32).reshape(len(rows), dim)
                       if rows else np.zeros((0, 0), dtype=np.float32))
                self._cache = (key, {"ids": [r["meeting_id"] for r in rows], "kinds": [r["kind"] for r in rows],
                                     "starts": [float(r["start_s"]) for r in rows], "mat": mat})
            return self._cache[1]

    def search(self, question: str, top: int = TOP, min_score: float = MIN_SCORE) -> list[dict[str, Any]]:
        """Passages closest to the question: {meeting_id, kind, start_s, score}, best first."""
        if self.local_ai is None or not question.strip():
            return []
        model = self.model()
        data = self._matrix(self._key())
        if not data["ids"]:
            return []
        q = np.asarray(self.local_ai.embed([QUERY_PREFIX + self.aliases().annotate(question)], model,
                                           "meeting_question_embed")[0], dtype=np.float32)
        n = float(np.linalg.norm(q))
        if not n or q.shape[0] != data["mat"].shape[1]:
            return []
        sims = data["mat"] @ (q / n)
        order = np.argsort(-sims)[:top]
        return [{"meeting_id": data["ids"][i], "kind": data["kinds"][i], "start_s": data["starts"][i],
                 "score": float(sims[i])} for i in order if sims[i] >= min_score]
