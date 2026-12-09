"""Voice notes from PIP (ADR-054): "Note" in the voice picker, or the wake word + "Note: ...".

The recording is transcribed (faster-whisper, speech/stt.py), then tidied by the local AI on this PC (Ollama, the
client the meeting summaries use): fillers out, punctuation fixed, headings and bullets where the speaker moved to a
new subject or listed things, nothing added. A check compares the result with what was said - a number that was
never spoken, or many words that weren't, or half the words gone - and keeps the rule-cleaned words instead
(speech/cleanup.py). Local AI off, missing or failing gives the same rule-cleaned note. Never Kimi: a note is not a
plan, and nothing switches to a paid service on its own.

The words as heard are kept with the note (`raw_transcript`), and tags are suggested from the user's own tags,
their other notes and the meeting topics (tagging.py). The best three are applied to the new page as it is saved
(the user can remove any); the next ones stay in `tag_hints` as one-click suggestions."""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from ..meetings.local_ai import LocalAI, LocalAIError
from ..speech.cleanup import clean_text
from . import markdown as md
from .store import NoteStore
from .tagging import suggest_tags, words

log = logging.getLogger("pip.notes")
MODES = ("local", "off")
PART_CHARS = 6000  # the local AI tidies ~5 minutes of speech at a time (a long note goes part by part)
AI_MAX_CHARS = 200_000  # ~3 hours; longer goes in as spoken (cleaned by rules), never cut
SYSTEM = (
    "You tidy a voice note that someone dictated to PIP, their desk companion. Rewrite it as a short Markdown note.\n"
    "- Remove fillers (um, uh, like, you know, I mean), false starts and repeated words.\n"
    "- Fix punctuation and capital letters. Keep their own words and their order.\n"
    "- Structure: use '## ' headings only when the speaker moves to a clearly different subject; use '- ' bullets "
    "for things they list; use '- [ ] ' only for something they say they need to do. Otherwise plain paragraphs.\n"
    "- Keep every fact, name, number and date exactly as said. Never add facts, names, dates, numbers, advice or a "
    "summary that was not said. If something is unclear, keep it as said.\n"
    "- title: 2 to 6 words naming what the note is about, using the speaker's words.\n"
    "- tags: 1 to 3 short tags (one or two words, lower case) for the main subjects. Prefer a tag from the list "
    "of known tags given; make a new one only when none fits.\n"
    "Answer with JSON only.")
SCHEMA = {"type": "object", "properties": {
    "title": {"type": "string"}, "markdown": {"type": "string"},
    "tags": {"type": "array", "items": {"type": "string"}}}, "required": ["title", "markdown", "tags"]}
_NUM = re.compile(r"\d+(?:[.:,]\d+)*")


def faithful(spoken: str, written: str) -> tuple[bool, str]:
    """Does the tidied note say what was said, and only that? (False, reason) when not."""
    heard = set(_NUM.findall(spoken))
    for n in _NUM.findall(md.plain_text(written)):
        if n not in heard and n.replace(",", "") not in {h.replace(",", "") for h in heard}:
            return False, f"the number {n} was never said"
    said, kept = words(spoken), words(md.plain_text(written))
    if len(said) >= 8:
        new = kept - said
        if len(new) > max(3, 0.25 * len(kept)):
            return False, f"{len(new)} words that were never said"
        if len(kept & said) < 0.5 * len(said):
            return False, "half of what was said is missing"
    return True, ""


def parts(text: str, size: int = PART_CHARS) -> list[str]:
    """`text` in pieces of at most ~`size` characters, cut between sentences."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    out: list[str] = []
    for s in sentences:
        if out and len(out[-1]) + 1 + len(s) <= size:
            out[-1] += " " + s
        else:
            out.append(s)
    return out or [text.strip()]


def rules_note(text: str) -> tuple[str, str]:
    """(title, markdown) without AI: the cleaned words in paragraphs of about three sentences."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    paras = [" ".join(sentences[i:i + 3]) for i in range(0, len(sentences), 3)] or [text.strip()]
    first = re.sub(r"[.!?,;:]+$", "", sentences[0] if sentences else text).split()
    title = " ".join(first[:6]) + ("..." if len(first) > 6 else "")
    return title or "Voice note", "\n\n".join(paras) + "\n"


class VoiceNotes:
    def __init__(self, store: NoteStore, tags: Any, local_ai: LocalAI | None, mode: Callable[[], str],
                 vocabulary: Callable[[], list[str]], topics: Callable[[], list[str]]) -> None:
        self.store = store
        self.tags = tags  # TagRepo
        self.local_ai = local_ai
        self.mode = mode
        self.vocabulary = vocabulary
        self.topics = topics

    def _topics(self) -> list[str]:
        try:
            return self.topics()
        except Exception as e:  # a hint, never a reason to lose the note
            log.warning("meeting topics unavailable: %s", e)
            return []

    def candidates(self, nid: str | None, title: str, text: str) -> list[dict[str, str]]:
        """Tag suggestions for a page: the user's tags, meeting topics, tags on similar notes."""
        others = self.store.texts(exclude=nid)
        tagged = self.tags.for_items("note", [o["id"] for o in others])
        for o in others:
            o["tags"] = [t["name"] for t in tagged.get(o["id"], [])]
        current = [t["name"] for t in self.tags.for_items("note", [nid]).get(nid, [])] if nid else []
        return suggest_tags(title, text, [t["name"] for t in self.tags.list()], self._topics(), others, current)

    def _tidy_part(self, text: str, known: list[str]) -> tuple[dict[str, Any] | None, str]:
        """The local AI's version of one part, or (None, why it was not used)."""
        assert self.local_ai is not None
        user = (f"Known tags: {', '.join(known) if known else '(none yet)'}\n"
                f"Spellings of names and terms: {', '.join(self.vocabulary()[:40]) or '(none)'}\n\n"
                f"Voice note as transcribed:\n{text}")
        try:
            out = self.local_ai.chat_json(SYSTEM, user, SCHEMA, purpose="voice_note",
                                          max_out=min(4000, 300 + len(text) // 2),
                                          num_ctx=min(16384, 2048 + len(text) // 2))
        except LocalAIError as e:
            log.warning("voice note: local AI failed: %s", e)
            return None, f"local AI failed: {e}"
        written = str(out.get("markdown") or "").strip()
        ok, why = faithful(text, written) if written else (False, "the AI returned nothing")
        if not ok:
            log.info("voice note: AI version not used (%s)", why)
            return None, why
        return out, ""

    def tidy(self, spoken: str, progress: Callable[[str, float], None] | None = None) -> dict[str, Any]:
        """{title, markdown, tags, engine, note} for what was said (`spoken` = transcript as heard). A long note is
        tidied part by part; a part whose AI version fails the check keeps its rule-cleaned words."""
        cleaned = clean_text(spoken, self.vocabulary()) or spoken.strip()
        title, body = rules_note(cleaned)
        engine, why, ai_tags = "rules", "", []
        mode = self.mode() if self.mode() in MODES else "local"
        if mode == "off":
            why = "local AI is off for voice notes"
        elif self.local_ai is None:
            why = "no local AI"
        elif len(cleaned) > AI_MAX_CHARS:
            why = "too long to tidy; kept as spoken"
        else:
            known = [t["name"] for t in self.tags.list()][:60] + self._topics()[:30]
            allowed = {k.lower(): k for k in known}
            seen_tags: set[str] = set()
            pieces = parts(cleaned)
            bodies, misses, ai_title = [], [], ""
            for i, piece in enumerate(pieces):
                if progress:
                    progress("tidying", i / len(pieces))
                out, miss = self._tidy_part(piece, known)
                if out is None:
                    bodies.append(rules_note(piece)[1])
                    misses.append(miss)
                    continue
                bodies.append(str(out.get("markdown")).strip())
                ai_title = ai_title or str(out.get("title") or "").strip()[:80]
                for t in out.get("tags") or []:
                    name = re.sub(r"\s+", " ", str(t)).strip().strip("#").lower()[:32]
                    if len(name) < 3 or name in seen_tags:
                        continue
                    seen_tags.add(name)
                    ai_tags.append(allowed.get(name, name))
            if len(misses) < len(pieces):
                body = md.to_markdown(md.from_markdown("\n\n".join(bodies)))  # one canonical Markdown
                title, ai_tags = ai_title or title, ai_tags[:3]
                engine = self.local_ai.engine
                why = f"{len(misses)} of {len(pieces)} parts kept as spoken ({misses[0]})" if misses else ""
            else:
                why, ai_tags = misses[0], []
        if progress:
            progress("tidying", 1.0)
        return {"title": title, "markdown": body, "tags": ai_tags, "engine": engine, "note": why}

    def make(self, spoken: str, source: str = "pip", folder_id: str | None = None,
             progress: Callable[[str, float], None] | None = None) -> dict[str, Any]:
        """Tidy what was said and save it as a page. Returns the page (with `engine` and `engine_note`)."""
        t = self.tidy(spoken, progress)
        hints = list(t["tags"])
        for s in self.candidates(None, t["title"], md.plain_text(t["markdown"])):
            if s["name"].lower() not in {h.lower() for h in hints}:
                hints.append(s["name"])
        chosen, left = hints[:3], hints[3:6]  # the AI's tags first, then the best matches from the user's own notes
        note = self.store.create(t["title"], folder_id, icon="mic", body_md=t["markdown"], source=source,
                                 raw_transcript=spoken.strip(), tag_hints=left)
        try:
            note["tags"] = self.tags.set_item("note", note["id"], chosen) if chosen else []
        except Exception as e:  # tags are a convenience, never a reason to lose the note
            log.warning("voice note: couldn't tag the new page: %s", e)
        note["engine"], note["engine_note"] = t["engine"], t["note"]
        return note
