"""How meetings link up (ADR-064): series, shared topics, neighbours one link away, and items a later meeting replaced.

The Obsidian vault and the Meetings graph already link meetings through people, topics and days; this module turns
those links into facts the rest of PIP can use, without reading a transcript:

- **Series:** meetings whose titles differ only by dates, numbers, weekdays or months ("Weekly sync 12",
  "Weekly sync - Nov 25") are one series once two or more share it. Default titles ("Meeting · ...") never are.
- **Subjects:** each meeting's topics joined across meetings the way the graph joins them (graph.py, ADR-037).
- **Neighbours:** meetings one link away from a set of meetings - the same series (strongest) or a shared subject.
  Ask AI adds them after the meetings that matched, so a question about one meeting of a series sees the others.
- **Superseded:** a decision or change from an older meeting that a newer meeting on the same subject or series
  states again in other words ("send on Tuesdays" -> "move the send to Thursdays"). Word overlap, no model: it is a
  hint ("later: ..."), shown in the topic hubs and in the material Ask AI reads, newest first.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from .graph import People, _raw_topics, _subjects, core

_MONTHS = ("january february march april may june july august september october november december "
           "jan feb mar apr jun jul aug sep sept oct nov dec").split()
_DAYS = "monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat sun".split()
_NOISE = {*_MONTHS, *_DAYS, "st", "nd", "rd", "th", "part", "no", "the", "a", "an", "of", "on", "at", "for", "with"}
_DIGITS = re.compile(r"\d")
SUPERSEDE_OVERLAP = 0.34   # share of the smaller item's core words the two must share
SUPERSEDE_MIN_COMMON = 2   # ... and at least this many


def series_key(title: str) -> str:
    """"Weekly sync #12 (Nov 25)" -> "weekly sync"; "" when the title has nothing left or is a default title."""
    t = str(title or "").strip()
    if not t or t.lower().startswith("meeting ·") or t.lower().startswith("meeting -"):
        return ""
    words = [w for w in re.findall(r"[a-z0-9]+", t.lower()) if not _DIGITS.search(w) and w not in _NOISE]
    key = " ".join(words)
    return key if len(key) >= 4 else ""


def _series_name(title: str) -> str:
    words = [w for w in re.findall(r"[\w'&+-]+", str(title)) if not _DIGITS.search(w) and w.lower() not in _NOISE]
    return " ".join(words).strip(" -·") or title


def _date(m: dict[str, Any]) -> str:
    return str(m.get("started_at") or "")


def items_of(m: dict[str, Any]) -> list[dict[str, str]]:
    """A meeting's decisions and changes as {kind, text}."""
    sm = m.get("summary") or {}
    out = [{"kind": "decision", "text": str(d)} for d in sm.get("decisions") or [] if str(d).strip()]
    out += [{"kind": "change", "text": str(c.get("change") or ""), "area": str(c.get("area") or "")}
            for c in sm.get("changes") or [] if isinstance(c, dict) and str(c.get("change") or "").strip()]
    return out


def _restates(old: str, new: str) -> bool:
    a, b = core(old), core(new)
    common = a & b
    small = min(len(a), len(b)) or 1
    same = old.strip().lower() == new.strip().lower()
    return not same and len(common) >= SUPERSEDE_MIN_COMMON and len(common) / small >= SUPERSEDE_OVERLAP


@dataclass
class Links:
    meetings: dict[str, dict[str, Any]] = field(default_factory=dict)
    subjects: dict[str, list[str]] = field(default_factory=dict)       # meeting id -> subject names
    aliases: dict[str, set[str]] = field(default_factory=dict)         # subject -> other wordings used
    series: dict[str, str] = field(default_factory=dict)               # meeting id -> series name
    later: dict[tuple[str, str], dict[str, str]] = field(default_factory=dict)  # (meeting id, item text) -> newer

    def in_series(self, name: str) -> list[str]:
        """Meeting ids of a series, newest first."""
        ids = [mid for mid, s in self.series.items() if s.lower() == name.lower()]
        return sorted(ids, key=lambda mid: _date(self.meetings[mid]), reverse=True)

    def with_subject(self, name: str) -> list[str]:
        ids = [mid for mid, ss in self.subjects.items() if any(s.lower() == name.lower() for s in ss)]
        return sorted(ids, key=lambda mid: _date(self.meetings[mid]), reverse=True)

    def neighbours(self, ids: Iterable[str], allowed: set[str] | None = None, limit: int = 3) -> list[str]:
        """Meetings one link away from `ids` (same series counts 3, each shared subject 1), summarised ones only,
        best first, then newest."""
        ids = [i for i in ids if i in self.meetings]
        score: dict[str, float] = {}
        for mid in ids:
            ser = self.series.get(mid)
            subj = {s.lower() for s in self.subjects.get(mid, [])}
            for other, m in self.meetings.items():
                if other in ids or not m.get("summary") or m.get("archived") or (allowed is not None and other not in allowed):
                    continue
                s = (3.0 if ser and self.series.get(other) == ser else 0.0) + len(
                    subj & {x.lower() for x in self.subjects.get(other, [])})
                if s:
                    score[other] = score.get(other, 0.0) + s
        return sorted(score, key=lambda o: (-score[o], -_ts(self.meetings[o])))[:limit]

    def superseded_by(self, mid: str, text: str) -> dict[str, str] | None:
        """The newer meeting {meeting_id, title, date, text} that replaced this item, or None."""
        return self.later.get((mid, text))


def _ts(m: dict[str, Any]) -> float:
    s = _date(m)
    digits = re.sub(r"\D", "", s)[:14]
    return float(digits or 0)


def build(meetings: list[dict[str, Any]], vocabulary: list[str] | None = None, people: Iterable[str] = ()) -> Links:
    """meetings: repo.all_with_summaries() rows. Cheap: titles and summaries only."""
    out = Links(meetings={m["id"]: m for m in meetings})
    known = People([*people, *(sp["name"] for m in meetings for sp in m.get("speakers") or [])])
    per = {m["id"]: [t for t in _raw_topics(m, vocabulary or []) if not known.match(t)][:12] for m in meetings}
    name = _subjects(per)
    for mid, ts in per.items():
        subj = list(dict.fromkeys(name[t.lower()] for t in ts))
        out.subjects[mid] = subj
        for t in ts:
            if t.lower() != name[t.lower()].lower():
                out.aliases.setdefault(name[t.lower()], set()).add(t)
    # series: a key shared by two or more meetings; named after the newest meeting's title
    keys: dict[str, list[dict[str, Any]]] = {}
    for m in meetings:
        k = series_key(m.get("title") or "")
        if k:
            keys.setdefault(k, []).append(m)
    for group in keys.values():
        if len(group) >= 2:
            newest = max(group, key=_ts)
            label = _series_name(newest["title"])
            for m in group:
                out.series[m["id"]] = label
    _supersede(out)
    return out


def _supersede(links: Links) -> None:
    """Within each subject and each series: an older item restated by a newer meeting points at the newer one."""
    buckets: dict[str, set[str]] = {}
    for mid, ss in links.subjects.items():
        for s in ss:
            buckets.setdefault("t:" + s.lower(), set()).add(mid)
    for mid, s in links.series.items():
        buckets.setdefault("s:" + s.lower(), set()).add(mid)
    items = {mid: items_of(m) for mid, m in links.meetings.items() if m.get("summary") and not m.get("archived")}
    for ids in buckets.values():
        ordered = sorted((i for i in ids if items.get(i)), key=lambda i: _ts(links.meetings[i]))
        for a_i, old_id in enumerate(ordered):
            for new_id in ordered[a_i + 1:]:
                if _ts(links.meetings[new_id]) <= _ts(links.meetings[old_id]):
                    continue
                for old in items[old_id]:
                    for new in items[new_id]:
                        if _restates(old["text"], new["text"]):
                            prev = links.later.get((old_id, old["text"]))
                            if prev is None or _ts(links.meetings[new_id]) > float(prev["ts"]):
                                m = links.meetings[new_id]
                                links.later[(old_id, old["text"])] = {
                                    "meeting_id": new_id, "title": str(m.get("title") or ""), "text": new["text"],
                                    "date": _date(m)[:10], "ts": str(_ts(m))}
