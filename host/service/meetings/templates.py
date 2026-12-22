"""Summary formats ("templates").

Every summary is made the same way first (summarize.py: key points, decisions, action items, outcome, topics),
because action items, the calendar, the graph, search and Obsidian depend on those fields. The template then
decides what the summary *shows*: "pip" (the standard format, the default) shows those fields as they are; any
other template adds one more step that writes its own sections (a stand-up's "Yesterday / Today / Blockers", a
client call's "Needs / Objections / Next steps") from the checked notes and, when it fits, the transcript.
Changing a meeting's format later only reruns that last step.

Built-ins live here; the user's own are JSON files in <data>/templates/ (name,
description, sections with title, instruction and format "paragraph" or "list")."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

DEFAULT = "pip"
FORMATS = ("paragraph", "list")


@dataclass
class Section:
    title: str
    instruction: str
    format: str = "paragraph"


@dataclass
class Template:
    id: str
    name: str
    description: str
    sections: list[Section] = field(default_factory=list)
    builtin: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "sections": [asdict(s) for s in self.sections]}


def _t(tid: str, name: str, desc: str, *sections: tuple[str, str, str]) -> Template:
    return Template(tid, name, desc, [Section(t, i, f) for t, i, f in sections])


BUILTIN: list[Template] = [
    _t("pip", "Standard", "Outcome, summary, key points with times, decisions and action items. Works for any meeting."),
    _t("standup", "Daily stand-up", "What each person did, will do next, and what blocks them.",
       ("Per person", "For each speaker: what they finished, what they will do next, and any blocker. One line each, "
                      "starting with the name.", "list"),
       ("Blockers", "Every blocker or risk raised, who has it, and who offered to help. Empty if none.", "list"),
       ("Follow-ups", "Topics someone said should be discussed after the stand-up.", "list")),
    _t("one_on_one", "1:1", "A one-to-one: how things are going, feedback, growth and agreed next steps.",
       ("How things are going", "2-4 sentences on workload, mood and anything the person raised.", "paragraph"),
       ("Feedback", "Feedback given in either direction, said plainly and kindly.", "list"),
       ("Growth and goals", "Goals, skills or career topics discussed and what was agreed about them.", "list"),
       ("Agreed next steps", "Concrete next steps with who does them and when, as agreed.", "list")),
    _t("project_sync", "Project sync", "Status of the work, risks, decisions and who does what next.",
       ("Status", "Where the project stands: done, in progress, late. Name the parts and the people.", "list"),
       ("Risks and issues", "Risks, problems and dependencies, with who is handling each.", "list"),
       ("Decisions", "What was decided, one line each.", "list"),
       ("Next steps", "Who does what by when.", "list")),
    _t("retro", "Retrospective", "What went well, what didn't, and what the team will change.",
       ("Went well", "Things the team said went well.", "list"),
       ("Didn't go well", "Problems, frustrations and things that slowed the team down.", "list"),
       ("Ideas", "Suggestions for doing things differently.", "list"),
       ("We will change", "The changes the team agreed to try, with an owner each.", "list")),
    _t("client_call", "Client or sales call", "The client's needs, concerns, what was offered and the next steps.",
       ("About the client", "Who they are and their situation, in 2-3 sentences.", "paragraph"),
       ("Needs and goals", "What the client wants to achieve or fix.", "list"),
       ("Concerns and objections", "Doubts, objections, budget or timing issues they raised.", "list"),
       ("What we offered", "Products, prices, proposals or promises made on our side.", "list"),
       ("Next steps", "Agreed next steps on both sides, with dates.", "list")),
    _t("brainstorm", "Brainstorm", "Every idea, grouped, with the ones the group liked most.",
       ("Ideas", "Every distinct idea, grouped by theme, one line each with who suggested it.", "list"),
       ("Favourites", "The ideas the group was most positive about, and why.", "list"),
       ("Open questions", "Questions left open or to research.", "list")),
    _t("webinar", "Webinar or presentation", "A talk or product demo you watched: what was shown, the key claims, "
       "audience questions and what to do with it.",
       ("Overview", "Who presented, what was presented (product, topic or announcement) and for whom, in 2-4 "
                    "sentences.", "paragraph"),
       ("Main points", "The main points in the order they were presented, each with its [mm:ss] time.", "list"),
       ("Features and demos", "Each feature, tool or workflow that was shown or demoed, with what it does. Empty if "
                              "nothing was shown.", "list"),
       ("Numbers and claims", "Figures, results, dates, prices and promises the presenters stated, as they said "
                              "them.", "list"),
       ("Audience questions", "Questions from the audience or chat (Q&A), each with the answer given. Empty if there "
                              "was no Q&A.", "list"),
       ("Takeaways for us", "What the listener should remember, try, follow up on or ask about afterwards.", "list")),
    _t("lecture", "Lecture or class", "Study notes: main ideas, definitions, examples and what to review.",
       ("Main ideas", "The main ideas in the order they were taught.", "list"),
       ("Terms and definitions", "Each term that was defined, with its definition.", "list"),
       ("Examples", "Examples or cases used to explain the ideas.", "list"),
       ("To review", "Homework, deadlines, readings and anything said to be on a test.", "list")),
]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "template"


def validate(raw: dict[str, Any]) -> Template:
    name = " ".join(str(raw.get("name") or "").split())[:60]
    if len(name) < 2:
        raise ValueError("a template needs a name")
    secs = raw.get("sections") or []
    if not isinstance(secs, list) or not 1 <= len(secs) <= 10:
        raise ValueError("a template needs 1 to 10 sections")
    out = []
    for s in secs:
        if not isinstance(s, dict):
            raise ValueError("each section needs a title and an instruction")
        title = " ".join(str(s.get("title") or "").split())[:60]
        instr = " ".join(str(s.get("instruction") or "").split())[:500]
        fmt = str(s.get("format") or "paragraph").lower()
        if len(title) < 2 or len(instr) < 5:
            raise ValueError("each section needs a title and an instruction")
        out.append(Section(title, instr, fmt if fmt in FORMATS else "list" if fmt == "table" else "paragraph"))
    return Template(_slug(str(raw.get("id") or name)), name, " ".join(str(raw.get("description") or "").split())[:200],
                    out, builtin=False)


class Templates:
    """Built-ins plus the user's own (<data>/templates/*.json). A user file with a built-in's id replaces it."""

    def __init__(self, folder: Path) -> None:
        self.dir = folder

    def all(self) -> list[Template]:
        found = {t.id: t for t in BUILTIN}
        if self.dir.is_dir():
            for f in sorted(self.dir.glob("*.json")):
                try:
                    t = validate(json.loads(f.read_text(encoding="utf-8")))
                except (ValueError, OSError) as e:
                    import logging

                    logging.getLogger("pip.templates").warning("template %s skipped: %s", f.name, e)
                    continue
                if t.id != DEFAULT:  # the standard format is part of PIP, not a file
                    found[t.id] = t
        return list(found.values())

    def get(self, tid: str | None) -> Template:
        return next((t for t in self.all() if t.id == (tid or DEFAULT)), BUILTIN[0])

    def save(self, raw: dict[str, Any]) -> Template:
        t = validate(raw)
        if t.id == DEFAULT:
            raise ValueError("pick another name")
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{t.id}.json").write_text(json.dumps({k: v for k, v in t.to_dict().items() if k != "builtin"},
                                                          indent=2), encoding="utf-8")
        return t

    def delete(self, tid: str) -> bool:
        f = self.dir / f"{_slug(tid)}.json"
        if f.is_file():
            f.unlink()
            return True
        return False


# ---- the template step -------------------------------------------------------------------------------------
class JsonLLM(Protocol):
    def chat_json(self, system: str, user: str, schema: dict[str, Any], purpose: str,
                  max_out: int = 1200, num_ctx: int = 8192, think: bool = False) -> dict[str, Any]: ...


PROMPT = """You turn the notes of a meeting into the sections of a "{name}" summary for {who}.
You get the checked notes (summary, key points with [mm:ss] times, decisions, action items) and, when it fits, the
transcript (lines are "[mm:ss] Speaker: words"). Fill every section exactly as its instruction says:
{sections}
Rules: only what was said in THIS meeting; use the speaker names as written; keep [mm:ss] times where they help;
"list" sections are lists of short plain lines (an empty list when there is nothing); "paragraph" sections are
plain sentences. No markdown, no emojis, never invent names, dates or numbers."""


def schema_for(t: Template) -> dict[str, Any]:
    props = {f"s{i}": ({"type": "array", "items": {"type": "string"}} if s.format == "list" else {"type": "string"})
             for i, s in enumerate(t.sections, 1)}
    return {"type": "object", "properties": props, "required": list(props)}


def notes_text(data: dict[str, Any]) -> str:
    parts = [f"Outcome: {data.get('outcome', '')}", f"Summary: {data.get('summary', '')}"]
    if data.get("key_points"):
        parts.append("Key points:\n" + "\n".join(f"- {k}" for k in data["key_points"]))
    if data.get("decisions"):
        parts.append("Decisions:\n" + "\n".join(f"- {d}" for d in data["decisions"]))
    if data.get("action_items"):
        parts.append("Action items:\n" + "\n".join(
            f"- {a.get('task')}" + (f" (owner: {a['owner']})" if a.get("owner") else "")
            + (f" (due: {a['due']})" if a.get("due") else "") for a in data["action_items"]))
    return "\n\n".join(parts)


def apply(llm: JsonLLM, t: Template, data: dict[str, Any], transcript: str, who: str = "the participants",
          max_transcript_tokens: int = 9000) -> dict[str, Any]:
    """The summary dict with this template's sections added (or the standard format: sections removed)."""
    out = {k: v for k, v in data.items() if k not in ("sections", "template", "template_name")}
    if t.id == DEFAULT or not t.sections:
        return {**out, "template": DEFAULT, "template_name": BUILTIN[0].name}
    from .summarize import CTX_MAX, SYSTEM_TOKENS, est_tokens

    sec = "\n".join(f"s{i}. {s.title} ({s.format}): {s.instruction}" for i, s in enumerate(t.sections, 1))
    system = PROMPT.format(name=t.name, who=who, sections=sec)
    body = "Notes:\n" + notes_text(out)
    if transcript and est_tokens(transcript) <= max_transcript_tokens:
        body += "\n\nTranscript:\n" + transcript
    budget = 1800
    got = llm.chat_json(system, body, schema_for(t), "meeting_template", max_out=budget,
                        num_ctx=min(CTX_MAX, ((est_tokens(system + body) + SYSTEM_TOKENS + budget + 1023) // 1024) * 1024))
    sections = []
    for i, s in enumerate(t.sections, 1):
        v = got.get(f"s{i}")
        if s.format == "list":
            items = [" ".join(str(x).split()).lstrip("-*• ")[:400] for x in (v if isinstance(v, list) else [v] if v else [])]
            content: Any = [x for x in items if x and x.lower() not in ("none", "n/a", "-")][:25]
        else:
            content = " ".join(str(v or "").split())[:2500]
        sections.append({"title": s.title, "format": s.format, "content": content})
    return {**out, "template": t.id, "template_name": t.name, "sections": sections}


class KimiJson:
    """Kimi (planner) behind the same chat_json the local AI has, for the template step of a Kimi summary."""

    def __init__(self, planner: Any) -> None:
        self.p = planner

    def chat_json(self, system: str, user: str, schema: dict[str, Any], purpose: str, max_out: int = 1200,
                  num_ctx: int = 8192, think: bool = False) -> dict[str, Any]:
        from ..planner.kimi import extract_json

        content = self.p._call([{"role": "system", "content": system + "\nReturn only a JSON object with the keys "
                                 + ", ".join(schema["properties"]) + "."}, {"role": "user", "content": user}], purpose)
        return dict(json.loads(extract_json(content)))
