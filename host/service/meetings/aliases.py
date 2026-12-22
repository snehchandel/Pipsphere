"""Search aliases: one subject, several spoken or typed forms (ADR-064).

Talk and questions use shorthand and full names in turn ("PO" / "purchase order"). Search matches words, so a question
in one form missed meetings that said the other. An alias group lists the forms of one subject; a question that names
any form searches for all of them (FTS5: `("purchase order" OR "po")`), and text sent to the embedding model gets the
full name next to the short one ("purchase order (PO)"), so a vector search sees the meaning too. Nothing is rewritten
in the transcript itself.

Every group is the user's own (prefs `search_aliases`, one per line: "PO = purchase order"); none are built in, because
the same letters mean different things in different work (ADR-077). Short forms that are ordinary words ("IT", "OR" =
operating room) are never searched for by themselves - "or" would match every sentence - and are only read in a
question when written in capitals."""
from __future__ import annotations

import re
from collections.abc import Iterable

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
    def __init__(self, groups: Iterable[Iterable[str]] = ()) -> None:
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
        # longest forms first, so "purchase order" is read before "order"
        self._forms = sorted(self.of, key=lambda f: (-len(f.split()), -len(f)))

    @classmethod
    def with_user(cls, user_lines: Iterable[str]) -> Aliases:
        return cls(parse(user_lines))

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
                if f in COMMON and not text[a:b].isupper():  # "or" is a word; "OR" may be an operating room
                    continue
                taken.append((a, b))
                out.append((self.of[f], a, b))
        return sorted(out, key=lambda t: t[1])

    def annotate(self, text: str) -> str:
        """Text for the embedding model: each other form followed by the group's first form, once per
        group ("the purchase order (PO) is signed")."""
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
