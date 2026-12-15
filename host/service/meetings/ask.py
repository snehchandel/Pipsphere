"""Questions about meetings: one scope (every meeting), cited answers, and a prompt that always fits (ADR-053).

Local AI (Ollama, a 4-8B model, 8k context per question) never reads whole transcripts. It gets the material that
matters, chosen in milliseconds without any model call:

1. Rewrite the question without a model: content words (stop words out); a follow-up ("and by when?") borrows the
   words of the questions before it and prefers the meetings the last answer cited; date words ("yesterday", "last
   week", "on Monday") filter meetings; outcome words ("takeaways", "decided", "action items") ask for the
   meetings' notes.
2. Route by summary first: SQLite FTS5 (bm25, porter stemming) over speaker turns *and* summary parts scores every
   meeting; the best few are picked. Their notes (outcome, summary, decisions, action items) are a short card each.
3. Drill into the transcript: each matching turn grows into a window of the turns around it; overlapping windows
   merge; windows are reranked by how many of the question's words they hold (cheap lexical rerank, no model).
4. Fill a budget sized to the model's context (`num_ctx` - answer - margin, tokens estimated pessimistically) best
   first, then lay it out in a fixed order: the fixed instructions, the material (meetings in date order, cards
   before passages), the conversation so far, the question last - so a follow-up that reads the same material
   reuses Ollama's KV cache instead of re-reading it.
5. One call; the answer cites [Meeting @ mm:ss]; those citations become the source buttons.

ADR-064 widened what step 2 finds: alias groups ("DE" = "data extension") search every form of a subject; an
optional vector search (local embeddings, `vectors.py`) is fused with FTS5 by Reciprocal Rank Fusion, so a question
in other words than the talk still finds it; meetings one link away (same series, shared topic) join after the ones
that matched; a decision a later meeting replaced is marked as such; and a question no word of which matches reads
the newest meetings' notes instead of giving up.

No matching word and nothing to route by -> "not found" without a model call. If Ollama still reports that the
prompt does not fit (it can have less room than asked for), the same question is rebuilt for half the room once.

Kimi (a large context window) gets the full relevant material instead: the routed meetings' notes and whole
transcripts, up to `KIMI_CHARS`."""
from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from . import links as links_mod
from .aliases import Aliases
from .export import _local, clock, speaker_turns
from .local_ai import LocalAIError
from .store import MeetingRepo

log = logging.getLogger("pip.meetings.ask")

STOP = set("""a about above after again all am an and any are as at be been before being below between both but by
can could did do does doing down during each few for from further had has have having he her here hers him his how
i if in into is it its itself just me more most my no nor not now of off on once only or other our out over own
same she should so some such than that the their them then there these they this those through to too under until
up very was we were what when where which while who whom why will with would you your yours meeting meetings said
say says tell talked talk discussed discuss anything something did does someone anyone ok okay please know thing
things get got go going went like also there's what's who's""".split())
FOLLOW = set("it its that this those these they them he she him her his there then which one ones".split())
OUTCOME = re.compile(r"\b(take ?aways?|outcomes?|decid\w*|decisions?|agreed?|agreements?|action items?|actions?|"
                     r"to-?dos?|next steps?|follow[- ]?ups?|summar\w*|recap|overview|highlights?|key points?|"
                     r"conclu\w*|owners?|deadlines?|due|open questions?|happened|status)\b", re.I)
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]

ASK_PROMPT = """You answer questions about the user's meetings using ONLY the material below. Each meeting starts
with a "## Meeting title" line; its notes come first, then transcript lines "[mm:ss] Speaker: words".
Cite every fact as [Meeting title @ mm:ss] using the time of the transcript line, or [Meeting title] for a fact
from the notes. Use the meeting title exactly as written after "##". If the material does not contain the answer,
say so in one sentence - never guess. Meetings are listed oldest first: when they disagree, the most recent one is
the current state - say what changed. An item marked "(replaced later ...)" is no longer current. Be brief: at most
6 sentences or a short list, unless the question asks for more (a full list, a recap). Plain text, no markdown
headings."""

# local AI: one fixed context size for every question, so Ollama keeps the model loaded between questions (a new
# num_ctx reloads it) and the KV cache of the material can be reused by a follow-up
ASK_CTX = 8192
ANSWER_TOKENS = 800        # room for the answer (num_predict)
MARGIN = 0.06              # of the context: chat template, tokenizer surprises
CHARS_PER_TOKEN = 3.0      # pessimistic for English transcripts (measured 3.3-4.4); other scripts count 1 per char
HISTORY_TURNS = 4          # earlier questions + answers sent with a follow-up
HISTORY_ANSWER_CHARS = 900
HISTORY_SHARE = 0.2        # the conversation so far takes at most this share of the room
MAX_MEETINGS = 5           # routed meetings whose notes and passages may be read
WINDOW_CHARS = 900         # a passage: the matching turn grown with its neighbours up to about this size
NEIGHBOURS = 3             # ... and at most this many turns on each side
TURN_CHARS = 700           # one very long turn is cut
CARD_CHARS = 1400          # one meeting's notes (more when the question asks for outcomes)
RECENT_FALLBACK = 5        # a question no word of which matches reads the newest summarised meetings' notes
RRF_K = 60                 # Reciprocal Rank Fusion constant (FTS5 ranks + vector ranks)
NEIGHBOURS_ADDED = 2       # meetings one link away (series, shared topic) read after the ones that matched
FALLBACK_NOTE = "(No meeting matched the question's words: these are the newest meetings' notes.)"
DEFAULT_ALIASES = Aliases()

# Kimi: the full relevant material (notes + whole transcripts), cut at about 50k tokens
KIMI_CHARS = 200_000
KIMI_MEETINGS = 8

TextLLM = Callable[[str, str], str]  # (system, user) -> answer
# (question) -> passages by meaning, best first: {meeting_id, kind ("turn" | "summary"), start_s, score}
VectorSearch = Callable[[str], list[dict[str, Any]]]
History = list[dict[str, str]]       # [{"question": ..., "answer": ...}, ...] oldest first


# ---- sizes --------------------------------------------------------------------------------------------------
def est_tokens(text: str) -> int:
    """Tokens, estimated high on purpose: ASCII at 3 characters a token, any other character a token of its own."""
    other = sum(1 for ch in text if ord(ch) > 127)
    return math.ceil((len(text) - other) / CHARS_PER_TOKEN) + other


def prompt_budget(num_ctx: int) -> int:
    """Tokens the whole prompt (instructions + material + conversation + question) may use."""
    return num_ctx - ANSWER_TOKENS - int(num_ctx * MARGIN)


# ---- the question, rewritten without a model ------------------------------------------------------------------
def words(text: str) -> list[str]:
    out = [w.strip("'") for w in re.findall(r"[\w']+", text.lower())]
    return list(dict.fromkeys(w for w in out if len(w) > 1 and w not in STOP))[:12]


def term_groups(question: str, aliases: Aliases | None = None) -> list[list[str]]:
    """The question's search terms: each a list of forms that count as one ("data extension", "de"). Alias forms
    are read first (a phrase is one term), then the remaining content words."""
    al = aliases or DEFAULT_ALIASES
    found = al.find(question)
    chars = list(question)
    groups: list[list[str]] = []
    for g, a, b in found:
        chars[a:b] = " " * (b - a)
        forms = al.searchable(g)
        if forms and forms not in groups:
            groups.append(forms)
    for w in words("".join(chars)):
        if [w] not in groups and not any(w in g for g in groups):
            groups.append([w])
    return groups[:12]


def fts_query(question: str, any_word: bool = False, aliases: Aliases | None = None) -> str:
    parts = [f'"{g[0]}"' if len(g) == 1 else "(" + " OR ".join(f'"{f}"' for f in g) + ")"
             for g in term_groups(question, aliases)]
    return (" OR " if any_word else " AND ").join(parts)


def _stem(w: str) -> str:
    return w[:5] if len(w) > 5 else w


def dates_asked(question: str, today: date) -> tuple[date, date] | None:
    """A date range the question names (relative to `today`), or None."""
    q = question.lower()
    if "today" in q:
        return today, today
    if "yesterday" in q:
        d = today - timedelta(days=1)
        return d, d
    if m := re.search(r"\blast (\d{1,2}) days\b", q):
        return today - timedelta(days=int(m.group(1))), today
    monday = today - timedelta(days=today.weekday())
    if "last week" in q:
        return monday - timedelta(days=7), monday - timedelta(days=1)
    if "this week" in q:
        return monday, today
    first = today.replace(day=1)
    if "last month" in q:
        prev = first - timedelta(days=1)
        return prev.replace(day=1), prev
    if "this month" in q:
        return first, today
    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}('s)?\b", q):
            back = (today.weekday() - i) % 7 or 7  # the last one before today
            d = today - timedelta(days=back)
            return d, d
    for i, name in enumerate(MONTHS):
        if m := re.search(rf"\b{name[:3]}\w* (\d{{1,2}})\b|\b(\d{{1,2}}) {name[:3]}\w*\b", q):
            day = int(m.group(1) or m.group(2))
            try:
                d = date(today.year, i + 1, day)
            except ValueError:
                continue
            if d > today:
                d = d.replace(year=d.year - 1)
            return d, d
    return None


def follow_up(question: str) -> bool:
    """A question that leans on the one before ("and who owns that?")."""
    toks = re.findall(r"[\w']+", question.lower())
    return len(words(question)) < 2 or any(t in FOLLOW for t in toks) or question.lower().lstrip().startswith("and ")


# ---- routing + passages ----------------------------------------------------------------------------------------
def _meeting_date(m: dict[str, Any]) -> date | None:
    start = _local(m.get("started_at"), m.get("timezone") or "UTC")
    return start.date() if start else None


def label_for(m: dict[str, Any], dup: bool) -> str:
    """How a meeting is named in the prompt and in citations; two meetings with one title get their date too."""
    title = " ".join(str(m.get("title") or "Meeting").replace("[", "(").replace("]", ")").split())
    d = _meeting_date(m)
    return f"{title} ({d.isoformat()})" if dup and d else title


class Retrieval:
    """Everything chosen for one question: meetings (best first), cards and passages, ready to be laid out."""

    def __init__(self) -> None:
        self.meetings: list[dict[str, Any]] = []        # routed, best first
        self.labels: dict[str, str] = {}                 # meeting id -> label
        self.windows: dict[str, list[dict[str, Any]]] = {}  # meeting id -> passages (best first)
        self.outcome = False
        self.found = False                               # any word (or, with vectors, the meaning) matched
        self.fallback = False                            # nothing matched: the newest meetings' notes
        self.related: set[str] = set()                   # meetings added as one link away
        self.links: links_mod.Links | None = None        # series / subjects / replaced items




def _strength(score: Any) -> float:
    return max(0.05, -float(score or 0.0))  # bm25: lower (more negative) is better


def _meeting_scores(repo: MeetingRepo, question: str, meeting_id: str | None,
                    aliases: Aliases | None = None) -> dict[str, float]:
    """Every meeting the question's words reach, scored by its best few matching rows (every word counts more than
    any word; notes count more than one line of talk). All rows, not a top-N: one long meeting full of the words
    must not crowd the others out."""
    out: dict[str, float] = {}
    for weight, any_word in ((1.0, False), (0.6, True)):
        q = fts_query(question, any_word, aliases)
        if not q or (any_word and len(term_groups(question, aliases)) < 2):
            continue
        per: dict[str, list[float]] = {}
        for row in repo.match_rows(q, meeting_id):
            per.setdefault(row["meeting_id"], []).append(
                _strength(row["score"]) * (1.0 if row["kind"] == "turn" else 1.5))
        for mid, vals in per.items():
            out[mid] = out.get(mid, 0.0) + weight * sum(sorted(vals, reverse=True)[:8])
    return out


def _turn_hits(repo: MeetingRepo, question: str, meeting_id: str, limit: int = 12,
               aliases: Aliases | None = None) -> list[dict[str, Any]]:
    """The best matching turns of one meeting (every word first, then any word)."""
    out: list[dict[str, Any]] = []
    seen: set[float] = set()
    for weight, any_word in ((1.0, False), (0.6, True)):
        q = fts_query(question, any_word, aliases)
        if not q or len(out) >= limit:
            continue
        for h in repo.search(q, limit * 2, meeting_id):
            if h["kind"] != "turn" or h["start_s"] in seen:
                continue
            seen.add(h["start_s"])
            h["gain"] = weight * _strength(h.get("score"))
            out.append(h)
    return out[: limit * 2]


def search(repo: MeetingRepo, question: str, limit: int = 20, meeting_id: str | None = None,
           aliases: Aliases | None = None) -> list[dict[str, Any]]:
    """Find (no AI): every word first; if that finds nothing, any word. Best passages first, with date and time."""
    for any_word in (False, True):
        q = fts_query(question, any_word, aliases)
        if not q:
            return []
        hits = repo.search(q, limit, meeting_id)
        if hits:
            for h in hits:
                start = _local(h.pop("started_at"), h.pop("timezone"))
                h["date"] = start.strftime("%Y-%m-%d %H:%M") if start else ""
                h["at"] = clock(h["start_s"]) if h["kind"] == "turn" else ""
            return hits
    return []


def _cited_titles(answer: str) -> list[str]:
    return [t.strip().lower() for t, _ in CITE.findall(answer or "")]


def _rrf(*rankings: list[str]) -> dict[str, float]:
    """Reciprocal Rank Fusion: each list votes 1/(K + rank) for its items."""
    out: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking):
            out[key] = out.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
    return out


def _vector_hits(vectors: VectorSearch | None, text: str, allowed: set[str]) -> list[dict[str, Any]]:
    if vectors is None:
        return []
    try:
        return [h for h in vectors(text) if h.get("meeting_id") in allowed]
    except Exception as e:  # embeddings are an extra: a stopped Ollama or a missing model leaves FTS5 alone
        log.info("vector search skipped: %s", e)
        return []


def retrieve(repo: MeetingRepo, question: str, history: History | None = None, meeting_id: str | None = None,
             today: date | None = None, max_meetings: int = MAX_MEETINGS, aliases: Aliases | None = None,
             vectors: VectorSearch | None = None, links: links_mod.Links | None = None,
             scope: set[str] | None = None) -> Retrieval:
    """`scope`: only these meetings (a topic, person or series picked in the graph); `vectors`: search by meaning,
    fused with FTS5; `links`: series/subjects for neighbours and replaced items (built here when not given)."""
    r = Retrieval()
    r.outcome = bool(OUTCOME.search(question))
    pool = [m for m in repo.list() if not m.get("archived") and (meeting_id is None or m["id"] == meeting_id)
            and (scope is None or m["id"] in scope)]
    if not pool:
        return r
    tz = pool[0].get("timezone") or "UTC"
    today = today or datetime.now(ZoneInfo(tz)).date()
    span = dates_asked(question, today)
    in_span = {m["id"] for m in pool if span and (d := _meeting_date(m)) and span[0] <= d <= span[1]}
    allowed = in_span if span else {m["id"] for m in pool}

    # route: the question's words, then (for a follow-up) the earlier questions' words at half weight
    asked = [(question, 1.0)]
    earlier = [h for h in (history or []) if str(h.get("question") or "").strip()]
    leans = bool(earlier) and follow_up(question)
    if leans:
        asked += [(str(h["question"]), 0.5) for h in reversed(earlier[-2:])]
    score: dict[str, float] = {}
    for i, (q, w) in enumerate(asked):
        for mid, v in _meeting_scores(repo, q, meeting_id, aliases).items():
            if mid in allowed:
                score[mid] = score.get(mid, 0.0) + w * v
                r.found = r.found or i == 0
    # a follow-up prefers the meetings the last answer cited
    if leans:
        cited = set(_cited_titles(str(earlier[-1].get("answer") or "")))
        for m in pool:
            t = str(m["title"]).strip().lower()
            if m["id"] in allowed and (t in cited or any(c.startswith(t + " (") for c in cited)):
                score[m["id"]] = score.get(m["id"], 0.0) + 2.0
    newest = {m["id"]: i for i, m in enumerate(pool)}
    # by meaning: the question (a follow-up with the question before it) against the passage vectors, fused by rank
    vec_text = f"{earlier[-1]['question']} {question}" if leans else question
    vec = _vector_hits(vectors, vec_text, allowed)
    if vec:
        best: dict[str, float] = {}
        for h in vec:
            best[h["meeting_id"]] = max(best.get(h["meeting_id"], -1.0), float(h.get("score") or 0.0))
        fts_rank = sorted(score, key=lambda mid: (-score[mid], newest.get(mid, 1 << 30)))
        score = _rrf(fts_rank, sorted(best, key=lambda mid: -best[mid]))
        r.found = True
    # date words with no matching word: the meetings of that time; nothing matched at all: the newest meetings'
    # notes (never a dead end while there are summaries to read)
    if span and not score:
        score = dict.fromkeys(in_span, 0.1)
    if not score:
        recent = [m["id"] for m in pool if m["id"] in allowed and m.get("has_summary")][:RECENT_FALLBACK]
        score = {mid: 0.1 * (RECENT_FALLBACK - i) for i, mid in enumerate(recent)}  # repo.list() is newest first
        r.fallback = bool(score) and not r.outcome
    if not score:
        return r
    ranked = sorted(score, key=lambda mid: (-score[mid], newest.get(mid, 1 << 30)))[:max_meetings]
    # one link away: the same series or a shared topic, after the meetings that matched (cards only)
    r.links = links if links is not None else links_mod.build(repo.all_with_summaries())
    if not r.fallback and len(ranked) < max_meetings:
        extra = r.links.neighbours(ranked[:2], allowed, limit=min(NEIGHBOURS_ADDED, max_meetings - len(ranked)))
        r.related = set(extra)
        ranked += extra
    r.meetings = [m for m in (repo.get(mid) for mid in ranked) if m is not None]
    titles: dict[str, int] = {}
    for m in r.meetings:
        key = str(m["title"]).strip().lower()
        titles[key] = titles.get(key, 0) + 1
    r.labels = {m["id"]: label_for(m, titles[str(m["title"]).strip().lower()] > 1) for m in r.meetings}
    # drill in: each routed meeting's own best turns, grown into passages
    terms = [_stem(f) if " " not in f else f for q, _ in asked for g in term_groups(q, aliases) for f in g]
    for m in r.meetings:
        hits: list[dict[str, Any]] = []
        for q, w in asked:
            for h in _turn_hits(repo, q, m["id"], aliases=aliases):
                h["gain"] *= w
                hits.append(h)
        mine = [h for h in vec if h["meeting_id"] == m["id"] and h.get("kind") == "turn"]
        if mine:  # passages by words and by meaning, fused by rank
            hits.sort(key=lambda h: -float(h.get("gain") or 0.0))
            for rank, h in enumerate(hits):
                h["gain"] = 1.0 / (RRF_K + rank + 1)
            mine.sort(key=lambda h: -float(h.get("score") or 0.0))
            hits += [{"start_s": float(h["start_s"]), "gain": 1.0 / (RRF_K + rank + 1)} for rank, h in enumerate(mine)]
        r.windows[m["id"]] = _windows(repo, m, hits, terms)
    return r


def _windows(repo: MeetingRepo, m: dict[str, Any], hits: list[dict[str, Any]],
             terms: list[str]) -> list[dict[str, Any]]:
    """Each matching turn grown into a passage (up to NEIGHBOURS turns each side and about WINDOW_CHARS), a turn
    already in a better passage skipped, then reranked by how many of the question's words a passage holds."""
    if not hits:
        return []
    names = {sp["key"]: sp["name"] for sp in m["speakers"]}
    turns = speaker_turns(repo.segments(m["id"]), names)
    if not turns:
        return []
    starts = [t for _, t, _ in turns]
    size = [min(len(x), TURN_CHARS) for _, _, x in turns]
    taken: set[int] = set()
    out = []
    for h in sorted(hits, key=lambda h: -float(h.get("gain") or 0.0)):
        i = min(range(len(starts)), key=lambda k: abs(starts[k] - h["start_s"]))
        if i in taken:
            continue
        lo = hi = i
        total = size[i]
        for _ in range(NEIGHBOURS):
            if lo > 0 and lo - 1 not in taken and total + size[lo - 1] <= WINDOW_CHARS:
                lo -= 1
                total += size[lo]
            if hi < len(turns) - 1 and hi + 1 not in taken and total + size[hi + 1] <= WINDOW_CHARS:
                hi += 1
                total += size[hi]
        taken.update(range(lo, hi + 1))
        text = "\n".join(f"[{clock(turns[k][1])}] {turns[k][0]}: {turns[k][2][:TURN_CHARS]}" for k in range(lo, hi + 1))
        low = text.lower()
        cover = sum(1 for t in set(terms) if t and t in low)  # the question's words this passage holds
        out.append({"start_s": turns[lo][1], "text": text, "rank": float(h.get("gain") or 1.0) * (1.0 + cover)})
    out.sort(key=lambda w: -w["rank"])
    return out


# ---- the meeting's notes as a card ----------------------------------------------------------------------------
def _bullets(items: list[Any]) -> str:
    return "\n".join(f"- {x}" for x in items)


def _replaced(m: dict[str, Any], text: str, links: links_mod.Links | None) -> str:
    """The item, marked when a later meeting replaced it (links.py)."""
    later = links.superseded_by(m["id"], text) if links is not None else None
    if not later:
        return text
    return f"{text} (replaced later: {later['date']} \"{later['title']}\": {later['text']})"


def _decisions(m: dict[str, Any], links: links_mod.Links | None) -> list[str]:
    return [_replaced(m, str(d), links) for d in (m.get("summary") or {}).get("decisions") or []]


def _changes(m: dict[str, Any], links: links_mod.Links | None) -> list[str]:
    out = []
    for c in (m.get("summary") or {}).get("changes") or []:
        if isinstance(c, dict) and c.get("change"):
            at = f" [{c['said_at']}]" if c.get("said_at") else ""
            out.append(f"{c.get('area') or 'other'}: " + _replaced(m, str(c["change"]), links) + at)
    return out


def notes_block(m: dict[str, Any], links: links_mod.Links | None = None) -> str:
    """The meeting's notes as plain text: outcome, summary, key points, decisions, changes, action items, template
    sections."""
    sm = m.get("summary") or {}
    parts = [f"Meeting: {m['title']}"]
    for key, label in (("outcome", "Outcome"), ("summary", "Summary")):
        if sm.get(key):
            parts.append(f"{label}: {sm[key]}")
    if sm.get("key_points"):
        parts.append(f"Key points:\n{_bullets(sm['key_points'])}")
    if sm.get("decisions"):
        parts.append(f"Decisions:\n{_bullets(_decisions(m, links))}")
    if _changes(m, links):
        parts.append(f"Data, tracking and report changes:\n{_bullets(_changes(m, links))}")
    actions = [_action(a) for a in sm.get("action_items") or [] if isinstance(a, dict)]
    if actions:
        parts.append(f"Action items:\n{_bullets(actions)}")
    for sec in sm.get("sections") or []:
        c = sec.get("content")
        parts.append(f"{sec.get('title')}:\n" + (_bullets(c) if isinstance(c, list) else str(c)))
    return "\n\n".join(parts)


def _action(a: dict[str, Any]) -> str:
    return (f"{a.get('task')}" + (f" (owner: {a['owner']})" if a.get("owner") else "")
            + (f" (due {a['due']})" if a.get("due") else ""))


def card(m: dict[str, Any], full: bool, links: links_mod.Links | None = None) -> str:
    """A meeting's notes, short: outcome + summary + decisions + changes + action items (+ key points when asked
    for). Items a later meeting replaced say so."""
    sm = m.get("summary") or {}
    parts = []
    for key, label in (("outcome", "Outcome"), ("summary", "Summary")):
        if sm.get(key):
            parts.append(f"{label}: {' '.join(str(sm[key]).split())}")
    if sm.get("decisions"):
        parts.append("Decisions:\n" + _bullets(_decisions(m, links)[:8]))
    if _changes(m, links):
        parts.append("Data, tracking and report changes:\n" + _bullets(_changes(m, links)[:8]))
    actions = [_action(a) for a in sm.get("action_items") or [] if isinstance(a, dict)]
    if actions:
        parts.append("Action items:\n" + _bullets(actions[:10]))
    if full and sm.get("key_points"):
        parts.append("Key points:\n" + _bullets([str(k) for k in sm["key_points"]][:10]))
    text = "\n".join(parts)
    limit = CARD_CHARS * (2 if full else 1)
    return text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0] + "\n…"


# ---- the prompt ------------------------------------------------------------------------------------------------
def history_block(history: History | None, budget_tokens: int | None = None) -> str:
    """Earlier turns of the conversation, newest kept when it must be cut. Empty if none."""
    turns = [h for h in (history or []) if str(h.get("question") or "").strip()][-HISTORY_TURNS:]
    if not turns:
        return ""
    head = ("Earlier in this conversation (use it to understand follow-up questions; facts still come only from "
            "the material above):")
    pairs = [f"Q: {' '.join(str(h['question']).split())[:300]}\n"
             f"A: {' '.join(str(h.get('answer') or '').split())[:HISTORY_ANSWER_CHARS]}" for h in turns]
    while pairs and budget_tokens is not None and est_tokens(head + "\n" + "\n".join(pairs)) > budget_tokens:
        pairs.pop(0)
    return (head + "\n" + "\n".join(pairs) + "\n\n") if pairs else ""


def _date_of(m: dict[str, Any]) -> str:
    d = _meeting_date(m)
    return d.isoformat() if d else ""


def build_prompt(r: Retrieval, question: str, history: History | None, num_ctx: int = ASK_CTX,
                 system: str = ASK_PROMPT) -> tuple[str, list[dict[str, Any]], int]:
    """(user message, sources read, tokens of the whole prompt) - never more than prompt_budget(num_ctx).

    Units are taken best first (best meeting's card, its best passage, the next meeting's card ...) while they fit;
    then laid out meetings oldest first, card before passages in time order (a stable prefix for the KV cache)."""
    budget = prompt_budget(num_ctx)
    tail = f"Question: {question}"
    earlier = history_block(history, int(budget * HISTORY_SHARE))
    fixed = (est_tokens(system) + est_tokens("Material:\n\n\n") + est_tokens(earlier) + est_tokens(tail) + 8
             + (est_tokens(FALLBACK_NOTE) + 2 if r.fallback else 0))
    room = budget - fixed
    units: list[tuple[str, str, Any]] = []  # (meeting id, "card"|"window", payload)
    queues = {m["id"]: list(r.windows.get(m["id"], [])) for m in r.meetings}
    for m in r.meetings:
        if m.get("summary"):
            units.append((m["id"], "card", card(m, r.outcome or r.fallback, r.links)))
        if queues[m["id"]]:
            units.append((m["id"], "window", queues[m["id"]].pop(0)))
    while any(queues.values()):  # then the remaining passages, one per meeting per round
        for m in r.meetings:
            if queues[m["id"]]:
                units.append((m["id"], "window", queues[m["id"]].pop(0)))
    picked: dict[str, dict[str, Any]] = {}
    for mid, kind, payload in units:
        text = payload if kind == "card" else payload["text"]
        cost = est_tokens(text) + 2
        if mid not in picked:
            cost += est_tokens(f"## {r.labels[mid]} (recorded 0000-00-00)\n") + 2
        if cost > room:
            continue
        room -= cost
        slot = picked.setdefault(mid, {"card": "", "windows": []})
        if kind == "card":
            slot["card"] = text
        else:
            slot["windows"].append(payload)
    blocks, sources = [], []
    order = sorted(picked, key=lambda mid: (next((m.get("started_at") or "") for m in r.meetings if m["id"] == mid), mid))
    for mid in order:
        m = next(x for x in r.meetings if x["id"] == mid)
        slot = picked[mid]
        lines = [f"## {r.labels[mid]} (recorded {_date_of(m)})"]
        if slot["card"]:
            lines.append(slot["card"])
        for w in sorted(slot["windows"], key=lambda w: w["start_s"]):
            lines.append(w["text"])
        blocks.append("\n".join(lines))
        date_s = _local(m.get("started_at"), m.get("timezone") or "UTC")
        base = {"meeting_id": mid, "title": m["title"], "label": r.labels[mid],
                "date": date_s.strftime("%Y-%m-%d %H:%M") if date_s else ""}
        if slot["card"]:
            sources.append({**base, "kind": "summary", "start_s": None, "at": ""})
        sources += [{**base, "kind": "turn", "start_s": w["start_s"], "at": clock(w["start_s"])}
                    for w in sorted(slot["windows"], key=lambda w: w["start_s"])]
    head = "Material:\n" + (FALLBACK_NOTE + "\n\n" if r.fallback else "")
    user = head + "\n\n".join(blocks) + "\n\n" + earlier + tail
    return user, sources, est_tokens(system) + est_tokens(user)


# ---- answering -------------------------------------------------------------------------------------------------
NOT_FOUND = "I couldn't find anything about that in your meetings."


def ask(repo: MeetingRepo, llm: Callable[..., str], question: str, history: History | None = None,
        meeting_id: str | None = None, num_ctx: int = ASK_CTX, today: date | None = None,
        **find: Any) -> dict[str, Any]:
    """Local AI: retrieval within a budget sized to `num_ctx`; `llm(system, user)` is one call. `find`: retrieve()'s
    aliases / vectors / links / scope."""
    r = retrieve(repo, question, history, meeting_id, today, **find)
    if not r.meetings:
        return {"answer": NOT_FOUND, "sources": [], "context_chars": 0, "prompt_tokens": 0}
    user, read, tokens = build_prompt(r, question, history, num_ctx)
    if not read:
        return {"answer": NOT_FOUND, "sources": [], "context_chars": 0, "prompt_tokens": 0}
    try:
        answer = llm(ASK_PROMPT, user)
    except LocalAIError as e:
        if "context" not in str(e).lower():
            raise
        # Ollama had less room than asked for (another model loaded, a server-side limit): half the room, once
        user, read, tokens = build_prompt(r, question, history, num_ctx // 2)
        answer = llm(ASK_PROMPT, user)
    return {"answer": answer, "sources": cited_sources(repo, answer, read), "context_chars": len(user),
            "prompt_tokens": tokens, "meetings_read": len({s["meeting_id"] for s in read}),
            "fallback": r.fallback, "related": len(r.related)}


def gather_full(repo: MeetingRepo, question: str, history: History | None = None, meeting_id: str | None = None,
                today: date | None = None, limit_chars: int = KIMI_CHARS,
                **find: Any) -> tuple[str, list[dict[str, Any]]]:
    """Kimi: the routed meetings' notes and whole transcripts (no passage picking), best first up to `limit_chars`,
    laid out oldest first. Meetings read only as the newest (nothing matched) or as neighbours: notes only."""
    r = retrieve(repo, question, history, meeting_id, today, max_meetings=KIMI_MEETINGS, **find)
    blocks: list[tuple[str, str]] = []
    sources: list[dict[str, Any]] = []
    used = 0
    for m in r.meetings:
        names = {sp["key"]: sp["name"] for sp in m["speakers"]}
        notes = notes_block(m, r.links)
        if r.fallback or m["id"] in r.related:
            text = f"## {r.labels[m['id']]} (recorded {_date_of(m)})\n{notes}"
        else:
            transcript = "\n".join(f"[{clock(t)}] {n}: {x}"
                                   for n, t, x in speaker_turns(repo.segments(m["id"]), names))
            text = f"## {r.labels[m['id']]} (recorded {_date_of(m)})\n{notes}\n\nTranscript:\n" + (transcript or "(none)")
        if used and used + len(text) > limit_chars:
            continue
        text = text[: max(0, limit_chars - used)]
        used += len(text)
        blocks.append((m.get("started_at") or "", text))
        start = _local(m.get("started_at"), m.get("timezone") or "UTC")
        sources.append({"meeting_id": m["id"], "title": m["title"], "label": r.labels[m["id"]], "kind": "summary",
                        "date": start.strftime("%Y-%m-%d %H:%M") if start else "", "start_s": None, "at": ""})
    blocks.sort()
    return (FALLBACK_NOTE + "\n\n" if r.fallback else "") + "\n\n".join(b for _, b in blocks), sources


def ask_full(repo: MeetingRepo, llm: TextLLM, question: str, history: History | None = None,
             meeting_id: str | None = None, today: date | None = None, **find: Any) -> dict[str, Any]:
    """Kimi: the whole relevant meetings in one call (its context window holds them)."""
    material, read = gather_full(repo, question, history, meeting_id, today, **find)
    if not read:
        return {"answer": NOT_FOUND, "sources": [], "context_chars": 0, "prompt_tokens": 0}
    user = f"Material:\n{material}\n\n{history_block(history)}Question: {question}"
    answer = llm(ASK_PROMPT, user)
    return {"answer": answer, "sources": cited_sources(repo, answer, read), "context_chars": len(user),
            "prompt_tokens": est_tokens(ASK_PROMPT) + est_tokens(user), "meetings_read": len(read)}


# ---- citations -> source buttons ---------------------------------------------------------------------------------
CITE = re.compile(r"\[([^\[\]@]{2,120}?)(?:\s*@\s*(\d{1,2}:\d{2}(?::\d{2})?))?\]")


def _secs(at: str) -> float:
    b = [int(x) for x in at.split(":")]
    return float(b[0] * 3600 + b[1] * 60 + b[2] if len(b) == 3 else b[0] * 60 + b[1])


def cited_sources(repo: MeetingRepo, answer: str, read: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The places the answer actually cites ([Meeting @ mm:ss] / [Meeting]), in the order it cites them, once each -
    not every passage it was given. A time past the end of the recording is dropped (it was a clock time). When the
    answer cites nothing, one button per meeting it read (its first passage with a time)."""
    by_title: dict[str, dict[str, Any]] = {}
    for s in read:
        by_title.setdefault(str(s.get("label") or s["title"]).strip().lower(), s)
        by_title.setdefault(str(s["title"]).strip().lower(), s)
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, float | None]] = set()
    for title, at in CITE.findall(answer):
        base = by_title.get(title.strip().lower())
        if base is None:
            continue
        start: float | None = _secs(at) if at else None
        m = repo.get(base["meeting_id"])
        if start is not None and m is not None and start > float(m.get("duration_s") or 0) + 1:
            start = None
        key = (base["meeting_id"], start)
        if key in seen or (start is None and any(k[0] == base["meeting_id"] for k in seen)):
            continue
        seen.add(key)
        out.append({**base, "kind": "turn" if start is not None else "summary", "start_s": start,
                    "at": clock(start) if start is not None else ""})
    if out:
        # a meeting cited both with and without a time: the timed buttons are enough
        timed = {s["meeting_id"] for s in out if s["start_s"] is not None}
        return [s for s in out if s["start_s"] is not None or s["meeting_id"] not in timed][:8]
    first: dict[str, dict[str, Any]] = {}
    for s in read:
        cur = first.get(s["meeting_id"])
        if cur is None or (cur["start_s"] is None and s["start_s"] is not None):
            first[s["meeting_id"]] = s
    return list(first.values())[:5]
