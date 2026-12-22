"""Meetings as Obsidian notes, written straight into the user's vault (Settings -> Meetings -> Obsidian vault).

Layout (inside the vault, folder "PIP Meetings" by default):
  2026-11-25 1432 Weekly sync.md                  the meeting: frontmatter, summary, decisions, action items
  Transcripts/2026-11-25 1432 Weekly sync (transcript).md   every line, "[mm:ss] **Name**: words"
  Meetings index.md                                one row per meeting: date, people, topics, open actions, gist
  Action items.md                                  every action item, open first, linked to its meeting
  _About these notes.md                            how the folder is organised (for people and AI assistants)

Links make the graph: people become [[Ana]] (named speakers only - "Speaker 01" is not a person), the day becomes
[[2026-11-25]] (Obsidian's daily note), topics from the summary and the user's own vocabulary become [[Q3 budget]].

Hubs (ADR-064): every topic gets a note of its own, `Topics/<topic>.md`, and every recurring series
`Series/<name> (series).md`. A hub lists the newest state first: current decisions and data/tracking/report
changes, then the ones a later meeting replaced (struck through, pointing at the newer meeting), open action items
and the meetings, newest first. Topic wordings joined across meetings (links.py / graph.py) are one hub with the
other wordings as Obsidian `aliases`. Meeting notes carry `series`, `projects` (the user's own vocabulary terms the
meeting mentions), `status` and `changes` in their frontmatter.

The summary note is small on purpose: an assistant answering a question reads the index (one line per meeting),
then the few meeting notes that matter, and opens a transcript only for the exact wording - far fewer tokens than
reading transcripts. PIP rewrites only what it generated: everything under the "My notes" marker is the user's,
and action items ticked in Obsidian stay ticked (and are read back into PIP as done)."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .export import _local, clock, speaker_turns

if TYPE_CHECKING:
    from .links import Links

DEFAULT_FOLDER = "PIP Meetings"
MARK = "%% PIP: everything below this line is yours - PIP never changes it %%"
_BAD = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f]+')
_DEFAULT_SPEAKER = re.compile(r"Speaker \d+")
_TASK = re.compile(r"^- \[([ xX])\] (.+)$")


def safe_name(s: str, n: int = 80) -> str:
    """A file name / link target Obsidian and Windows both accept."""
    out = " ".join(_BAD.sub(" ", s).split())[:n].strip(" .")
    return out or "Untitled"


def link(name: str) -> str:
    target = safe_name(name, 60)
    shown = name.replace("|", "/").replace("]", ")").replace("[", "(")
    return f"[[{target}]]" if target == shown else f"[[{target}|{shown}]]"


def is_person(name: str) -> bool:
    return bool(name.strip()) and not _DEFAULT_SPEAKER.fullmatch(name.strip())


def q(s: Any) -> str:
    """A YAML scalar: JSON strings are valid double-quoted YAML."""
    return json.dumps(s, ensure_ascii=False)


def note_stem(meeting: dict[str, Any]) -> str:
    start = _local(meeting.get("started_at"), meeting["timezone"])
    return safe_name(f"{start.strftime('%Y-%m-%d %H%M') + ' ' if start else ''}{meeting['title']}", 90)


def projects_for(meeting: dict[str, Any], segments: list[dict[str, Any]], vocabulary: list[str]) -> list[str]:
    """The user's own vocabulary words (their projects, systems, clients) that come up in the meeting, not people."""
    people = {sp["name"].lower() for sp in meeting.get("speakers", [])}
    text = " ".join(s["text"] for s in segments) + " " + json.dumps(meeting.get("summary") or {})
    return [w for w in dict.fromkeys(vocabulary)
            if w.lower() not in people and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I)][:12]


def topics_for(meeting: dict[str, Any], segments: list[dict[str, Any]], vocabulary: list[str],
               links: Links | None = None) -> list[str]:
    """The summary's topics (named after their joined subject when `links` knows it, so every meeting links the
    same hub), plus the user's own vocabulary words that come up in the meeting (not people)."""
    people = {sp["name"].lower() for sp in meeting.get("speakers", [])}
    subject = {w.lower(): name for name, ws in (links.aliases if links else {}).items() for w in ws}
    out: dict[str, str] = {}
    for t in (meeting.get("summary") or {}).get("topics") or []:
        t = subject.get(t.lower(), t)
        if t.lower() not in people:
            out.setdefault(t.lower(), t)
    for w in projects_for(meeting, segments, vocabulary):
        out.setdefault(w.lower(), w)
    return list(out.values())[:12]


def status_of(meeting: dict[str, Any]) -> str:
    """archived | open (action items left) | done | transcribed (no summary yet)."""
    if meeting.get("archived"):
        return "archived"
    summary = meeting.get("summary")
    if not summary:
        return "transcribed"
    left = [a for a in summary.get("action_items") or [] if not a.get("done") and a.get("status") != "dismissed"]
    return "open" if left else "done"


def series_link(name: str) -> str:
    return link(f"{name} (series)")


def _replaced_md(later: dict[str, str] | None, links: Links | None) -> str:
    if not later or links is None:
        return ""
    newer = links.meetings.get(later["meeting_id"]) or {}
    ref = f"[[{Path(newer['vault_note']).stem}|{later['title']}]]" if newer.get("vault_note") else later["title"]
    return f" → replaced {later['date']} in {ref}: {later['text']}"


STATUS_NOTE = {"task": "task in Pipsphere", "reminder": "reminder in Pipsphere", "parked": "parked in Pipsphere",
               "dismissed": "dismissed"}


def _action_line(a: dict[str, Any], done: bool) -> str:
    """"- [ ] Send the deck — [[Jordan]], due Friday 📅 2026-11-27 (task in PIP)": the date in the Obsidian Tasks
    plugin's format, so the item shows up in Tasks queries and calendars too."""
    extra = []
    if a.get("owner"):
        extra.append(link(a["owner"]) if is_person(a["owner"]) else a["owner"])
    if a.get("due"):
        extra.append(f"due {a['due']}")
    line = f"- [{'x' if done else ' '}] {a['task']}" + (f" — {', '.join(extra)}" if extra else "")
    if a.get("due_date"):
        line += f" 📅 {a['due_date']}"
    if STATUS_NOTE.get(a.get("status") or ""):
        line += f" ({STATUS_NOTE[a['status']]})"
    return line


def render_note(meeting: dict[str, Any], segments: list[dict[str, Any]], vocabulary: list[str],
                transcript: str | None = None, mine: str = "", links: Links | None = None) -> str:
    """The meeting note. `transcript` = stem of the separate transcript note; None puts the transcript inline
    (the single-file Markdown download). `links`: series, joined topic names and replaced items (links.py)."""
    start = _local(meeting.get("started_at"), meeting["timezone"])
    end = _local(meeting.get("ended_at"), meeting["timezone"])
    summary = meeting.get("summary") or {}
    people = [sp["name"] for sp in meeting.get("speakers", []) if is_person(sp["name"])]
    topics = topics_for(meeting, segments, vocabulary, links)
    projects = projects_for(meeting, segments, vocabulary)
    series = links.series.get(meeting["id"]) if links else None
    changes = [c for c in summary.get("changes") or [] if isinstance(c, dict) and c.get("change")]
    actions = summary.get("action_items") or []
    fm = ["---", "type: meeting", f"title: {q(meeting['title'])}"]
    if start:
        fm += [f"date: {start.date().isoformat()}", f"start: {start.strftime('%Y-%m-%dT%H:%M')}"]
    if end:
        fm.append(f"end: {end.strftime('%Y-%m-%dT%H:%M')}")
    fm.append(f"duration_min: {round(meeting.get('duration_s', 0) / 60)}")
    fm += ["attendees:", *[f"  - {q(link(p))}" for p in people]] if people else ["attendees: []"]
    fm += ["topics:", *[f"  - {q(link(t))}" for t in topics]] if topics else ["topics: []"]
    fm += ["projects:", *[f"  - {q(link(t))}" for t in projects]] if projects else ["projects: []"]
    if series:
        fm.append(f"series: {q(series_link(series))}")
    fm.append(f"status: {status_of(meeting)}")
    if changes:
        fm.append(f"changes: {len(changes)}")
    fm += ["tags:", "  - meeting", "  - pip"]
    if meeting.get("archived"):
        fm.append("archived: true")
    if summary:
        fm.append(f"summary_by: {q(meeting.get('summary_engine') or 'unknown')}")
        fm.append(f"open_actions: {sum(1 for a in actions if not a.get('done'))}")
    if transcript:
        fm.append(f"transcript: {q(f'[[{transcript}]]')}")
    fm += [f"pip_id: {meeting['id']}", "---", ""]

    md = [f"# {meeting['title']}", ""]
    facts = []
    if start:
        facts.append(f"[[{start.date().isoformat()}]] {start.strftime('%H:%M')}" + (end.strftime("–%H:%M") if end else ""))
    facts.append(clock(meeting.get("duration_s", 0)))
    if people:
        facts.append("with " + ", ".join(link(p) for p in people))
    md += [" · ".join(facts), ""]
    if topics:
        md += ["Topics: " + ", ".join(link(t) for t in topics), ""]
    if series:
        md += [f"Series: {series_link(series)}", ""]
    if summary:
        md += ["## Summary", "", summary.get("summary", ""), ""]
        if summary.get("outcome"):
            md += [f"**Outcome:** {summary['outcome']}", ""]
        for sec in summary.get("sections") or []:  # the meeting's summary format (templates.py)
            body = sec.get("content")
            md += [f"## {sec.get('title', '')}", "",
                   *([f"- {x}" for x in body] or ["- (none)"] if isinstance(body, list) else [str(body or "")]), ""]
        if summary.get("key_points"):
            md += ["## Key points", "", *[f"- {k}" for k in summary["key_points"]], ""]
        if summary.get("decisions"):
            md += ["## Decisions", "", *[f"- {d}" + _replaced_md(links.superseded_by(meeting["id"], str(d))
                                                                 if links else None, links)
                                         for d in summary["decisions"]], ""]
        if changes:
            md += ["## Changes agreed", "",
                   *[f"- **{c.get('area') or 'other'}**: {c['change']}" + (f" ({c['said_at']})" if c.get("said_at") else "")
                     + _replaced_md(links.superseded_by(meeting["id"], str(c["change"])) if links else None, links)
                     for c in changes], ""]
        if actions:
            md += ["## Action items", "", *[_action_line(a, bool(a.get("done"))) for a in actions], ""]
    elif meeting.get("summary_status") in ("QUEUED", "SUMMARIZING"):
        md += ["## Summary", "", "_Being summarised on this computer..._", ""]
    if meeting.get("notes"):
        md += ["## Notes from the meeting", "", meeting["notes"], ""]
    names = {sp["key"]: sp["name"] for sp in meeting.get("speakers", [])}
    turns = speaker_turns(segments, names)
    if transcript:
        md += ["## Transcript", "", f"[[{transcript}|Full transcript]] ({len(turns)} turns)", ""]
    else:
        md += ["## Transcript", "", *[f"[{clock(t)}] **{n}**: {x}\n" for n, t, x in turns]]
    md += ["## My notes", "", MARK, mine.lstrip("\n") if mine.strip() else ""]
    return "\n".join(fm + md).rstrip() + "\n"


def render_transcript(meeting: dict[str, Any], segments: list[dict[str, Any]], note: str) -> str:
    start = _local(meeting.get("started_at"), meeting["timezone"])
    names = {sp["key"]: sp["name"] for sp in meeting.get("speakers", [])}
    fm = ["---", "type: meeting-transcript", f"meeting: {q(f'[[{note}]]')}"]
    if start:
        fm.append(f"date: {start.date().isoformat()}")
    fm += [f"pip_id: {meeting['id']}", "---", ""]
    body = [f"# {meeting['title']} — transcript", "", f"Back to [[{note}]].", ""]
    body += [f"[{clock(t)}] **{n}**: {x}\n" for n, t, x in speaker_turns(segments, names)]
    return "\n".join(fm + body).rstrip() + "\n"


def _gist(summary: dict[str, Any] | None, n: int = 140) -> str:
    text = " ".join(str((summary or {}).get("summary") or "").split())
    first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return (first[: n - 1] + "…" if len(first) > n else first).replace("|", "/")


def render_index(meetings: list[dict[str, Any]], now: datetime) -> str:
    rows = ["| When | Meeting | People | Topics | Open | Gist |", "|---|---|---|---|---|---|"]
    for m in meetings:
        start = _local(m.get("started_at"), m["timezone"])
        stem = Path(m["vault_note"]).stem
        people = ", ".join(sp["name"] for sp in m.get("speakers", []) if is_person(sp["name"]))
        topics = ", ".join((m.get("summary") or {}).get("topics") or [])
        open_n = sum(1 for a in (m.get("summary") or {}).get("action_items") or [] if not a.get("done"))
        title = m["title"].replace("|", "/")
        rows.append(f"| {start.strftime('%Y-%m-%d %H:%M') if start else ''} | [[{stem}\\|{title}]] | "
                    f"{people.replace('|', '/')} | {topics.replace('|', '/')} | {open_n} | {_gist(m.get('summary'))} |")
    return "\n".join(["---", "type: pip-meetings-index", f"updated: {now.strftime('%Y-%m-%dT%H:%M')}", "---", "",
                      "# Meetings", "",
                      "Newest first. Open a meeting for its summary, decisions and action items; the full transcript "
                      "is linked from each meeting. See [[Action items]] for everything still to do.", "", *rows]) + "\n"


def render_actions(meetings: list[dict[str, Any]], now: datetime) -> str:
    open_, done = [], []
    for m in meetings:
        start = _local(m.get("started_at"), m["timezone"])
        ref = f"[[{Path(m['vault_note']).stem}|{m['title'].replace('|', '/').replace(']', ')')}]]"
        day = start.date().isoformat() if start else ""
        for a in (m.get("summary") or {}).get("action_items") or []:
            extra = ", ".join(x for x in (a.get("owner") or "", f"due {a['due']}" if a.get("due") else "") if x)
            line = f"- {a['task']}" + (f" — {extra}" if extra else "") + f" · {ref} ({day})"
            (done if a.get("done") else open_).append(line + (" · parked in Pipsphere" if a.get("parked") else ""))
    return "\n".join(["---", "type: pip-action-items", f"updated: {now.strftime('%Y-%m-%dT%H:%M')}", "---", "",
                      "# Action items from meetings", "",
                      "Tick items in each meeting's note; this list is rebuilt from them.", "",
                      "## Open", "", *(open_ or ["Nothing open."]), "", "## Done", "", *(done or ["Nothing yet."])]) + "\n"


def _about(name: str, text: str, aliases: list[str]) -> bool:
    """An item belongs on a topic's hub when it shares a content word with the topic (or one of its wordings)."""
    from .graph import core

    words = set().union(*(core(x) for x in [name, *aliases]))
    return bool(words & core(text))


def render_hub(kind: str, name: str, meetings: list[dict[str, Any]], links: Links, now: datetime,
               aliases: list[str], mine: str = "") -> str:
    """A topic or series hub: the newest state first (ADR-064)."""
    rows = sorted(meetings, key=lambda m: str(m.get("started_at") or ""), reverse=True)

    def ref(m: dict[str, Any]) -> str:
        return f"[[{Path(m['vault_note']).stem}|{m['title'].replace('|', '/').replace(']', ')')}]]"

    def day(m: dict[str, Any]) -> str:
        start = _local(m.get("started_at"), m.get("timezone") or "UTC")
        return start.date().isoformat() if start else ""

    def mine_item(text: str) -> bool:  # a series hub takes everything; a topic hub what is about the topic
        return kind == "series" or _about(name, text, aliases)

    current, replaced, open_items = [], [], []
    for m in rows:
        sm = m.get("summary") or {}
        items = [("decision", str(d)) for d in sm.get("decisions") or []]
        items += [(f"{c.get('area') or 'other'} change", str(c["change"])) for c in sm.get("changes") or []
                  if isinstance(c, dict) and c.get("change")]
        for what, text in items:
            if not mine_item(text):
                continue
            later = links.superseded_by(m["id"], text)
            if later:
                replaced.append(f"- ~~{text}~~ ({what}, {day(m)}, {ref(m)}){_replaced_md(later, links)} #superseded")
            else:
                current.append(f"- {text} ({what}, {day(m)}, {ref(m)})")
        for a in sm.get("action_items") or []:
            if not a.get("done") and a.get("status") != "dismissed" and mine_item(str(a.get("task") or "")):
                owner = f" — {a['owner']}" if a.get("owner") else ""
                open_items.append(f"- [ ] {a['task']}{owner} ({day(m)}, {ref(m)})")
    fm = ["---", f"type: pip-{kind}", f"title: {q(name)}"]
    fm += ["aliases:", *[f"  - {q(a)}" for a in aliases]] if aliases else []
    fm += [f"meetings: {len(rows)}", f"latest: {day(rows[0]) if rows else ''}", f"updated: {now.strftime('%Y-%m-%dT%H:%M')}",
           "tags:", "  - pip", f"  - pip-{kind}", "---", ""]
    what = "series of meetings" if kind == "series" else "topic"
    md = [f"# {name}", "",
          f"Every meeting about this {what}, newest first. Written by Pipsphere: the current state comes first; decisions and "
          "changes a later meeting replaced are struck through and point at the newer one (found by matching words, "
          "so check the meeting when it matters).", ""]
    md += ["## Current", "", *(current or ["Nothing decided or changed yet."]), ""]
    if replaced:
        md += ["## Replaced by a later meeting", "", *replaced, ""]
    if open_items:
        md += ["## Open action items", "", *open_items, ""]
    md += ["## Meetings", ""]
    for m in rows:
        gist = _gist(m.get("summary"), 160)
        md.append(f"- {day(m)} {ref(m)}" + (f" — {gist}" if gist else ""))
    md += ["", "## My notes", "", MARK, mine.lstrip("\n") if mine.strip() else ""]
    return "\n".join(fm + md).rstrip() + "\n"


ABOUT = f"""---
type: pip-readme
---
# About these notes

Pipsphere (the desk companion) writes one note per recorded meeting into this folder, after transcribing it and
summarising it on this computer.

How to find things - also the cheapest order for an AI assistant reading this vault:
1. [[Meetings index]]: one line per meeting (when, who, topics, open action items, one-sentence gist).
2. The meeting note: summary, decisions, action items with owners. Frontmatter: `date`, `attendees`, `topics`,
   `open_actions`, `pip_id`, `transcript`.
3. `Transcripts/... (transcript).md` only for exact wording: lines are `[mm:ss] **Name**: words`.
4. [[Action items]]: every action item across meetings, open first.

People are links (`[[Ana]]`) and so are topics and days (`[[2026-11-25]]`), so backlinks show every meeting
with someone or about something. Each topic has a hub in `Topics/` and each recurring series one in `Series/`:
the current decisions and changes first, newest first, then what a later meeting replaced -
read a hub before older meetings to know the latest state. Pipsphere rewrites its own notes when a meeting changes; text under the
"{MARK}" line and ticked action items are kept.
"""


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".pip-tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def read_existing(path: Path) -> tuple[str, set[str]]:
    """(the user's text under the marker, lower-cased action items ticked above it) of an existing note."""
    if not path.exists():
        return "", set()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return "", set()
    head, sep, mine = text.partition(MARK)
    ticked = set()
    for line in head.splitlines():
        mt = _TASK.match(line.strip())
        if mt and mt.group(1) in "xX":
            ticked.add(mt.group(2).split(" — ")[0].strip().lower())
    return (mine if sep else ""), ticked


class ObsidianVault:
    def __init__(self, root: Path, folder: str = DEFAULT_FOLDER) -> None:
        self.root = root
        self.folder = safe_name(folder or DEFAULT_FOLDER, 60)

    @property
    def dir(self) -> Path:
        return self.root / self.folder

    def paths(self, meeting: dict[str, Any]) -> tuple[str, str]:
        stem = note_stem(meeting)
        return f"{self.folder}/{stem}.md", f"{self.folder}/Transcripts/{stem} (transcript).md"

    def write_meeting(self, meeting: dict[str, Any], segments: list[dict[str, Any]], vocabulary: list[str],
                      links: Links | None = None) -> tuple[str, set[str]]:
        """Write (or rewrite) the meeting's note + transcript. Returns (note path relative to the vault, action items
        ticked in Obsidian, lower-cased). A renamed meeting moves its files when the new name is free."""
        rel, rel_t = self.paths(meeting)
        old = meeting.get("vault_note")
        if old and old != rel and (self.root / old).exists() and not (self.root / rel).exists():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            os.replace(self.root / old, self.root / rel)
            old_t = f"{self.folder}/Transcripts/{Path(old).stem} (transcript).md"
            if (self.root / old_t).exists() and not (self.root / rel_t).exists():
                os.replace(self.root / old_t, self.root / rel_t)
        mine, ticked = read_existing(self.root / rel)
        summary = meeting.get("summary") or {}
        for a in summary.get("action_items") or []:
            if a["task"].strip().lower() in ticked:
                a["done"] = True
        _atomic_write(self.root / rel_t, render_transcript(meeting, segments, Path(rel).stem))
        _atomic_write(self.root / rel, render_note(meeting, segments, vocabulary, Path(rel_t).stem, mine, links))
        return rel, ticked

    def write_overview(self, meetings: list[dict[str, Any]], now: datetime, links: Links | None = None) -> None:
        """meetings: newest first, each with summary, speakers and vault_note. With `links`, the topic and series
        hubs too."""
        listed = [m for m in meetings if m.get("vault_note") and not m.get("archived")]
        _atomic_write(self.dir / "Meetings index.md", render_index(listed, now))
        _atomic_write(self.dir / "Action items.md", render_actions(listed, now))
        _atomic_write(self.dir / "_About these notes.md", ABOUT)
        if links is not None:
            self.write_hubs(listed, now, links)

    def write_hubs(self, listed: list[dict[str, Any]], now: datetime, links: Links) -> int:
        """Topics/<topic>.md and Series/<name> (series).md for every subject and series with a written meeting.
        Text under the marker stays the user's. Returns how many hubs were written."""
        shown = {m["id"]: m for m in listed}
        n = 0
        subjects: dict[str, list[str]] = {}
        for mid, names in links.subjects.items():
            if mid in shown:
                for name in names:
                    subjects.setdefault(name, []).append(mid)
        for name, mids in subjects.items():
            path = self.dir / "Topics" / f"{safe_name(name, 60)}.md"
            mine, _ = read_existing(path)
            _atomic_write(path, render_hub("topic", name, [shown[i] for i in mids], links, now,
                                           sorted(links.aliases.get(name, set()), key=str.lower), mine))
            n += 1
        series: dict[str, list[str]] = {}
        for mid, name in links.series.items():
            if mid in shown:
                series.setdefault(name, []).append(mid)
        for name, mids in series.items():
            path = self.dir / "Series" / f"{safe_name(name + ' (series)', 70)}.md"
            mine, _ = read_existing(path)
            _atomic_write(path, render_hub("series", name, [shown[i] for i in mids], links, now, [], mine))
            n += 1
        return n


def detected_vaults() -> list[str]:
    """Vaults Obsidian knows about on this PC (its own obsidian.json), most recently opened first."""
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    cfg = Path(base) / "obsidian" / "obsidian.json"
    try:
        vaults = json.loads(cfg.read_text(encoding="utf-8")).get("vaults") or {}
    except (OSError, ValueError):
        return []
    items = sorted(vaults.values(), key=lambda v: -int(v.get("ts") or 0))
    return [str(v["path"]) for v in items if v.get("path") and Path(str(v["path"])).is_dir()]
