"""Voice notes from PIP (ADR-054): "Note" in the voice picker, or the wake word + "Note: ...".

The recording is transcribed (faster-whisper, speech/stt.py), then tidied by the local AI on this PC (Ollama, the
client the meeting summaries use): fillers out, punctuation fixed, headings and bullets where the speaker moved to a
new subject or listed things, nothing added. A check compares the result with what was said - a number that was
never spoken, or many words that weren't, or half the words gone - and keeps the rule-cleaned words instead
(speech/cleanup.py). Local AI off, missing or failing gives the same rule-cleaned note. Never Kimi: a note is not a
plan, and nothing switches to a paid service on its own.

The words as heard are kept with the note (`raw_transcript`), and tags are suggested from the user's own tags,
their other notes and the meeting topics (tagging.py). The best three are applied to the new page as it is saved
(the user can remove any); the next ones stay in `tag_hints` as one-click suggestions.

An uploaded recording (notes/recording.py `import_file`) also gets a summary on top: its main points, by the same
local AI, part by part for a long one, checked against what was said (summary_ok); without it the page has none."""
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
    "You tidy a voice note that someone dictated to Pipsphere, their desk companion. Rewrite it as a short Markdown note.\n"
    "- Remove fillers (um, uh, like, you know, I mean), false starts and repeated words.\n"
    "- Fix punctuation and capital letters. Keep their own words and their order: do not swap in synonyms or "
    "rephrase, and do not shorten what they said.\n"
    "- Structure: use '## ' headings only when the speaker moves to a clearly different subject; use '- ' bullets "
    "for things they list; use '- [ ] ' only for something they say they need to do. Otherwise plain paragraphs.\n"
    "- Keep every fact, name, number and date exactly as said. Never add facts, names, dates, numbers, advice or a "
    "summary that was not said. If something is unclear, keep it as said.\n"
    "- title: 2 to 6 words naming what the note is about, using the speaker's words.\n"
    "- tags: 1 to 3 short tags (one or two words, lower case) for the main subjects. Prefer a tag from the list "
    "of known tags given; make a new one only when none fits.\n"
    "Answer with JSON only.")
SUMMARY_SYSTEM = (
    "You summarise a recording someone uploaded to their notes (a voice memo, a talk, a call). Give the main points "
    "as 3 to 7 short bullet points, in plain words, in the order they came up.\n"
    "- Only what was said: never add facts, names, dates, numbers, advice or opinions.\n"
    "- Keep names, numbers and dates exactly as said. Put things someone said they need to do last.\n"
    "Answer with JSON only.")
SUMMARY_SCHEMA = {"type": "object", "properties": {"points": {"type": "array", "items": {"type": "string"}}},
                  "required": ["points"]}
SCHEMA = {"type": "object", "properties": {
    "title": {"type": "string"}, "markdown": {"type": "string"},
    "tags": {"type": "array", "items": {"type": "string"}}}, "required": ["title", "markdown", "tags"]}
_NUM = re.compile(r"\d+(?:[.:,]\d+)*")
_SUFFIXES = ("ingly", "edly", "ings", "ing", "ies", "ied", "es", "ed", "ly", "s")


def stem(word: str) -> str:
    """A rough word stem, so fixing grammar is not counted as new words: attending/attended -> attend,
    laughed -> laugh, prompts -> prompt, require/required -> requir."""
    w = word.lower().removesuffix("'s").strip("'-")
    for suf in _SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            w = w[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
            break
    if len(w) > 4 and w.endswith("e"):
        w = w[:-1]
    if len(w) > 4 and w[-1] == w[-2] and w[-1] not in "aeiouls":  # stopped -> stopp -> stop
        w = w[:-1]
    return w


def faithful(spoken: str, written: str) -> tuple[bool, str]:
    """Does the tidied note say what was said, and only that? (False, reason) when not. Words are compared by
    stem: a tense or a plural the AI put right is not a word that was never said (a real note was lost to that)."""
    heard = set(_NUM.findall(spoken))
    for n in _NUM.findall(md.plain_text(written)):
        if n not in heard and n.replace(",", "") not in {h.replace(",", "") for h in heard}:
            return False, f"the number {n} was never said"
    said = {stem(w) for w in words(spoken)}
    kept = {stem(w) for w in words(md.plain_text(written))}
    if len(said) >= 8:
        new = kept - said
        if len(new) > max(3, 0.25 * len(kept)):
            return False, f"{len(new)} words that were never said"
        if len(kept & said) < 0.5 * len(said):
            return False, "half of what was said is missing"
    return True, ""


def summary_ok(spoken: str, points: list[str]) -> tuple[bool, str]:
    """Does a summary say only what was said? A summary is short by design, so only made-up numbers and many
    never-said words count against it."""
    text = " ".join(points)
    heard = {h.replace(",", "") for h in _NUM.findall(spoken)}
    for n in _NUM.findall(text):
        if n.replace(",", "") not in heard:
            return False, f"the number {n} was never said"
    said = {stem(w) for w in words(spoken)}
    kept = {stem(w) for w in words(text)}
    new = kept - said
    if len(new) > max(4, 0.35 * len(kept)):
        return False, f"{len(new)} words that were never said"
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

    def _points(self, text: str, purpose: str) -> list[str]:
        assert self.local_ai is not None
        out = self.local_ai.chat_json(SUMMARY_SYSTEM, f"Spellings of names and terms: "
                                      f"{', '.join(self.vocabulary()[:40]) or '(none)'}\n\n{text}",
                                      SUMMARY_SCHEMA, purpose=purpose, max_out=700,
                                      num_ctx=min(16384, 2048 + len(text) // 2))
        return [re.sub(r"\s+", " ", str(p)).strip().lstrip("-* ").strip() for p in out.get("points") or []
                if str(p).strip()][:7]

    def summarize(self, spoken: str, progress: Callable[[str, float], None] | None = None) -> tuple[list[str], str]:
        """(main points, "") of a recording, or ([], why there is none). Local AI only, part by part for a long one,
        then the parts' points merged; every step is checked against what was said."""
        cleaned = clean_text(spoken, self.vocabulary()) or spoken.strip()
        if (self.mode() if self.mode() in MODES else "local") == "off":
            return [], "local AI is off for voice notes"
        if self.local_ai is None:
            return [], "no local AI"
        if len(cleaned) > AI_MAX_CHARS:
            return [], "too long to summarise"
        pieces = parts(cleaned)
        found: list[str] = []
        try:
            for i, piece in enumerate(pieces):
                if progress:
                    progress("summarizing", i / (len(pieces) + 1))
                found += self._points(f"Recording as transcribed:\n{piece}" if len(pieces) == 1 else
                                      f"Part {i + 1} of {len(pieces)} of the recording, as transcribed:\n{piece}",
                                      "note_summary")
            if len(pieces) > 1 and found:
                found = self._points("Main points of each part of one recording, in order:\n" +
                                     "\n".join(f"- {p}" for p in found), "note_summary_merge") or found[:7]
        except LocalAIError as e:
            log.warning("note summary: local AI failed: %s", e)
            return [], f"local AI failed: {e}"
        if progress:
            progress("summarizing", 1.0)
        if not found:
            return [], "the AI returned nothing"
        ok, why = summary_ok(cleaned, found)
        if not ok:
            log.info("note summary not used (%s)", why)
            return [], f"summary not used ({why})"
        return found, ""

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
             progress: Callable[[str, float], None] | None = None, summarize: bool = False) -> dict[str, Any]:
        """Tidy what was said and save it as a page. Returns the page (with `engine` and `engine_note`).
        `summarize` (an uploaded recording) puts the main points on top, above a divider."""
        t = self.tidy(spoken, progress)
        if summarize:
            points, why = self.summarize(spoken, progress)
            if points:
                t["markdown"] = ("## Summary\n\n" + "\n".join(f"- {p}" for p in points) + "\n\n---\n\n"
                                 + t["markdown"])
            else:
                t["note"] = "; ".join(x for x in (t["note"], f"no summary: {why}") if x)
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
