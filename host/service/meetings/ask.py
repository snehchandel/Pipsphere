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
                     r"(?:needs?|have|has|got) to (?:work on|do)|"
                     r"to-?dos?|next steps?|follow[- ]?ups?|summar\w*|recap|overview|highlights?|key points?|"
                     r"conclu\w*|owners?|deadlines?|due|open questions?|happened|status)\b", re.I)
# words of the asking, not of the subject ("review the core items Sam needs to work on as part of Project Orbit"):
# left out of the search as long as another word remains, or they outvote the one word that matters
FILLER = set("review core key main item items need needs needed work working part parts list regarding related".split())
# speaker labels that are a recording played in the meeting, not a person: "Orbit video" must not turn the
# project's name into a speaker's first name (which is cut out of the search)
NOT_PERSON = set("video audio clip recording presentation webinar demo music narrator voiceover".split())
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
ONE_ON_ONE = re.compile(r"\b(?:1|one)[\s-]*(?:on|:)[\s-]*(?:1|one)(?:'?s)?\b", re.I)
# the user speaking in the question ("when did I say ..."): their own lines answer it
I_SAID = re.compile(r"\bi\s+(?:said|agreed|promised|mentioned|asked|told|committed|offered|explained|confirmed)\b|"
                    r"\bdid\s+i\s+(?:\w+\s+)?(?:say|agree|promise|mention|ask|tell|commit|offer|explain|confirm)\b", re.I)
# the words of a date, cut from the search words once dates_asked() has turned them into a range
DATE_TEXT = re.compile(
    r"\b(?:20\d\d-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?|\d{1,2}(?:st|nd|rd|th)|today|yesterday|"
    r"(?:this|last) (?:week|month)|last \d{1,2} days|20\d\d|"
    + "|".join(rf"{n}|{n[:3]}" for n in MONTHS + WEEKDAYS) + r"|sept|tues|thurs)(?:'s|\.)?\b", re.I)
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5}
RECENT_PLURAL = 3          # "the last meetings" with no number

ASK_PROMPT = """You answer questions about the user's meetings using ONLY the material below. Each meeting starts
with a "## Meeting title" line; its notes come first, then transcript lines "[mm:ss] Speaker: words".
- Answer the question itself in the first sentence. Then cover every part of it (what, who, when, why) with the
  specifics the material holds: numbers, dates, names, conditions and the reason given. If it asks for a list or for
  what someone must do, give every item that fits, one per line starting with "- ".
- Meetings are listed oldest first and lines in the order they were said. When something was proposed and then
  changed or corrected, the last word counts: give that as the answer. An item marked "(replaced later ...)" is no
  longer current.
- A meeting often covers several subjects: when the question names a project or subject, leave out items that are not
  about it, even from a meeting that mentions it. Never describe what a meeting does not say.
- Cite every fact as [Meeting title @ mm:ss] using the time of the transcript line, or [Meeting title] for a fact
  from the notes. Use the meeting title exactly as written after "##".
- Transcripts mishear names: a name that sounds like a speaker's name is that speaker.
- If the material does not contain the answer, say so in one sentence - never guess.
Keep it short: about 3-8 sentences or list items, unless the question asks for more. Plain text, no headings."""
# "in detail", "explain", "tell me more" (ADR-070): longer answer, wider passages, the discussion laid out
ASK_PROMPT_DETAIL = ASK_PROMPT.replace(
    "Keep it short: about 3-8 sentences or list items, unless the question asks for more.",
    """The question asks for detail: explain the discussion in the order it happened - who raised the point and why,
what others said in reply, the numbers, reasons and examples given, and what was decided or left open. Use several
short paragraphs or a list, one cited point at a time; quote a few words when the exact wording matters. Only what the
material holds - never pad.""")
DETAIL = re.compile(r"\b(?:in detail|detailed|details|more detail|elaborate|explain\w*|expand on|walk me through|in depth|"
                    r"deep dive|tell me more|more about|more info\w*|full picture|what exactly|everything (?:that )?was said|"
                    r"the whole (?:discussion|conversation))\b", re.I)
# a question that leaves the meeting named earlier in the chat (ADR-070): "across all meetings", "in other calls"
WIDEN = re.compile(r"\b(?:all|every|any|other|each|another|different)\s+(?:of\s+(?:my|our|the)\s+)?(?:meetings?|calls?)\b|"
                   r"\bacross\b|\belsewhere\b|\banywhere\b|\bin general\b", re.I)

# local AI: one fixed context size for every question, so Ollama keeps the model loaded between questions (a new
# num_ctx reloads it) and the KV cache of the material can be reused by a follow-up
ASK_CTX = 16384           # = local_ai.MAX_CTX, what summaries use too: 8 GB of VRAM holds it (ADR-075)
ANSWER_TOKENS = 800        # room for the answer (num_predict)
ANSWER_TOKENS_DETAIL = 1600  # ... when the question asks for detail (DETAIL)
MARGIN = 0.06              # of the context: chat template, tokenizer surprises
CHARS_PER_TOKEN = 3.0      # pessimistic for English transcripts (measured 3.3-4.4); other scripts count 1 per char
HISTORY_TURNS = 4          # earlier questions + answers sent with a follow-up
HISTORY_ANSWER_CHARS = 900
HISTORY_SHARE = 0.2        # the conversation so far takes at most this share of the room
MAX_MEETINGS = 8           # routed meetings whose notes and passages may be read
WINDOW_CHARS = 900         # a passage: the matching turn grown with its neighbours up to about this size
SERIES_MEETINGS = 10       # a question about a recurring meeting reads the notes of up to this many of its meetings
NEIGHBOURS = 3             # ... and at most this many turns on each side
WINDOW_CHARS_DETAIL = 2000  # a detailed question reads more of the talk around each match
NEIGHBOURS_DETAIL = 6
TURN_CHARS = 900           # one very long turn is cut (or, read whole, split) at about this length
CARD_CHARS = 1400          # one meeting's notes (more when the question asks for outcomes)
RECENT_FALLBACK = 5        # a question no word of which matches reads the newest summarised meetings' notes
RRF_K = 60                 # Reciprocal Rank Fusion constant (FTS5 ranks + vector ranks)
SUBJECT_HINT = 1.15        # the same for any other question: titles are a hint, the passages decide (ADR-075)
BEST_PASSAGES = 3          # the meetings holding this many closest passages are always read
SUBJECT_BOOST = 1.5        # "what must I do for X": the meeting must be about X, not just near it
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
    content = list(dict.fromkeys(w for w in out if len(w) > 1 and w not in STOP))
    return ([w for w in content if w not in FILLER] or content)[:12]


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
    if ONE_ON_ONE.fullmatch(noun):
        quals.append("1on1")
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
            if (first in taken or NOT_PERSON & set(parts[1:])) and not all(t in toks for t in parts):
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
            if (parts and parts[0] != "speaker" and parts[0] not in taken and not parts[0].isdigit()
                    and not NOT_PERSON & set(parts[1:])):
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


def one_on_one(text: str) -> str:
    """"1 on 1", "1:1", "one-on-ones" -> "1on1": otherwise single digits and "on" leave nothing to recognise."""
    return ONE_ON_ONE.sub("1on1", text)


def _title_words(title: str) -> list[str]:
    return [w for w in re.findall(r"[\w']+", one_on_one(title).lower()) if len(w) > 1 and w not in STOP]


def titles_asked(question: str, pool: list[dict[str, Any]], fixes: list[tuple[str, str]] | None = None,
                 me: str = "") -> list[str]:
    """Meetings the question names by title ("in the Orbit Weekly Sync", "the Atlas 2.0 reporting
    requirements call"): every word of the title (2 or more, stop words aside; plurals and small endings forgiven)
    is in the question. Only the most specific titles win: "Orbit weekly" beats "Orbit" when both match. Meetings
    sharing a title (a series) all match. Newest first. A title word may be misspelled ("Orbit Weekley Sync",
    ADR-068) when the other title words are right: each typo goes to `fixes` as (typed, title word). The user's own
    name (`me`) need not be said: "my 1 on 1 with Priya" names "Priya - Sam 1 on 1" when Sam asks."""
    typed = list(dict.fromkeys(re.findall(r"[\w']+", one_on_one(question).lower())))
    mine_words = set(_name_tokens(me))
    asked = {_stem(w) for w in typed}
    hits: list[tuple[int, str, list[tuple[str, str]]]] = []
    for m in pool:
        tw = _title_words(str(m.get("title") or ""))
        if "1on1" in tw:
            tw = [w for w in tw if w not in mine_words]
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
    name = {m["id"]: one_on_one(str(m["title"])).lower() for m in cands}
    quals = [w for w in focus.qualifiers if any(_stem(w) in t for t in name.values())]
    if quals:
        cands = [m for m in cands if all(_stem(w) in name[m["id"]] for w in quals)] or cands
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
        self.me = ""                                     # the user's name as a speaker: "I" in the question
        self.series = False                              # the question is about a recurring meeting: all its notes
        self.subject: list[str] = []                     # the question's words that name a title or topic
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
           aliases: Aliases | None = None, inside: set[str] | None = None) -> list[dict[str, Any]]:
    """Find (no AI; `inside`: only these meetings): every word first; if that finds nothing, any word. Best passages
    first, with date and time."""
    for any_word in (False, True):
        q = fts_query(question, any_word, aliases)
        if not q:
            return []
        hits = repo.search(q, limit if inside is None else 5000, meeting_id)
        if inside is not None:
            hits = [h for h in hits if h["meeting_id"] in inside][:limit]
        if hits:
            for h in hits:
                start = _local(h.pop("started_at"), h.pop("timezone"))
                h["date"] = start.strftime("%Y-%m-%d %H:%M") if start else ""
                h["at"] = clock(h["start_s"]) if h["kind"] == "turn" else ""
            return hits
    return []


def _about(pool: list[dict[str, Any]], text: str, links: links_mod.Links,
           aliases: Aliases | None) -> tuple[dict[str, float], list[str]]:
    """({meeting whose title or topics hold a word of the question: how telling that word is}, those words). A word
    one meeting's title has names it (1.0); one that many share says little; one most share, nothing."""
    names = {m["id"]: set(re.findall(r"[\w']+", " ".join([str(m["title"]), *links.subjects.get(m["id"], [])]).lower()))
             for m in pool}
    out: dict[str, float] = {}
    subject: list[str] = []
    for group in term_groups(text, aliases):
        hit = {mid for mid, have in names.items() if any(set(f.lower().split()) <= have for f in group)}
        if hit and len(hit) * 2 <= len(pool):
            for mid in hit:
                out[mid] = max(out.get(mid, 0.0), 1.0 / len(hit))
            subject.append(group[0])
    return out, subject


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
             scope: set[str] | None = None, me: str = "") -> Retrieval:
    """`scope`: only these meetings (a topic, person or series picked in the graph); `vectors`: search by meaning,
    fused with FTS5; `links`: series/subjects for neighbours and replaced items (built here when not given)."""
    r = Retrieval()
    r.me = me.strip()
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
    titled = m_meetings or titles_asked(plain, pool, fix_titles, me)
    if not titled and focus is None and "1on1" in one_on_one(plain):  # "my 1 on 1s": whoever they were with
        titled = [m["id"] for m in pool if "1on1" in _title_words(str(m["title"]))]
    r.detail = bool(DETAIL.search(plain))
    # a meeting named earlier in the chat stays the subject until a question names another, dates, or widens
    if earlier and not (titled or focus or span or WIDEN.search(plain)):
        c_titled, c_focus = chat_scope(earlier, pool)
        if c_titled or c_focus:
            titled, focus, r.carried = c_titled, c_focus, True
    r.people = list(dict.fromkeys(m_people + people_asked(plain, pool, not_names(plain, focus, titled),
                                                          known=repo.has_term, fixes=fix_people)))
    if r.me and I_SAID.search(plain) and not r.people:
        r.people = [r.me]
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
    r.links = links if links is not None else links_mod.build(repo.all_with_summaries())
    about, r.subject = _about(pool, asked[0][0], r.links, aliases)
    for mid, rare in about.items():
        if mid in score:  # up to SUBJECT_BOOST for a word only this title has
            score[mid] *= SUBJECT_BOOST if r.outcome else max(SUBJECT_HINT, 1.0 + (SUBJECT_BOOST - 1.0) * rare)
    if vec and score and not r.outcome:
        top = max(score.values())
        for i, h in enumerate([h for h in vec if h.get("kind") == "turn"][:BEST_PASSAGES]):
            score[h["meeting_id"]] = max(score.get(h["meeting_id"], 0.0), top * (0.99 - i * 0.01))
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
    r.series = len(r.titled) > 1 and not r.focus
    if r.series:  # a recurring meeting: every one of them, those that match first and the newest always among them
        max_meetings = max(max_meetings, SERIES_MEETINGS)
        by_date = sorted(r.titled, key=lambda mid: newest.get(mid, 1 << 30))
        score = {mid: score.get(mid, 0.0) for mid in by_date}
        if len(by_date) > max_meetings:
            score[by_date[0]] = max(score.values()) + 1.0
    ranked = sorted(score, key=lambda mid: (-score[mid], newest.get(mid, 1 << 30)))[:max_meetings]
    # one link away: the same series or a shared topic, after the meetings that matched (cards only)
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
    found: dict[str, list[dict[str, Any]]] = {}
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
        found[m["id"]] = hits
    if vec:  # passages by words and by meaning, fused by their rank among all the meetings read, not within each one
        every = sorted((h for hs in found.values() for h in hs), key=lambda h: -float(h.get("gain") or 0.0))
        for rank, h in enumerate(every):
            h["gain"] = 1.0 / (RRF_K + rank + 1)
        turns = [h for h in vec if h.get("kind") == "turn" and h["meeting_id"] in found]
        for rank, h in enumerate(turns):
            found[h["meeting_id"]].append({"start_s": float(h["start_s"]), "gain": 1.0 / (RRF_K + rank + 1)})
    size = (WINDOW_CHARS_DETAIL, NEIGHBOURS_DETAIL) if r.detail else (WINDOW_CHARS, NEIGHBOURS)
    for m in r.meetings:
        r.windows[m["id"]] = _windows(repo, m, found[m["id"]], terms, *size)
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


def hints(r: Retrieval, facts: bool = False) -> str:
    """What was settled before the search, told to the model in one or two lines (empty if nothing was). `facts`: for
    the answer written from noted facts, which have no transcript lines."""
    out = []
    if r.me:
        out.append(f'(The user asking is {r.me}: "I", "me" and "my" in the question mean {r.me}.)')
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
    if r.people and not facts:
        out.append(f"(The question asks about {', '.join(r.people)}: each transcript line starts with its speaker's "
                   "name - their own lines answer it; a line where someone else speaks is not theirs.)")
    if r.outcome and r.subject and not (r.focus or r.titled or r.fallback):
        # beside the question: a small model lists every action item of a meeting that only touches the subject
        out.append(f"(The question is about: {', '.join(r.subject)}. These meetings cover other work too: use only the "
                   "items that are about it, and leave the rest out.)")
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
    cards = [(m["id"], "card", card(m, r.outcome or r.fallback, r.links)) for m in r.meetings if m.get("summary")]
    if r.series:  # what happened over a recurring meeting is in its notes: all of them before any passage
        units += cards
    for m in r.meetings:
        if not r.series:
            units += [c for c in cards if c[0] == m["id"]]
        if queues[m["id"]]:
            units.append((m["id"], "window", queues[m["id"]].pop(0)))
    rest = [(m["id"], "window", w) for m in r.meetings for w in queues[m["id"]]]
    units += sorted(rest, key=lambda u: -float(u[2].get("rank") or 0.0))  # then the best passages of any meeting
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


# ---- one meeting at a time (ADR-075) ---------------------------------------------------------------------------
# A small model loses facts that sit among 13,000 tokens of eight meetings, and mixes the meetings up. So the local AI
# reads each routed meeting on its own (a short one whole), writes down what bears on the question, and answers from
# those notes.
READ_CHARS = 13_000        # of transcript in front of the model at once
READ_WHOLE = 2             # this many meetings (the closest, or the one the question names) are read whole, in parts
READ_ENOUGH = 5            # once this many meetings are read and one answers the question, the rest are left out
READ_PARTS = 5             # ... of at most this many parts; the others: their best passages
READ_TOKENS = 700          # the facts noted from one meeting
READ_PROMPT = """You read ONE meeting and note what in it helps to answer a question. Another step writes the answer
from your notes, so note facts, not opinions, and do not answer the question yourself.
- First line: "ANSWERS: yes" if this meeting itself answers the question asked, "ANSWERS: partly" if it answers a part
  of it, "ANSWERS: no" if it only touches the same subject. Then the facts.
- One fact per line starting with "- ": who, what, when, and every number, name, condition and reason given for it.
  Put what belongs together on one line; at most 12 lines. Write numbers and times in digits.
  End each line with the time of the transcript line it comes from, as [mm:ss].
- Note everything that helps with any part of the question, also when other words are used for the same thing. For
  "what must I do" or "what was asked", note every such item, from the action items, the decisions and the talk.
- When something was proposed and then changed or corrected in the meeting, note the final version and say what it
  replaced.
- "I", "me" and "my" in the question mean the user. Names are misheard: a name that sounds like a speaker's is that
  speaker.
- When the question names a project or subject, note only what is about it, not the meeting's other work.
If nothing in this meeting helps, write only: none"""


def _talk(segments: list[dict[str, Any]], names: dict[str, str]) -> list[str]:
    """The transcript as "[time] name: words" lines. A long turn starts a new line about every TURN_CHARS, so a note
    cites the minute it was said and one person's hour still splits into parts."""
    out: list[str] = []
    who = ""
    for s in segments:
        name = names.get(s["speaker_key"], s["speaker_key"])
        if out and name == who and len(out[-1]) < TURN_CHARS:
            out[-1] += f" {s['text']}"
        else:
            out.append(f"[{clock(s['start_s'])}] {name}: {s['text']}")
        who = name
    return out


def read_material(repo: MeetingRepo, r: Retrieval, m: dict[str, Any], whole: bool = False) -> list[str]:
    """One meeting for READ_PROMPT: its notes, then its transcript - whole when it fits or when `whole` (cut into
    parts, one call each), else the passages closest to the question."""
    names = {sp["key"]: sp["name"] for sp in m["speakers"]}
    lines = _talk(repo.segments(m["id"]), names)
    size = sum(len(x) + 1 for x in lines)
    parts: list[str] = []
    if lines and (size <= READ_CHARS or (whole and size <= READ_CHARS * READ_PARTS)):
        limit = size / -(-size // READ_CHARS) * 1.05  # equal parts, not two full ones and a scrap
        cur: list[str] = []
        used = 0
        for line in lines:
            if cur and used + len(line) > limit:
                parts.append("\n".join(cur))
                cur, used = cur[-1:], len(cur[-1])  # the last line again: an answer keeps its question
            cur.append(line)
            used += len(line) + 1
        parts.append("\n".join(cur))
    else:
        picked, used = [], 0
        for w in r.windows.get(m["id"], []):
            if used + len(w["text"]) <= READ_CHARS:
                picked.append(w)
                used += len(w["text"])
        parts = ["\n...\n".join(w["text"] for w in sorted(picked, key=lambda w: w["start_s"]))]
    notes = card(m, True, r.links) if m.get("summary") else ""
    head = f"## {r.labels[m['id']]} (recorded {_date_of(m)})"
    return ["\n\n".join(x for x in (head, notes if i == 0 else "", f"Transcript:\n{p}" if p else "") if x)
            for i, p in enumerate(parts)]


def _same_fact(a: str, b: str) -> bool:
    """Two notes saying the same (the parts of a meeting overlap, and its notes repeat the talk)."""
    x, y = set(re.findall(r"\w+", a.lower())), set(re.findall(r"\w+", b.lower()))
    return len(x & y) >= 0.8 * min(len(x), len(y)) and x >= {w for w in y if w.isdigit()}


# a note that the meeting says nothing about it: no fact, and it would read as the answer
NOT_A_FACT = re.compile(r"[-*•\s]*(?:the |this )?(?:transcript|meeting|material|notes?)\b.{0,30}\b(?:not|n't|no)\b", re.I)


def _facts(text: str, label: str) -> list[str]:
    """The reader's lines, each with a citation the app can open: "[12:34]" -> "[Meeting title @ 12:34]" (the model
    copies a short time more reliably than a title)."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith(("-", "*", "•")) or line.lower().strip("-*•. ") == "none" or NOT_A_FACT.match(line):
            continue
        times = re.findall(r"\d{1,2}:\d{2}(?::\d{2})?", " ".join(re.findall(r"\[[^\]]*\]", line)))
        body = re.sub(r"\s*\[[^\]]*\d{1,2}:\d{2}[^\]]*\]", "", line).lstrip("-*• ").rstrip()
        out.append(f"- {body} [{label}{f' @ {times[0]}' if times else ''}]")
    return out


def read_each(repo: MeetingRepo, llm: Callable[..., str], r: Retrieval, question: str,
              earlier: str = "") -> list[tuple[dict[str, Any], str, bool]]:
    """(meeting, facts with citations, whether it answers the question itself) of every routed meeting that holds
    something: those that answer it first, then the closest in the search; a series stays in date order."""
    out: list[tuple[int, dict[str, Any], str]] = []
    who = f'(The user is {r.me}.)\n' if r.me else ""
    read: list[int] = []
    full = set() if r.series else {m["id"] for m in r.meetings[:READ_WHOLE]}
    for m in sorted(r.meetings, key=lambda m: str(m.get("started_at") or "")) if r.series else r.meetings:
        if len(read) >= READ_ENOUGH and 0 in read and not (r.series or r.outcome):
            break
        facts: list[str] = []
        level = 3
        for part in read_material(repo, r, m, whole=m["id"] in full):
            text = llm(READ_PROMPT, f"{part}\n\n{who}{earlier}Question: {question}", max_out=READ_TOKENS)
            said = re.search(r"ANSWERS\W+(yes|partly|no)\b", text, re.I)
            got = _facts(text, r.labels[m["id"]])
            if got:
                level = min(level, ("yes", "partly", "no").index(said[1].lower()) if said else 1)
            for f in got:
                if not any(_same_fact(g, f) for g in facts):
                    facts.append(f)
        read.append(level)
        if facts:
            out.append((level, m, "\n".join(facts)))
    if not r.series:
        out.sort(key=lambda x: x[0])  # stable: the search's order within each group
    return [(m, text, level == 0) for level, m, text in out]


FACTS_PROMPT = """You answer the user's question from FACTS that were noted from their meetings. The facts are right,
but some do not matter for this question, some repeat each other, and several meetings may speak of the same thing.
- Find the facts that answer the question, wherever they stand in the list. First sentence: the answer itself.
- Then add every other fact that belongs to the answer, with its numbers, dates, names, conditions and reason. Say
  each thing once. Leave out facts about something else.
- If the question asks for a list, or what someone must do or was asked, give every item, one per line starting "- ".
- If it asks to sum up several meetings, cover every one of them, with the main points of each.
- The meetings closest to the question come first; each has its date. If facts disagree, the later one counts: give
  only that as the answer.
- After each fact copy its citation exactly as it stands in square brackets.
- Only if no fact at all answers the question, say in one sentence that the meetings do not cover it.
Plain text, no headings."""


def facts_prompt(r: Retrieval, facts: list[tuple[dict[str, Any], str, bool]], question: str, earlier: str) -> str:
    blocks = [f"## {r.labels[m['id']]} (recorded {_date_of(m)})\n{text}" for m, text, _ in facts]
    return ("Material (facts noted from each meeting for this question):\n" + "\n\n".join(blocks) + "\n\n"
            + hints(r, facts=True) + earlier + f"Question: {question}")


# ---- answering -------------------------------------------------------------------------------------------------
NOT_COVERED = re.compile(r"\b(?:do(?:es)?|did) ?(?:not|n't) (?:cover|contain|mention|state|say|specify|include)", re.I)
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
        facts: list[tuple[dict[str, Any], str, bool]] = []
        if not r.detail and not r.fallback:  # detail wants the talk itself; a fallback only has the newest notes
            earlier = history_block(history, int(prompt_budget(num_ctx) * HISTORY_SHARE))
            facts = read_each(repo, llm, r, question, earlier)
        if facts:
            have = {m["id"] for m, _, _ in facts}
            read = [s for s in read if s["meeting_id"] in have] or read
            user, extra = facts_prompt(r, facts, question, earlier), {"max_out": ANSWER_TOKENS_DETAIL if r.series else ANSWER_TOKENS}
            tokens = est_tokens(FACTS_PROMPT) + est_tokens(user)
            answer = llm(FACTS_PROMPT, user, **extra)
            yes = [f for f in facts if f[2]]
            if yes and NOT_COVERED.search(answer.split("\n")[0]):
                # the reader of a meeting found the answer there, this step was too literal about the question's words
                sure = "(These facts were checked: they answer the question, perhaps in other words.)\n"
                again = llm(FACTS_PROMPT, facts_prompt(r, yes, sure + question, earlier), **extra)
                answer = answer if NOT_COVERED.search(again.split("\n")[0]) else again
        else:
            answer = llm(system, user, **extra)
    except LocalAIError as e:
        if "context" not in str(e).lower():
            raise
        # Ollama had less room than asked for (another model loaded, a server-side limit): half the room, once
        user, read, tokens = build_prompt(r, question, history, num_ctx // 2)
        answer = llm(system, user, **({"max_out": ANSWER_TOKENS_DETAIL} if r.detail else {}))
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
