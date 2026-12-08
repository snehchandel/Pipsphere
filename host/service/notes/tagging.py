"""Tag suggestions for a note, by cross-referencing what the user already has (ADR-054). No AI here:

1. the user's own tags whose name appears in the note,
2. meeting topics (meetings/graph.py `topic_catalog()`) the note talks about,
3. tags on the notes most like this one (shared words, or a page this one names or links to).

Suggestions are offered, never applied: the user adds them with one click."""
from __future__ import annotations

import re
from typing import Any

MAX_SUGGESTIONS = 5
_STOP = set("""about after again also another because been before being between both could does doing down during
each every from further have having here into itself just like made make many more most much must need only other
over really same should since some such than that their them then there these they thing things this those though
through very want were what when where which while will with would your yours just going gonna today tomorrow
week maybe note notes""".split())


def words(text: str) -> set[str]:
    """Meaningful words (4+ letters, not common), lower case."""
    return {w for w in re.findall(r"[a-z][a-z'-]{3,}", text.lower()) if w not in _STOP}


def _mentions(text: str, name: str) -> bool:
    name = name.strip()
    return len(name) >= 3 and re.search(rf"(?<!\w){re.escape(name)}s?(?!\w)", text, re.I) is not None


def suggest_tags(title: str, text: str, tag_names: list[str], topics: list[str], others: list[dict[str, Any]],
                 current: list[str] | None = None, limit: int = MAX_SUGGESTIONS) -> list[dict[str, str]]:
    """[{name, why}] best first. `others` = other notes: {id, title, text, tags: [names]}."""
    have = {c.lower() for c in current or []}
    whole = f"{title}\n{text}"
    score: dict[str, float] = {}
    why: dict[str, str] = {}
    shown: dict[str, str] = {}

    def add(name: str, points: float, reason: str) -> None:
        key = name.strip().lower()
        if not key or key in have or len(name) > 32:
            return
        if points > score.get(key, 0):
            why[key] = reason
        score[key] = score.get(key, 0) + points
        shown.setdefault(key, name.strip())

    for t in tag_names:
        if _mentions(whole, t):
            add(t, 3.0, "your tag")
    for t in topics:
        if _mentions(whole, t):
            add(t, 2.0, "a meeting topic")
    mine = words(whole)
    linked = {m.lower() for m in re.findall(r"\[\[([^\]|#\n]+)", text)}
    ranked: list[tuple[float, dict[str, Any]]] = []
    for o in others:
        shared = len(mine & words(f"{o.get('title', '')} {o.get('text', '')}"))
        named = str(o.get("title") or "").lower() in linked or _mentions(whole, str(o.get("title") or ""))
        if shared >= 3 or named:
            ranked.append((shared + (5 if named else 0), o))
    ranked.sort(key=lambda x: -x[0])
    for _, o in ranked[:4]:
        for t in o.get("tags") or []:
            add(t, 1.0, f"on \"{o.get('title')}\"")
    best = sorted(score, key=lambda k: (-score[k], k))[:limit]
    return [{"name": shown[k], "why": why[k]} for k in best]
