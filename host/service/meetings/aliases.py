"""Search aliases: one subject, several spoken or typed forms (ADR-064).

Talk and questions use shorthand and full names in turn ("DE" / "data extension", "JB" / "Journey Builder", "CTR" /
"click-through rate"). Search matches words, so a question in one form missed meetings that said the other. An alias
group lists the forms of one subject; a question that names any form searches for all of them (FTS5: `("data
extension" OR "de")`), and text sent to the embedding model gets the full name next to the short one ("DE (Data
Extension)"), so a vector search sees the meaning too. Nothing is rewritten in the transcript itself.

Groups are built in (`BUILTIN`: marketing-automation and analytics terms) plus the user's own (prefs
`search_aliases`, one group per line: "PO = purchase order"). Short forms that are ordinary words ("AS" = Automation
Studio, "OR" = open rate) are never searched for by themselves - "as" would match every sentence - and are only read
in a question when written in capitals."""
from __future__ import annotations

import re
from collections.abc import Iterable

# The first form is the name shown in annotations. Metrics that differ stay apart: CTR is not CTOR.
BUILTIN: tuple[tuple[str, ...], ...] = (
    ("Data Extension", "DE", "data extensions", "DEs"),
    ("Journey Builder", "JB", "journey", "journeys"),
    ("Automation Studio", "AS", "automation", "automations"),
    ("Query Activity", "query activities", "SQL query", "SQL"),
    ("Content Builder", "CB"),
    ("Marketing Cloud", "SFMC", "MC"),
    ("AMPscript", "AMP script"),
    ("Server-Side JavaScript", "SSJS", "server side javascript"),
    ("Send Classification", "send classifications"),
    ("Sender Authentication Package", "SAP"),
    ("click-through rate", "CTR", "click through rate", "clickthrough rate"),
    ("click-to-open rate", "CTOR", "click to open rate"),
    ("open rate", "open rates", "OR"),
    ("bounce rate", "bounces", "bounced", "hard bounce", "soft bounce"),
    ("unsubscribe", "unsubscribes", "unsub", "opt-out", "opt out"),
    ("suppression list", "suppression", "suppressions", "exclusion list", "exclusion"),
    ("CASL", "Canada's anti-spam law", "anti-spam law", "consent", "express consent", "implied consent", "opt-in"),
    ("UTM parameters", "UTM", "UTMs", "tracking parameters"),
    ("Google Analytics", "GA4", "GA"),
    ("key performance indicator", "KPI", "KPIs"),
    ("return on investment", "ROI"),
    ("month over month", "MoM"),
    ("year over year", "YoY"),
)

# forms that are everyday words (or FTS5 operators): never searched for alone, read in a question only in capitals
COMMON = {"as", "or", "and", "not", "near", "mom", "us", "it", "is", "am", "an", "do", "in", "on", "at", "to"}
MAX_GROUPS = 200
MAX_FORMS = 12


def parse(lines: Iterable[str]) -> list[tuple[str, ...]]:
    """The user's groups: "a = b = c" (or commas) per line; one form alone is ignored."""
    out: list[tuple[str, ...]] = []
    for line in lines:
        forms = [" ".join(f.split()) for f in re.split(r"[=,;]", str(line or ""))]
        forms = list(dict.fromkeys(f for f in forms if 1 < len(f) <= 60))
        if len(forms) >= 2:
            out.append(tuple(forms[:MAX_FORMS]))
    return out[:MAX_GROUPS]


def _norm(s: str) -> str:
    return " ".join(re.findall(r"[\w']+", s.lower()))


class Aliases:
    def __init__(self, groups: Iterable[Iterable[str]] = BUILTIN) -> None:
        self.groups: list[tuple[str, ...]] = []
        self.of: dict[str, int] = {}  # normalised form -> group index (a form in two groups joins the first)
        for g in groups:
            forms = tuple(dict.fromkeys(f for f in g if _norm(f)))
            if len(forms) < 2:
                continue
            i = len(self.groups)
            self.groups.append(forms)
            for f in forms:
                self.of.setdefault(_norm(f), i)
        # longest forms first, so "journey builder" is read before "journey"
        self._forms = sorted(self.of, key=lambda f: (-len(f.split()), -len(f)))

    @classmethod
    def with_user(cls, user_lines: Iterable[str], builtin: bool = True) -> Aliases:
        return cls([*parse(user_lines), *(BUILTIN if builtin else ())])

    def searchable(self, i: int) -> list[str]:
        """A group's forms that may be searched for (no everyday words), normalised, longest first."""
        forms = [_norm(f) for f in self.groups[i]]
        return sorted({f for f in forms if f not in COMMON}, key=lambda f: (-len(f.split()), -len(f)))

    def find(self, text: str) -> list[tuple[int, int, int]]:
        """(group, start, end) of every alias form in `text` (character spans in the original), no overlaps."""
        low = text.lower()
        taken: list[tuple[int, int]] = []
        out: list[tuple[int, int, int]] = []
        for f in self._forms:
            pat = r"(?<![\w'])" + r"[\s\-]+".join(re.escape(w) for w in f.split()) + r"(?![\w'])"
            for m in re.finditer(pat, low):
                a, b = m.span()
                if any(a < y and x < b for x, y in taken):
                    continue
                if f in COMMON and not text[a:b].isupper():  # "as" is a word; "AS" may be Automation Studio
                    continue
                taken.append((a, b))
                out.append((self.of[f], a, b))
        return sorted(out, key=lambda t: t[1])

    def annotate(self, text: str) -> str:
        """Text for the embedding model: each short or variant form followed by the group's name, once per group
        ("the DE (Data Extension) got a field")."""
        out, last, seen = [], 0, set()
        for g, a, b in self.find(text):
            name = self.groups[g][0]
            out.append(text[last:b])
            if g not in seen and _norm(text[a:b]) != _norm(name):
                out.append(f" ({name})")
            seen.add(g)
            last = b
        out.append(text[last:])
        return "".join(out)
