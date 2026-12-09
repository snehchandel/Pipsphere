"""Transcript clean-up: what was meant, not every "um" (ADR-033).

Applied to every Whisper result (meetings and voice commands) when Settings -> Meetings -> "Clean up filler words"
is on (the default). The raw text of meeting lines is kept in the database (`meeting_segments.raw_text`).

Conservative on purpose - it only removes what never carries meaning:
- hesitation sounds: um, uh, er, erm, ah, hmm, mm-hmm ("Mm-hmm." on its own is a nod and is dropped too);
- stutters and repeated words: "the the" -> "the", "I, I" -> "I", "no, no, no, no" -> "no" (not "had had",
  and not "that that's", which is grammatical);
- spoken fillers only when set off by commas: ", you know," / ", I mean," / ", like," and a leading "So, um,";
- the user's own vocabulary gets its spelling back ("sfmc" -> "SFMC"), including near-misses of names
  ("Tovo" -> "Tova") when one letter is wrong. Never for acronyms: an ordinary word one letter away from one is a
  different word ("call" is not "CASL", "aim" is not "AEM"; ADR-063).
"kind of" / "sort of" / "like" without commas stay: they are often real words ("the kind of data")."""
from __future__ import annotations

import re

_HESITATION = r"(?:u+h+m*|u+m+|e+r+m*|e+h+|a+h+|h+u*m+|m+-?h+m+|uh-huh|mhm)"
_BETWEEN = re.compile(rf",\s*{_HESITATION}\s*,\s*", re.I)  # "the, uh, deck" -> "the deck"
_FILLER = re.compile(rf"(?<![\w'’-]){_HESITATION}(?![\w'’-])[,.]?\s*", re.I)
_REPEAT = re.compile(r"\b(?!had\b)([\w'’]+)(?:,?\s+\1\b(?!['’]))+", re.I)
_SPOKEN = re.compile(r",\s*(?:you know|i mean|like|you see|basically)\s*,", re.I)
_LEAD = re.compile(r"^(?:so|well|okay|ok)\s*,\s*(?:so|well)\s*,\s*", re.I)
_WORD = re.compile(r"(?<![\w-])[\w'’]+(?![\w-])")
# Short common words that must never be "fixed" into a vocabulary name (she -> Shea would be distance 1).
_COMMON = frozenset("""
a an the and or but if so to of in on at by for from with as is was are were be been being
i you he she we they it me him her us them my your his its our their this that these those
not no yes do did does done have has had will would can could should may might must
what when where who why how which then than there here just about into over after before
""".split())


def _edits(a: str, b: str) -> int:
    """Levenshtein distance; both sides are short (vocabulary words are capped at 40 chars)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _near_miss(heard: str, want: str) -> bool:
    """True when `heard` is almost `want`: one wrong letter of the same length, or one added/dropped letter on a
    longer name. Same first letter required; common English words are never replaced."""
    a, b = heard.casefold(), want.casefold()
    if a == b or a in _COMMON or len(a) < 3 or len(b) < 3 or a[0] != b[0]:
        return False
    d, n = _edits(a, b), min(len(a), len(b))
    if d == 1 and len(a) == len(b):
        return True
    return d == 1 and abs(len(a) - len(b)) == 1 and n >= 4


def _acronym(word: str) -> bool:
    """CASL, CST, DO6: two or more capital letters and no small ones - spelled out, never a near-miss."""
    return sum(ch.isupper() for ch in word) >= 2 and not any(ch.islower() for ch in word)


def apply_vocabulary(text: str, vocabulary: list[str] | None = None) -> str:
    """Restore the user's spellings: exact case-insensitive match first, then one-letter near-misses of single
    words (not multi-word phrases). Only terms with a capital letter are applied, so ordinary lowercase prefs
    never rewrite the transcript."""
    terms = [w for w in vocabulary or [] if w and not w.islower()]
    if not terms:
        return text
    out = text
    for w in terms:
        out = re.sub(rf"(?<![\w-]){re.escape(w)}(?![\w-])", w, out, flags=re.I)
    singles = [w for w in terms if " " not in w.strip()]
    names = [w for w in singles if not _acronym(w)]  # near-misses only for names
    if not singles:
        return out

    def fix(m: re.Match[str]) -> str:
        word = m.group(0)
        key = word.casefold()
        if any(key == w.casefold() for w in singles):
            return next(w for w in singles if w.casefold() == key)  # already exact (cased above)
        hit = next((w for w in names if _near_miss(word, w)), None)
        return hit if hit else word

    return _WORD.sub(fix, out)


def clean_text(text: str, vocabulary: list[str] | None = None) -> str:
    """One line of transcript, cleaned. Returns "" when nothing but hesitation was said."""
    out = _BETWEEN.sub(" ", text)
    out = _FILLER.sub("", out)
    out = _SPOKEN.sub(",", out)
    for _ in range(2):  # "the the the" and "I, I, I" in one go, then whatever filler removal exposed
        out = _REPEAT.sub(lambda m: m.group(1), out)
    out = _LEAD.sub("", out.strip())
    out = re.sub(r"\s+([,.?!])", r"\1", out)          # "word ," -> "word,"
    out = re.sub(r"([,.?!])(?:\s*,)+", r"\1", out)     # ". ," / ",," left behind
    out = re.sub(r"^[,.\s]+", "", out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    out = apply_vocabulary(out, vocabulary)
    if out and out[0].islower() and text.strip()[:1].isupper():
        out = out[0].upper() + out[1:]                  # the line started with "Um, so we..." -> "So we..."
    return "" if not re.search(r"\w", out) else out
