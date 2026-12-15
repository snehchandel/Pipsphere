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
things get got go going went like also there's what's who's mention mentions mentioned mentioning saying talking
speaking spoke""".split())
# "there" is left out: "were there any ..." is a new question (the meeting a chat named carries anyway, ADR-070)
FOLLOW = set("it its that this those these they them he she him her his then which one ones".split())
OUTCOME = re.compile(r"\b(take ?aways?|outcomes?|decid\w*|decisions?|agreed?|agreements?|action items?|actions?|"
                     r"to-?dos?|next steps?|follow[- ]?ups?|summar\w*|recap|overview|highlights?|key points?|"
                     r"conclu\w*|owners?|deadlines?|due|open questions?|happened|status)\b", re.I)
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]
# "the last meeting", "my latest 1:1", "the previous Orbit weekly", "the last 3 meetings", "last call about pricing"
RECENT = re.compile(
    r"\b(?:last|latest|most recent|newest|previous|recent)\s+(?!(?:week|month|year)\b|(?:week|month|year)'s\b)"
    r"(?:(\d{1,2}|two|three|four|five)\s+)?"
    r"((?:[\w&'-]+\s+){0,3}?)"
    r"(meetings?|calls?|syncs?|1\s?(?:on|:)\s?1s?|one[- ]on[- ]ones?|check[- ]?ins?|stand-?ups?|sessions?|reviews?"
    r"|weeklies|weekly)\b"
    r"(?:\s+(?:about|on|for|regarding|called|named)\s+((?:[\w&'-]+\s*){1,3}))?", re.I)
# the words of a date, cut from the search words once dates_asked() has turned them into a range
DATE_TEXT = re.compile(
    r"\b(?:20\d\d-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{1,2}(?:st|nd|rd|th)|today|yesterday|"
    r"(?:this|last) (?:week|month)|last \d{1,2} days|20\d\d|"
    + "|".join(rf"{n}|{n[:3]}" for n in MONTHS + WEEKDAYS) + r"|sept|tues|thurs)(?:'s|\.)?\b", re.I)
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5}
RECENT_PLURAL = 3          # "the last meetings" with no number

ASK_PROMPT = """You answer questions about the user's meetings using ONLY the material below. Each meeting starts
with a "## Meeting title" line; its notes come first, then transcript lines "[mm:ss] Speaker: words".
Cite every fact as [Meeting title @ mm:ss] using the time of the transcript line, or [Meeting title] for a fact
from the notes. Use the meeting title exactly as written after "##". If the material does not contain the answer,
say so in one sentence - never guess. Meetings are listed oldest first: when they disagree, the most recent one is
the current state - say what changed. An item marked "(replaced later ...)" is no longer current. Say who said
what. Keep it to a short paragraph or a short list (about 4-8 sentences), unless the question asks for more (a full
list, a recap). Plain text, no markdown headings."""
# "in detail", "explain", "tell me more" (ADR-070): longer answer, wider passages, the discussion laid out
ASK_PROMPT_DETAIL = ASK_PROMPT.replace(
    """Say who said
what. Keep it to a short paragraph or a short list (about 4-8 sentences), unless the question asks for more (a full
list, a recap).""",
    """The question asks
for detail: explain the discussion in the order it happened - who raised the point and why, what others said in
reply, the numbers, reasons and examples given, and what was decided or left open. Use several short paragraphs or a
list, one cited point at a time; quote a few words when the exact wording matters. Only what the material holds -
never pad.""")
DETAIL = re.compile(r"\b(?:in detail|detailed|details|more detail|elaborate|explain\w*|expand on|walk me through|in depth|"
                    r"deep dive|tell me more|more about|more info\w*|full picture|what exactly|everything (?:that )?was said|"
                    r"the whole (?:discussion|conversation))\b", re.I)
# a question that leaves the meeting named earlier in the chat (ADR-070): "across all meetings", "in other calls"
WIDEN = re.compile(r"\b(?:all|every|any|other|each|another|different)\s+(?:of\s+(?:my|our|the)\s+)?(?:meetings?|calls?)\b|"
                   r"\bacross\b|\belsewhere\b|\banywhere\b|\bin general\b", re.I)

# local AI: one fixed context size for every question, so Ollama keeps the model loaded between questions (a new
# num_ctx reloads it) and the KV cache of the material can be reused by a follow-up
ASK_CTX = 8192
ANSWER_TOKENS = 800        # room for the answer (num_predict)
ANSWER_TOKENS_DETAIL = 1600  # ... when the question asks for detail (DETAIL)
MARGIN = 0.06              # of the context: chat template, tokenizer surprises
CHARS_PER_TOKEN = 3.0      # pessimistic for English transcripts (measured 3.3-4.4); other scripts count 1 per char
HISTORY_TURNS = 4          # earlier questions + answers sent with a follow-up
HISTORY_ANSWER_CHARS = 900
HISTORY_SHARE = 0.2        # the conversation so far takes at most this share of the room
MAX_MEETINGS = 5           # routed meetings whose notes and passages may be read
WINDOW_CHARS = 900         # a passage: the matching turn grown with its neighbours up to about this size
NEIGHBOURS = 3             # ... and at most this many turns on each side
WINDOW_CHARS_DETAIL = 2000  # a detailed question reads more of the talk around each match
NEIGHBOURS_DETAIL = 6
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


def prompt_budget(num_ctx: int, answer_tokens: int = ANSWER_TOKENS) -> int:
    """Tokens the whole prompt (instructions + material + conversation + question) may use."""
    return num_ctx - answer_tokens - int(num_ctx * MARGIN)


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
    if d := written_date(q, today):
        return d, d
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
    return None


def _day(year: int | None, month: int, day: int, today: date) -> date | None:
    """A written date; with no year, the last one on or before today."""
    try:
        d = date(year or today.year, month, day)
    except ValueError:
        return None
    if year is None and d > today:
        d = d.replace(year=d.year - 1)
    return d


def written_date(q: str, today: date) -> date | None:
    """A date written out in a (lower-case) question: "2026-12-10", "12/10" (month first), "dec 10th",
    "december 10, 2026", "10th of december". Month names match whole or as their 3-letter (4 for sept) short
    form, so "maybe 2" or "marco 10" are not dates."""
    if m := re.search(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b", q):
        return _day(int(m.group(1)), int(m.group(2)), int(m.group(3)), today)
    if m := re.search(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\d/])", q):
        y = m.group(3)
        year = (2000 + int(y) if len(y) == 2 else int(y)) if y else None
        return _day(year, int(m.group(1)), int(m.group(2)), today)
    ordinal = r"(\d{1,2})(?:st|nd|rd|th)?"
    for i, name in enumerate(MONTHS):
        mon = rf"(?:{name}|{name[:3]}\.?{'|sept' if name == 'september' else ''})"
        if m := re.search(rf"\b{mon} {ordinal}\b(?:,? (20\d\d)\b)?", q):
            return _day(int(m.group(2)) if m.group(2) else None, i + 1, int(m.group(1)), today)
        if m := re.search(rf"\b{ordinal} (?:of )?{mon}\b(?:,? (20\d\d)\b)?", q):
            return _day(int(m.group(2)) if m.group(2) else None, i + 1, int(m.group(1)), today)
    return None


def chat_scope(earlier: History, pool: list[dict[str, Any]]) -> tuple[list[str], Focus | None]:
    """The meeting(s) this chat is about (ADR-070): the newest earlier question that named one - by title, "the last
    meeting" or an @mention - whatever words the questions after it use. A question that widened the search ("across
    all meetings") or named dates ends the carry."""
    for h in reversed(earlier):
        q = str(h.get("question") or "")
        if WIDEN.search(q):
            return [], None
        mentioned = mentions_in(q, pool)
        plain = strip_mentions(q, mentioned[2])
        titled = mentioned[1] or titles_asked(plain, pool)
        focus = focus_asked(plain)
        if titled or focus:
            return titled, focus
        if DATE_TEXT.search(plain):
            return [], None
    return [], None


def follow_up(question: str) -> bool:
    """A question that leans on the one before ("and who owns that?")."""
    toks = re.findall(r"[\w']+", question.lower())
    return len(words(question)) < 2 or any(t in FOLLOW for t in toks) or question.lower().lstrip().startswith("and ")


# ---- which meeting and whose words: settled without a model (ADR-066) ------------------------------------------
class Focus:
    """ "The last meeting" in a question: how many of the newest meetings, and the words that name which kind
    ("the last *Orbit* meeting", "the last call *about pricing*")."""

    def __init__(self, count: int, qualifiers: list[str], span: tuple[int, int]) -> None:
        self.count = count
        self.qualifiers = qualifiers
        self.span = span  # where the phrase sits in the question (cut from the search words)


def focus_asked(question: str) -> Focus | None:
    m = RECENT.search(question)
    if not m:
        return None
    num, before, noun, after = m.group(1), m.group(2) or "", m.group(3).lower(), m.group(4) or ""
    if num:
        count = int(num) if num.isdigit() else NUMBER_WORDS[num.lower()]
    else:
        count = RECENT_PLURAL if noun.endswith("s") else 1
    quals = [w for w in words(f"{before} {after}") if not w.endswith("'s")]
    return Focus(max(1, min(count, MAX_MEETINGS)), quals, (m.start(), m.start(3) + len(m.group(3))))


def _name_tokens(name: str) -> list[str]:
    return re.findall(r"[\w']+", name.lower())


def _near(typed: str, target: str) -> bool:
    """A typo of `target`: 4+ letters, the same first letter, at most 1 edit (2 from 7 letters), not the word itself."""
    if len(typed) < 4 or typed == target or typed[0] != target[0]:
        return False
    limit = 1 if len(typed) < 7 else 2
    return _edit_distance(typed, target, limit) <= limit


def people_asked(question: str, pool: list[dict[str, Any]], not_names: set[str] | None = None,
                 known: Callable[[str], bool] | None = None, fixes: list[tuple[str, str]] | None = None) -> list[str]:
    """Speakers the question names ("what did Sam say", "Sam's point"), matched by their first name against the
    speakers of the meetings in reach. Generic labels ("Speaker 2") and common words are never names here, and a
    first name that is also a word of a title or "last ... meeting" the question names (`not_names`: "the last
    Orbit meeting" vs a speaker "Orbit video") counts only when the question holds the speaker's whole name."""
    toks = {re.sub(r"'s$", "", t) for t in re.findall(r"[\w']+", question.lower())}
    taken = not_names or set()
    out: list[str] = []
    for m in pool:
        for name in m.get("speaker_names") or []:
            parts = _name_tokens(str(name))
            first = parts[0] if parts else ""
            if first in taken and not all(t in toks for t in parts):
                continue
            if (len(first) > 1 and first in toks and first != "speaker" and not first.isdigit() and first not in STOP
                    and first not in MONTHS and first not in WEEKDAYS and name not in out):
                out.append(str(name))
    if known is None:
        return out
    # a misspelled first name ("stve", "marnia", ADR-068): a question word no meeting holds that is one typo from
    # exactly one speaker's first name. Two names equally near: no guess.
    firsts: dict[str, list[str]] = {}
    for m in pool:
        for name in m.get("speaker_names") or []:
            parts = _name_tokens(str(name))
            if parts and parts[0] != "speaker" and parts[0] not in taken and not parts[0].isdigit():
                firsts.setdefault(parts[0], [])
                if str(name) not in firsts[parts[0]]:
                    firsts[parts[0]].append(str(name))
    for t in sorted(toks):
        if (t in firsts or t in STOP or t in MONTHS or t in WEEKDAYS or not t.isalpha() or len(t) < 4
                or known(t)):
            continue
        near = [f for f in firsts if _near(t, f)]
        if len(near) == 1:
            names = [n for n in firsts[near[0]] if n not in out]
            out += names
            if names and fixes is not None:
                fixes.append((t, names[0].split()[0]))
    return out


# ---- @mentions: a person or a meeting picked from the list the app shows after "@" (ADR-067) ------------------
def mention_people(pool: list[dict[str, Any]]) -> list[str]:
    """Every speaker name a question may @mention (not the "Speaker 2" placeholders), most meetings first."""
    count: dict[str, int] = {}
    for m in pool:
        for name in dict.fromkeys(str(n) for n in m.get("speaker_names") or []):
            if name.strip() and not re.fullmatch(r"speaker \d+", name.strip().lower()):
                count[name] = count.get(name, 0) + 1
    return sorted(count, key=lambda n: (-count[n], n.lower()))


def mention_label(m: dict[str, Any]) -> str:
    """How one meeting is @mentioned: its title and recorded date ("Weekly sync (2026-11-24)")."""
    return f"{' '.join(str(m.get('title') or 'Meeting').split())} ({_date_of(m)})"


def mentions_in(question: str, pool: list[dict[str, Any]]) -> tuple[list[str], list[str], list[tuple[int, int]]]:
    """The @mentions a question holds, matched exactly (case aside) against the speakers and meeting titles in
    reach, the longest name first: (people, meeting ids, where each mention sits). "@Title (date)" is that day's
    meeting(s) with that title; "@Title" alone is every meeting with that title (a series). Deterministic: no
    model and no guessing; an "@" followed by nothing known is left as text."""
    low = question.lower()
    names = [(n.lower(), "person", n) for n in mention_people(pool)]
    titles = {" ".join(str(m.get("title") or "").split()).lower() for m in pool}
    names += [(t, "meeting", t) for t in titles if t]
    names.sort(key=lambda x: -len(x[0]))
    people: list[str] = []
    meetings: list[str] = []
    spans: list[tuple[int, int]] = []
    for at in [i for i, ch in enumerate(question) if ch == "@"]:
        rest = low[at + 1:]
        for key, kind, value in names:
            end = at + 1 + len(key)
            if not rest.startswith(key) or (end < len(low) and (low[end].isalnum() or low[end] == "_")):
                continue
            if kind == "person":
                if value not in people:
                    people.append(value)
            else:
                same = [m for m in pool if " ".join(str(m.get("title") or "").split()).lower() == key]
                if d := re.match(r"\s*\((\d{4}-\d{2}-\d{2})\)", question[end:]):
                    on_day = [m for m in same if _date_of(m) == d.group(1)]
                    if on_day:
                        same, end = on_day, end + d.end()
                meetings += [m["id"] for m in same if m["id"] not in meetings]
            spans.append((at, end))
            break
    return people, meetings, spans


def strip_mentions(question: str, spans: list[tuple[int, int]]) -> str:
    for a, b in sorted(spans, reverse=True):
        question = question[:a] + " " + question[b:]
    return question


def _speaks(m: dict[str, Any], people: list[str]) -> bool:
    names = m.get("speaker_names")
    if names is None:
        names = [sp["name"] for sp in m.get("speakers") or []]
    return bool(set(names) & set(people))


def _edit_distance(a: str, b: str, limit: int) -> int:
    """Optimal string alignment distance (a swap of two letters counts once), stopping early past `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def spelling_fix(repo: MeetingRepo, word: str) -> str | None:
    """The indexed word nearest to a question word the index does not hold ("vermnot" -> "vermont"), or
    None. Only words of 5+ letters, at most 1 edit (2 from 8 letters), same first letter; ties go to the word more
    rows hold. Deterministic: no model, the index's own vocabulary."""
    if len(word) < 5 or not word.isalpha() or repo.has_term(word):
        return None
    limit = 1 if len(word) < 8 else 2
    best: tuple[int, int, str] | None = None
    for term, rows in repo.terms_from(word[0]):
        if len(term) < 4 or not term.isalpha():
            continue
        d = _edit_distance(word, term, limit)
        if d <= limit and (best is None or (d, -rows, term) < best):
            best = (d, -rows, term)
    return best[2] if best else None


def _title_words(title: str) -> list[str]:
    return [w for w in re.findall(r"[\w']+", title.lower()) if len(w) > 1 and w not in STOP]


def titles_asked(question: str, pool: list[dict[str, Any]], fixes: list[tuple[str, str]] | None = None) -> list[str]:
    """Meetings the question names by title ("in the Orbit Weekly Sync", "the Atlas 2.0 reporting
    requirements call"): every word of the title (2 or more, stop words aside; plurals and small endings forgiven)
    is in the question. Only the most specific titles win: "Orbit weekly" beats "Orbit" when both match. Meetings
    sharing a title (a series) all match. Newest first. A title word may be misspelled ("Orbit Weekley Sync",
    ADR-068) when the other title words are right: each typo goes to `fixes` as (typed, title word)."""
    typed = list(dict.fromkeys(re.findall(r"[\w']+", question.lower())))
    asked = {_stem(w) for w in typed}
    hits: list[tuple[int, str, list[tuple[str, str]]]] = []
    for m in pool:
        tw = _title_words(str(m.get("title") or ""))
        if len(tw) < 2:
            continue
        mine: list[tuple[str, str]] = []
        for w in tw:
            if _stem(w) in asked:
                continue
            near = [q for q in typed if len(w) >= 4 and _near(q, w)]
            if not near:
                break
            mine.append((near[0], w))
        else:
            if len(mine) * 2 < len(tw) or not mine:  # at most half the words misspelled
                hits.append((len(tw), m["id"], mine))
    most = max((n for n, _, _ in hits), default=0)
    best = [(mid, mine) for n, mid, mine in hits if n == most]
    if fixes is not None:
        for _, mine in best:
            fixes += [f for f in mine if f not in fixes]
    return [mid for mid, _ in best]


def search_text(repo: MeetingRepo, question: str, people: list[str], focus: Focus | None,
                aliases: Aliases | None = None, drop: list[str] | None = None, dated: bool = False,
                fixes: list[tuple[str, str]] | None = None) -> str:
    """The question as searched: "the last meeting" and the named speakers' first names cut out (a name finds the
    meetings that *mention* someone, not what they said: their own lines are picked by speaker instead), and a
    word the index does not hold replaced by the nearest one it does."""
    text = question
    if focus is not None:
        a, b = focus.span
        text = text[:a] + " " + text[b:]
    for name in people:
        first = _name_tokens(name)[0]
        text = re.sub(rf"\b{re.escape(first)}('s)?\b", " ", text, flags=re.I)
    for w in drop or []:  # the words of a title the question named: the meeting is already chosen by them
        text = re.sub(rf"\b{re.escape(_stem(w))}[\w']*", " ", text, flags=re.I)
    if dated:
        text = DATE_TEXT.sub(" ", text)
    al = aliases or DEFAULT_ALIASES
    in_alias = {w for g, _, _ in al.find(text) for w in al.searchable(g)}
    for w in words(text):
        if w in in_alias:
            continue
        fixed = spelling_fix(repo, w)
        if fixed and fixes is not None:
            fixes.append((w, fixed))
        if fixed:
            text = re.sub(rf"\b{re.escape(w)}\b", fixed, text, flags=re.I)  # the word as typed matched nothing
    return " ".join(text.split())


def pick_recent(pool: list[dict[str, Any]], allowed: set[str], focus: Focus, people: list[str]) -> list[str]:
    """The meetings "the last meeting" means: the newest ones (pool is newest first) with a transcript or notes,
    those the named people spoke in when there are any, and those whose title holds the qualifying words when any
    title does. Never an empty answer while there is a meeting."""
    cands = [m for m in pool if m["id"] in allowed and (m.get("segment_count") or m.get("has_summary"))]
    if people:
        cands = [m for m in cands if _speaks(m, people)] or cands
    quals = [w for w in focus.qualifiers if any(_stem(w) in str(m["title"]).lower() for m in cands)]
    if quals:
        cands = [m for m in cands if all(_stem(w) in str(m["title"]).lower() for w in quals)] or cands
    return [m["id"] for m in cands[: focus.count]]


def _person_hits(repo: MeetingRepo, m: dict[str, Any], people: list[str], limit: int = 8) -> list[dict[str, Any]]:
    """The named people's own longest turns in a meeting, as weak hits (word matches rank above them)."""
    names = {sp["key"]: sp["name"] for sp in m["speakers"]}
    turns = [(t, x) for n, t, x in speaker_turns(repo.segments(m["id"]), names) if n in people]
    turns.sort(key=lambda tx: -len(tx[1]))
    return [{"start_s": t, "gain": 0.04} for t, _ in turns[:limit]]


def _spread_hits(repo: MeetingRepo, m: dict[str, Any], limit: int = 12) -> list[dict[str, Any]]:
    """Turns spread evenly through a meeting: what to read of a pinned meeting when no word points anywhere."""
    names = {sp["key"]: sp["name"] for sp in m["speakers"]}
    starts = [t for _, t, _ in speaker_turns(repo.segments(m["id"]), names)]
    if not starts:
        return []
    step = max(1, len(starts) // limit)
    return [{"start_s": t, "gain": 0.03 - i * 0.001} for i, t in enumerate(starts[::step][:limit])]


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
        self.focus: list[str] = []                       # "the last meeting": the meetings it means (ADR-066)
        self.people: list[str] = []                      # speakers the question names
        self.titled: list[str] = []                      # meetings the question names by title
        self.span: tuple[date, date] | None = None       # the date range the question names
        self.corrections: list[dict[str, str]] = []      # typos read as something else (ADR-068), shown to the user
        self.carried = False                             # the meetings come from earlier in the chat (ADR-070)
        self.detail = False                              # the question asks for detail (DETAIL)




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
    earlier = [h for h in (history or []) if str(h.get("question") or "").strip()]
    leans = bool(earlier) and follow_up(question)
    # @mentions picked from the app's list are exact: they decide the people and meetings, and a follow-up without
    # its own keeps the ones before (ADR-067). The rest of the question is read without them.
    m_people, m_meetings, m_spans = mentions_in(question, pool)
    plain = strip_mentions(question, m_spans)
    if leans and not (m_people or m_meetings):
        m_people, m_meetings, _ = mentions_in(str(earlier[-1]["question"]), pool)
    span = dates_asked(plain, today)
    in_span = {m["id"] for m in pool if span and (d := _meeting_date(m)) and span[0] <= d <= span[1]}
    allowed = in_span if span else {m["id"] for m in pool}

    # settled before any search (ADR-066): "the last meeting" pins the meetings it means, and a named speaker's
    # lines are found by speaker, not by their name in the text; a follow-up keeps both from the question before
    def not_names(q: str, f: Focus | None, t: list[str]) -> set[str]:
        return set(f.qualifiers if f else []) | {w for m in pool if m["id"] in t for w in _title_words(str(m["title"]))}

    focus = focus_asked(plain)
    fix_titles: list[tuple[str, str]] = []
    fix_people: list[tuple[str, str]] = []
    titled = m_meetings or titles_asked(plain, pool, fix_titles)
    r.detail = bool(DETAIL.search(plain))
    # a meeting named earlier in the chat stays the subject until a question names another, dates, or widens
    if earlier and not (titled or focus or span or WIDEN.search(plain)):
        c_titled, c_focus = chat_scope(earlier, pool)
        if c_titled or c_focus:
            titled, focus, r.carried = c_titled, c_focus, True
    r.people = list(dict.fromkeys(m_people + people_asked(plain, pool, not_names(plain, focus, titled),
                                                          known=repo.has_term, fixes=fix_people)))
    if leans:
        before = str(earlier[-1]["question"])
        f_before, t_before = focus_asked(before), titles_asked(before, pool)
        focus = focus or (f_before if not span else None)
        r.people = r.people or people_asked(before, pool, not_names(before, f_before, t_before))
        titled = titled or t_before
    if m_people and not titled and focus is None:  # "@Sam": only the meetings Sam spoke in (when there are any)
        spoke = {m["id"] for m in pool if m["id"] in allowed and _speaks(m, m_people)}
        allowed = spoke or allowed
    r.span = span
    if titled:  # a named title beats a date that disagrees with it (the date may be the day in another zone)
        r.titled = [mid for mid in titled if mid in allowed] or titled
        allowed = set(r.titled)
    if focus is not None:
        r.focus = pick_recent(pool, allowed, focus, r.people)
        if r.focus:
            allowed = set(r.focus)

    # route: the question's words, then (for a follow-up) the earlier questions' words at half weight
    drop = sorted({w for mid in r.titled for m in pool if m["id"] == mid for w in _title_words(str(m["title"]))})

    typos = [t for t, _ in fix_people + fix_titles]
    fix_words: list[tuple[str, str]] = []

    def cleaned(q: str, fixes: list[tuple[str, str]] | None = None) -> str:
        q = strip_mentions(q, mentions_in(q, pool)[2])
        for t in typos:  # a misspelled name or title word already chose a person or meeting
            q = re.sub(rf"\b{re.escape(t)}('s)?\b", " ", q, flags=re.I)
        return search_text(repo, q, r.people, focus_asked(q), aliases, drop, dated=dates_asked(q, today) is not None,
                           fixes=fixes)

    asked = [(cleaned(question, fix_words), 1.0)]
    seen_typos: set[str] = set()
    for kind, fx in (("person", fix_people), ("meeting", fix_titles), ("word", fix_words)):
        for typed_w, used in fx:
            if typed_w not in seen_typos:
                seen_typos.add(typed_w)
                r.corrections.append({"typed": typed_w, "used": used, "kind": kind})
    if leans:
        asked += [(cleaned(str(h["question"])), 0.5) for h in reversed(earlier[-2:])]
    score: dict[str, float] = {}
    for i, (q, w) in enumerate(asked):
        for mid, v in _meeting_scores(repo, q, meeting_id, aliases).items():
            if mid in allowed:
                score[mid] = score.get(mid, 0.0) + w * v
                r.found = r.found or i == 0
    if r.people:  # meetings the named people spoke in come first
        spoke = {m["id"] for m in pool if _speaks(m, r.people)}
        score = {mid: v * (1.5 if mid in spoke else 1.0) for mid, v in score.items()}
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
    if span and not score and not r.titled:
        score = dict.fromkeys(in_span, 0.1)
    if r.titled and not score:  # the named meeting(s), newest first, whatever their words
        score = {mid: 0.1 * (MAX_MEETINGS - i) for i, mid in enumerate(r.titled[:MAX_MEETINGS])}
        r.found = True
    if r.focus:  # the meetings "the last meeting" means are read whatever their words
        score = {mid: score.get(mid, 0.0) + 1.0 - i * 0.01 for i, mid in enumerate(r.focus)}
        r.found = True
    if not score:
        mine = [m for m in pool if m["id"] in allowed and m.get("has_summary")]
        if r.people:
            mine = [m for m in mine if _speaks(m, r.people)] or mine
        recent = [m["id"] for m in mine][:RECENT_FALLBACK]
        score = {mid: 0.1 * (RECENT_FALLBACK - i) for i, mid in enumerate(recent)}  # repo.list() is newest first
        r.fallback = bool(score) and not r.outcome
    if not score:
        return r
    ranked = sorted(score, key=lambda mid: (-score[mid], newest.get(mid, 1 << 30)))[:max_meetings]
    # one link away: the same series or a shared topic, after the meetings that matched (cards only)
    r.links = links if links is not None else links_mod.build(repo.all_with_summaries())
    if not r.fallback and not r.focus and not r.titled and len(ranked) < max_meetings:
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
                h["gain"] *= w * (2.0 if h.get("speaker") in r.people else 1.0)
                hits.append(h)
        if r.people and (m["id"] in r.focus or len(hits) < 3):
            hits += _person_hits(repo, m, r.people)
        if not hits and (m["id"] in r.focus or m["id"] in r.titled):
            hits = _spread_hits(repo, m)
        mine = [h for h in vec if h["meeting_id"] == m["id"] and h.get("kind") == "turn"]
        if mine:  # passages by words and by meaning, fused by rank
            hits.sort(key=lambda h: -float(h.get("gain") or 0.0))
            for rank, h in enumerate(hits):
                h["gain"] = 1.0 / (RRF_K + rank + 1)
            mine.sort(key=lambda h: -float(h.get("score") or 0.0))
            hits += [{"start_s": float(h["start_s"]), "gain": 1.0 / (RRF_K + rank + 1)} for rank, h in enumerate(mine)]
        r.windows[m["id"]] = _windows(repo, m, hits, terms, *((WINDOW_CHARS_DETAIL, NEIGHBOURS_DETAIL) if r.detail
                                                                 else (WINDOW_CHARS, NEIGHBOURS)))
    return r


def _cut(text: str, terms: list[str]) -> str:
    """A long turn cut to TURN_CHARS around the first of the question's words it holds (from its start when the
    word is near the start or absent): a 2-minute monologue must not lose the one sentence that answers."""
    if len(text) <= TURN_CHARS:
        return text
    low = text.lower()
    found = [i for t in terms if t and (i := low.find(t)) >= 0]
    pos = min(found) if found else 0
    if pos < TURN_CHARS * 2 // 3:
        return text[:TURN_CHARS].rsplit(" ", 1)[0] + " …"
    start = text.find(" ", max(0, pos - TURN_CHARS // 3)) + 1
    piece = text[start:start + TURN_CHARS]
    return "… " + (piece.rsplit(" ", 1)[0] + " …" if start + TURN_CHARS < len(text) else piece)


def _windows(repo: MeetingRepo, m: dict[str, Any], hits: list[dict[str, Any]], terms: list[str],
             window_chars: int = WINDOW_CHARS, neighbours: int = NEIGHBOURS) -> list[dict[str, Any]]:
    """Each matching turn grown into a passage (up to `neighbours` turns each side and about `window_chars`), a turn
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
        for _ in range(neighbours):
            if lo > 0 and lo - 1 not in taken and total + size[lo - 1] <= window_chars:
                lo -= 1
                total += size[lo]
            if hi < len(turns) - 1 and hi + 1 not in taken and total + size[hi + 1] <= window_chars:
                hi += 1
                total += size[hi]
        taken.update(range(lo, hi + 1))
        text = "\n".join(f"[{clock(turns[k][1])}] {turns[k][0]}: {_cut(turns[k][2], terms)}" for k in range(lo, hi + 1))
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


def hints(r: Retrieval) -> str:
    """What was settled before the search, told to the model in one or two lines (empty if nothing was)."""
    out = []
    pinned = [m for m in r.meetings if m["id"] in r.focus]
    subject = "This conversation" if r.carried else "The question"
    if pinned:
        which = "the most recent meeting" if len(pinned) == 1 else f"the {len(pinned)} most recent meetings"
        who = f" with {', '.join(r.people)}" if r.people else ""
        named = "; ".join(f'"{r.labels[m["id"]]}" recorded {_date_of(m)}' for m in pinned)
        out.append(f"({subject} is about {which}{who}: {named}. Answer from it.)")
    elif r.titled:
        named = "; ".join(f'"{r.labels[m["id"]]}" recorded {_date_of(m)}' for m in r.meetings if m["id"] in r.titled)
        these = "this meeting" if len(r.titled) == 1 else "these meetings"
        verb = "is about" if r.carried else "names"
        out.append(f"({subject} {verb} {these}: {named}. Answer from {'it' if len(r.titled) == 1 else 'them'}.)")
    elif r.span and r.meetings:
        a, b = r.span
        when = f"on {a.isoformat()}" if a == b else f"between {a.isoformat()} and {b.isoformat()}"
        out.append(f"(The question is about meetings recorded {when}.)")
    if r.people:
        out.append(f"(The question asks about {', '.join(r.people)}: each transcript line starts with its speaker's "
                   "name - their own lines answer it; a line where someone else speaks is not theirs.)")
    return "\n".join(out) + "\n\n" if out else ""


def system_prompt(r: Retrieval) -> str:
    return ASK_PROMPT_DETAIL if r.detail else ASK_PROMPT


def answer_tokens(r: Retrieval) -> int:
    return ANSWER_TOKENS_DETAIL if r.detail else ANSWER_TOKENS


def scope_of(r: Retrieval) -> dict[str, Any]:
    """What the answer was limited to, for the app to show (ADR-070): the meetings a question or the chat named."""
    ids = r.focus or r.titled
    return {"meetings": [r.labels.get(m["id"], m["title"]) for m in r.meetings if m["id"] in ids],
            "carried": r.carried, "detail": r.detail}


def build_prompt(r: Retrieval, question: str, history: History | None, num_ctx: int = ASK_CTX,
                 system: str | None = None) -> tuple[str, list[dict[str, Any]], int]:
    """(user message, sources read, tokens of the whole prompt) - never more than prompt_budget(num_ctx).

    Units are taken best first (best meeting's card, its best passage, the next meeting's card ...) while they fit;
    then laid out meetings oldest first, card before passages in time order (a stable prefix for the KV cache)."""
    system = system or system_prompt(r)
    budget = prompt_budget(num_ctx, answer_tokens(r))
    tail = f"Question: {question}"
    earlier = history_block(history, int(budget * HISTORY_SHARE))
    fixed = (est_tokens(system) + est_tokens("Material:\n\n\n") + est_tokens(earlier) + est_tokens(tail) + 8
             + (est_tokens(FALLBACK_NOTE) + 2 if r.fallback else 0) + est_tokens(hints(r)))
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
    # what was settled before the search goes after the material (a stable prefix for the KV cache), by the question
    user = head + "\n\n".join(blocks) + "\n\n" + hints(r) + earlier + tail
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
    system, extra = system_prompt(r), ({"max_out": ANSWER_TOKENS_DETAIL} if r.detail else {})
    try:
        answer = llm(system, user, **extra)
    except LocalAIError as e:
        if "context" not in str(e).lower():
            raise
        # Ollama had less room than asked for (another model loaded, a server-side limit): half the room, once
        user, read, tokens = build_prompt(r, question, history, num_ctx // 2)
        answer = llm(system, user, **extra)
    return {"answer": answer, "sources": cited_sources(repo, answer, read), "context_chars": len(user),
            "prompt_tokens": tokens, "meetings_read": len({s["meeting_id"] for s in read}),
            "fallback": r.fallback, "related": len(r.related), "corrections": r.corrections, "scope": scope_of(r)}


def gather_full(repo: MeetingRepo, question: str, history: History | None = None, meeting_id: str | None = None,
                today: date | None = None, limit_chars: int = KIMI_CHARS, found: dict[str, Any] | None = None,
                **find: Any) -> tuple[str, list[dict[str, Any]]]:
    """Kimi: the routed meetings' notes and whole transcripts (no passage picking), best first up to `limit_chars`,
    laid out oldest first. Meetings read only as the newest (nothing matched) or as neighbours: notes only."""
    r = retrieve(repo, question, history, meeting_id, today, max_meetings=KIMI_MEETINGS, **find)
    if found is not None:
        found["corrections"] = r.corrections
        found["system"] = system_prompt(r)
        found["scope"] = scope_of(r)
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
    material = (FALLBACK_NOTE + "\n\n" if r.fallback else "") + "\n\n".join(b for _, b in blocks)
    return material + ("\n\n" + hints(r).rstrip() if hints(r) else ""), sources


def ask_full(repo: MeetingRepo, llm: TextLLM, question: str, history: History | None = None,
             meeting_id: str | None = None, today: date | None = None, **find: Any) -> dict[str, Any]:
    """Kimi: the whole relevant meetings in one call (its context window holds them)."""
    found: dict[str, Any] = {}
    material, read = gather_full(repo, question, history, meeting_id, today, found=found, **find)
    if not read:
        return {"answer": NOT_FOUND, "sources": [], "context_chars": 0, "prompt_tokens": 0}
    user = f"Material:\n{material}\n\n{history_block(history)}Question: {question}"
    system = str(found.get("system") or ASK_PROMPT)
    answer = llm(system, user)
    return {"answer": answer, "sources": cited_sources(repo, answer, read), "context_chars": len(user),
            "prompt_tokens": est_tokens(system) + est_tokens(user), "meetings_read": len(read),
            "corrections": found.get("corrections", []), "scope": found.get("scope")}


# ---- citations -> source buttons ---------------------------------------------------------------------------------
CITE = re.compile(r"\[([^\[\]@]{2,120}?)(?:\s*@\s*(\d{1,2}:\d{2}(?::\d{2})?))?\]")
BARE = re.compile(r"\[(\d{1,2}:\d{2}(?::\d{2})?)\]")  # "[00:45]": a small model leaving the title out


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
    cites = CITE.findall(answer)
    if len({s["meeting_id"] for s in read}) == 1:  # one meeting read: a bare time can only be in it (ADR-066)
        only = str(read[0].get("label") or read[0]["title"])
        cites = [(only, at) for at in BARE.findall(answer)] + cites
    for title, at in cites:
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
