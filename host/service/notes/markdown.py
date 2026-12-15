"""Notes are Markdown (ADR-054). The editor works on blocks; this module turns one into the other.

A page is stored as one Markdown text (`notes.body_md`), so the Obsidian vault, search and any other tool read it
as it is. The block kinds and how each is written:

    paragraph   plain text (several lines stay one paragraph)       h1/h2/h3   # / ## / ###
    bullet      - text            numbered   1. text               todo       - [ ] text / - [x] text
    quote       > text            callout    > [!note] text        divider    ---
    code        ```lang ... ```   toggle     <details><summary>text</summary> ... </details>
    table       | a | b |  (a GitHub table, the first row is the header)
    image       ![caption](/api/v1/notes/images/<name>)  (pictures live in <data>/note_images)
    task        - [ ] text <!--pip:task/<id>-->      subtask  - [ ] text <!--pip:step/<id>--> (a step of the task above)
    reminder    - [ ] text <!--pip:reminder/<id>-->  event    - text <!--pip:event/<id>-->
An item block (task, subtask, reminder, event) is a list line that stands for a real PIP item; the comment keeps the
link and Obsidian hides it. Until the item is made the comment has no id (`<!--pip:task-->`).

List items carry an indent (two spaces a level, up to 3). Inline marks stay Markdown inside a block's text:
**bold**, _italic_, `code`, [label](url), [[Another note]] (a link between notes, Obsidian's own syntax) and
[@Title](pip:task/<id>) (a mention of a task or reminder; Obsidian shows it as a link).
No AI and no third-party parser: what is not recognised stays a paragraph, so nothing the user wrote is lost."""
from __future__ import annotations

import re
from typing import Any

from ..storage.db import new_id

KINDS = ("paragraph", "h1", "h2", "h3", "bullet", "numbered", "todo", "quote", "callout", "divider", "code", "toggle",
         "table", "image", "task", "subtask", "reminder", "event")
ITEM_KINDS = ("task", "subtask", "reminder", "event")
LIST_KINDS = ("bullet", "numbered", "todo", *ITEM_KINDS)
CHECK_KINDS = ("todo", "task", "subtask", "reminder")
MAX_ROWS = 60
MAX_COLS = 12
MAX_INDENT = 3
MAX_BLOCKS = 400
MAX_TEXT = 8000
# the editor's first notes (ADR-024 era) had other kinds: kept readable (only when those old rows are upgraded:
# "task" and "event" are item blocks now)
LEGACY = {"heading": "h2", "task": "todo", "event": "callout", "note": "callout"}

_LIST = re.compile(r"^(?P<ind>[ \t]*)(?P<mark>[-*+]|\d{1,3}[.)])\s+(?:\[(?P<chk>[ xX])\]\s?)?(?P<text>.*)$")
_HEAD = re.compile(r"^(?P<h>#{1,6})\s+(?P<text>.*?)\s*#*\s*$")
_RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_FENCE = re.compile(r"^\s{0,3}(?P<f>`{3,}|~{3,})\s*(?P<lang>[\w+#.-]*)\s*$")
_CALLOUT = re.compile(r"^\[!(?P<type>[A-Za-z]+)\][+-]?\s?(?P<text>.*)$")
_SUMMARY = re.compile(r"<summary>(?P<text>.*?)</summary>", re.S | re.I)
WIKI = re.compile(r"\[\[(?P<target>[^\[\]|#\n]+)(?:#[^\[\]|\n]*)?(?:\|(?P<alias>[^\[\]\n]+))?\]\]")
MENTION = re.compile(r"\[@(?P<title>[^\]\n]+)\]\(pip:(?P<kind>task|reminder)/(?P<id>[\w-]+)\)")
ITEM = re.compile(r"\s*<!--\s*pip:(?P<kind>task|step|reminder|event)(?:/(?P<id>[\w-]{1,40}))?\s*-->\s*$")
_ITEM_TAG = {"task": "task", "subtask": "step", "reminder": "reminder", "event": "event"}
_IMAGE = re.compile(r"^!\[(?P<alt>[^\]\n]*)\]\((?P<src>[^)\s]+)\)\s*$")
_IMAGE_SRC = re.compile(r"^(/api/v1/notes/images/[\w.-]{1,80}|https?://[^\s<>\"']{1,500})$")


def _cells(line: str) -> list[str]:
    """The cells of one table row: `| a | b\\|c |` -> ["a", "b|c"]."""
    t = line.strip()
    if t.startswith("|"):
        t = t[1:]
    if t.endswith("|") and not t.endswith("\\|"):
        t = t[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", t)]


def _rows(raw: Any) -> list[list[str]]:
    """A table's rows from the app: strings only, one line each, square (every row as wide as the widest)."""
    rows = [[str(c or "").replace("\r", " ").replace("\n", " ")[:500] for c in r[:MAX_COLS]]
            for r in (raw if isinstance(raw, list) else [])[:MAX_ROWS] if isinstance(r, list)]
    width = max((len(r) for r in rows), default=0)
    if not rows or not width:
        return [["", ""], ["", ""]]
    return [r + [""] * (width - len(r)) for r in rows]


def block(kind: str = "paragraph", text: str = "", **extra: Any) -> dict[str, Any]:
    b: dict[str, Any] = {"id": new_id("blk"), "kind": kind if kind in KINDS else "paragraph", "body": text}
    b.update({k: v for k, v in extra.items() if v not in (None, "", 0, False)})
    return b


def clean_block(raw: dict[str, Any]) -> dict[str, Any]:
    """One block from the app, checked: known kind, bounded text, a sane indent."""
    kind = str(raw.get("kind") or "paragraph")
    kind = kind if kind in KINDS else LEGACY.get(kind, kind)
    text = str(raw.get("text") if raw.get("text") is not None else raw.get("body") or "")[:MAX_TEXT]
    out = block(kind, text.replace("\r\n", "\n"))
    out["id"] = str(raw.get("id") or out["id"])[:40]
    if kind in LIST_KINDS:
        try:
            ind = int(raw.get("indent") or 0)
        except (TypeError, ValueError):
            ind = 0
        if ind:
            out["indent"] = max(0, min(MAX_INDENT, ind))
    if kind == "todo" and raw.get("checked"):
        out["checked"] = True
    if kind == "code" and raw.get("lang"):
        out["lang"] = re.sub(r"[^\w+#.-]", "", str(raw["lang"]))[:20]
    if kind == "callout":
        out["tone"] = re.sub(r"[^a-z]", "", str(raw.get("tone") or "note").lower())[:12] or "note"
    if kind == "toggle":
        out["inner"] = str(raw.get("inner") or "").replace("\r\n", "\n")[:MAX_TEXT]
    if kind in ITEM_KINDS:
        out["body"] = out["body"].replace("\n", " ")
        ref = re.sub(r"[^\w-]", "", str(raw.get("ref") or ""))[:40]
        if ref:
            out["ref"] = ref
        if kind in CHECK_KINDS and raw.get("checked"):
            out["checked"] = True
        try:
            ind = int(raw.get("indent") or 0)
        except (TypeError, ValueError):
            ind = 0
        if kind == "subtask":
            ind = max(1, ind)
        if ind:
            out["indent"] = max(0, min(MAX_INDENT, ind))
    if kind == "table":
        out["body"] = ""
        out["rows"] = _rows(raw.get("rows"))
    if kind == "image":
        src = str(raw.get("src") or "").strip()
        out["body"] = out["body"].replace("\n", " ").replace("]", ")").replace("[", "(")[:300]
        if _IMAGE_SRC.match(src):
            out["src"] = src
    if kind in ("h1", "h2", "h3", "toggle"):
        out["body"] = out["body"].replace("\n", " ")
    return out


# ---- blocks -> Markdown --------------------------------------------------------------------------------------
def _quoted(text: str) -> str:
    return "\n".join(("> " + ln) if ln else ">" for ln in text.split("\n"))


def _one(b: dict[str, Any], number: int) -> str:
    kind, text = b["kind"], str(b.get("body") or "")
    pad = "  " * int(b.get("indent") or 0)
    if kind in ("h1", "h2", "h3"):
        return "#" * int(kind[1]) + " " + text
    if kind == "bullet":
        return pad + "- " + text.replace("\n", "\n" + pad + "  ")
    if kind == "numbered":
        return pad + f"{number}. " + text.replace("\n", "\n" + pad + "   ")
    if kind == "todo":
        return pad + ("- [x] " if b.get("checked") else "- [ ] ") + text.replace("\n", "\n" + pad + "  ")
    if kind in ITEM_KINDS:
        tag = f"<!--pip:{_ITEM_TAG[kind]}{'/' + b['ref'] if b.get('ref') else ''}-->"
        box = "" if kind == "event" else ("[x] " if b.get("checked") else "[ ] ")
        return f"{pad}- {box}{text + ' ' if text else ''}{tag}"
    if kind == "table":
        rows = b.get("rows") or [["", ""]]
        line = lambda r: "| " + " | ".join(c.replace("|", "\\|") or " " for c in r) + " |"  # noqa: E731
        return "\n".join([line(rows[0]), "| " + " | ".join("---" for _ in rows[0]) + " |", *map(line, rows[1:])])
    if kind == "image":
        return f"![{text}]({b['src']})" if b.get("src") else ""
    if kind == "quote":
        return _quoted(text)
    if kind == "callout":
        return _quoted(f"[!{b.get('tone') or 'note'}] " + text)
    if kind == "divider":
        return "---"
    if kind == "code":
        fence = "````" if "```" in text else "```"
        return f"{fence}{b.get('lang') or ''}\n{text}\n{fence}"
    if kind == "toggle":
        inner = str(b.get("inner") or "").strip("\n")
        return f"<details><summary>{text}</summary>\n\n{inner}\n\n</details>" if inner else \
            f"<details><summary>{text}</summary>\n</details>"
    # a paragraph whose text would read as another block is escaped, so it comes back a paragraph
    if re.match(r"^\s*([-*+>#\\|]|!\[|\d{1,3}[.)]\s|```|~~~|<details)", text) or _RULE.match(text):
        text = "\\" + text.lstrip()
    return text


def to_markdown(blocks: list[dict[str, Any]]) -> str:
    out: list[str] = []
    prev: dict[str, Any] | None = None
    counters: dict[int, int] = {}
    for raw in blocks[:MAX_BLOCKS]:
        b = clean_block(raw)
        if (b["kind"] == "paragraph" and not b["body"].strip()) or (b["kind"] == "image" and not b.get("src")):
            prev = None
            counters.clear()
            continue  # an empty line in the editor is just space
        ind = int(b.get("indent") or 0)
        if b["kind"] == "numbered":
            if not (prev and prev["kind"] in LIST_KINDS):
                counters.clear()
            for k in [k for k in counters if k > ind]:
                counters.pop(k)
            counters[ind] = counters.get(ind, 0) + 1
        elif b["kind"] in LIST_KINDS:
            counters.pop(ind, None)
        else:
            counters.clear()
        text = _one(b, counters.get(ind, 1))
        tight = prev is not None and prev["kind"] in LIST_KINDS and b["kind"] in LIST_KINDS
        out.append(("\n" if tight else "\n\n") + text if out else text)
        prev = b
    return "".join(out).strip("\n") + ("\n" if out else "")


# ---- Markdown -> blocks --------------------------------------------------------------------------------------
def _starts_block(line: str) -> bool:
    s = line.strip()
    return bool(_LIST.match(line) or _HEAD.match(s) or _RULE.match(line) or _FENCE.match(line)
                or s.startswith(">") or s.startswith("|") or _IMAGE.match(s) or s.lower().startswith("<details"))


def from_markdown(md: str) -> list[dict[str, Any]]:
    lines = (md or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[dict[str, Any]] = []
    i = 0
    while i < len(lines) and len(blocks) < MAX_BLOCKS:
        line = lines[i]
        s = line.strip()
        if not s:
            i += 1
            continue
        fence = _FENCE.match(line)
        if fence:
            mark, body = fence.group("f"), []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(mark):
                body.append(lines[i])
                i += 1
            blocks.append(block("code", "\n".join(body), lang=fence.group("lang")))
            i += 1
            continue
        if s.lower().startswith("<details"):
            chunk = [line]
            while "</details>" not in chunk[-1].lower() and i + 1 < len(lines):
                i += 1
                chunk.append(lines[i])
            i += 1
            whole = "\n".join(chunk)
            m = _SUMMARY.search(whole)
            title = m.group("text").strip() if m else "Details"
            rest = whole[m.end():] if m else whole.split(">", 1)[-1]
            rest = re.sub(r"</details>\s*$", "", rest.strip(), flags=re.I).strip("\n")
            blocks.append(block("toggle", title, inner=rest.strip()))
            continue
        if s.startswith("|"):
            table = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not re.match(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$", lines[i]):
                    table.append(_cells(lines[i]))
                i += 1
            b = block("table")
            b["rows"] = _rows(table)
            blocks.append(b)
            continue
        pic = _IMAGE.match(s)
        if pic and _IMAGE_SRC.match(pic.group("src")):
            blocks.append(block("image", pic.group("alt"), src=pic.group("src")))
            i += 1
            continue
        if _RULE.match(line):
            blocks.append(block("divider"))
            i += 1
            continue
        head = _HEAD.match(s)
        if head:
            blocks.append(block("h" + str(min(3, len(head.group("h")))), head.group("text")))
            i += 1
            continue
        if s.startswith(">"):
            quoted = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                q = lines[i].strip()[1:]
                quoted.append(q[1:] if q.startswith(" ") else q)
                i += 1
            text = "\n".join(quoted).strip("\n")
            call = _CALLOUT.match(text)
            if call:
                blocks.append(block("callout", call.group("text"), tone=call.group("type").lower()))
            else:
                blocks.append(block("quote", text))
            continue
        item = _LIST.match(line)
        if item:
            ind = len(item.group("ind").replace("\t", "  ")) // 2
            text = [item.group("text")]
            i += 1
            cont = " " * (len(item.group("ind").replace("\t", "  ")) + 2)
            while i < len(lines) and lines[i].startswith(cont) and lines[i].strip() and not _LIST.match(lines[i]):
                text.append(lines[i].strip())
                i += 1
            chk = item.group("chk")
            linked = ITEM.search(text[0])
            if linked:
                kind = {"step": "subtask"}.get(linked.group("kind"), linked.group("kind"))
                blocks.append(block(kind, ITEM.sub("", " ".join(text)).strip(), indent=min(MAX_INDENT, ind),
                                    checked=chk is not None and chk.lower() == "x", ref=linked.group("id")))
                continue
            if chk is not None:
                kind = "todo"
            else:
                kind = "bullet" if item.group("mark") in "-*+" else "numbered"
            blocks.append(block(kind, "\n".join(text), indent=min(MAX_INDENT, ind),
                                checked=chk is not None and chk.lower() == "x"))
            continue
        para = [line[1:] if line.startswith("\\") else line]
        i += 1
        while i < len(lines) and lines[i].strip() and not _starts_block(lines[i]):
            para.append(lines[i])
            i += 1
        blocks.append(block("paragraph", "\n".join(p.rstrip() for p in para)))
    return blocks


def plain_text(md: str) -> str:
    """The words of a page, for search and the AI: marks and link syntax gone, link text kept."""
    t = MENTION.sub(lambda m: m.group("title"), md or "")
    t = WIKI.sub(lambda m: m.group("alias") or m.group("target"), t)
    t = re.sub(r"!?\[([^\]\n]*)\]\([^)\n]*\)", r"\1", t)
    t = re.sub(r"<!--.*?-->", "", t)
    t = re.sub(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$", "", t, flags=re.M)
    t = re.sub(r"\s*(?<!\\)\|\s*", " ", t).replace("\\|", "|")
    t = re.sub(r"</?(details|summary)>", " ", t, flags=re.I)
    t = "\n".join(ln for ln in t.split("\n") if not (_RULE.match(ln) or _FENCE.match(ln)))
    t = re.sub(r"^\\", "", t, flags=re.M)
    t = re.sub(r"^\s*(#{1,6}|>\s*\[![a-z]+\]|>|[-*+]\s+\[[ xX]\]|[-*+]|\d{1,3}[.)])\s*", "", t, flags=re.M)
    t = re.sub(r"(\*\*|__|`{1,3}|~~)", "", t)
    t = re.sub(r"(?<!\w)[*_](\S[^*_\n]*?)[*_](?!\w)", r"\1", t)
    return re.sub(r"[ \t]+", " ", t).strip()


def links(md: str) -> list[str]:
    """The notes this page links to ([[Title]]), each once, in order."""
    seen: dict[str, str] = {}
    for m in WIKI.finditer(md or ""):
        t = m.group("target").strip()
        if t and t.lower() not in seen:
            seen[t.lower()] = t
    return list(seen.values())


def mentions(md: str) -> list[tuple[str, str, str]]:
    """(kind, id, title) of every task and reminder mentioned with @."""
    out: dict[tuple[str, str], str] = {}
    for m in MENTION.finditer(md or ""):
        out.setdefault((m.group("kind"), m.group("id")), m.group("title"))
    return [(k, i, t) for (k, i), t in out.items()]


def rename_links(md: str, old: str, new: str) -> str:
    """[[Old]] and [[Old|alias]] become [[New]] / [[New|alias]] (a page was renamed). Other links stay."""
    def swap(m: re.Match[str]) -> str:
        if m.group("target").strip().lower() != old.strip().lower():
            return m.group(0)
        return f"[[{new}|{m.group('alias')}]]" if m.group("alias") else f"[[{new}]]"
    return WIKI.sub(swap, md or "")


def context_line(md: str, title: str) -> str:
    """The line of `md` that links to `title`, as plain text (shown under a backlink)."""
    for ln in (md or "").split("\n"):
        if any(m.group("target").strip().lower() == title.lower() for m in WIKI.finditer(ln)):
            return plain_text(ln)[:200]
    return ""
