/* The block model of the notes editor (ADR-054). The host stores a page as Markdown and sends it as blocks
   (host/service/notes/markdown.py); these helpers are what the editor does to blocks as the user types. */
import type { NoteBlock } from "../../api/types";
import { PC } from "../../lib/platform";

export type Kind = "paragraph" | "h1" | "h2" | "h3" | "bullet" | "numbered" | "todo" | "quote" | "callout" | "divider"
  | "code" | "toggle" | "table" | "image" | "task" | "subtask" | "reminder" | "event";
export type Block = NoteBlock & { kind: Kind };

/** Blocks that stand for a real PIP item (the host makes it, notes/items.py): `ref` is its id once made. */
export type ItemKind = "task" | "subtask" | "reminder" | "event";
export const ITEM_KINDS: Kind[] = ["task", "subtask", "reminder", "event"];
export const isItem = (k: Kind): k is ItemKind => ITEM_KINDS.includes(k);
export const LIST_KINDS: Kind[] = ["bullet", "numbered", "todo", ...ITEM_KINDS];
/** Kinds the text editor never types into (they have their own editors). */
export const SOLID_KINDS: Kind[] = ["divider", "table", "image"];
export const MAX_INDENT = 3;

/** The `/` menu: every kind a block can become, with the words it is found by. */
export const COMMANDS: { kind: Kind; label: string; hint: string; words: string }[] = [
  { kind: "paragraph", label: "Text", hint: "Plain writing", words: "text paragraph plain" },
  { kind: "h1", label: "Heading 1", hint: "Big section title", words: "heading h1 title big" },
  { kind: "h2", label: "Heading 2", hint: "Section title", words: "heading h2 subtitle medium" },
  { kind: "h3", label: "Heading 3", hint: "Small heading", words: "heading h3 small" },
  { kind: "todo", label: "To-do", hint: "A checkbox, only on this page", words: "todo to-do check checkbox" },
  { kind: "task", label: "Task", hint: "A real task: Today, the calendar, Pipsphere", words: "task do item" },
  { kind: "subtask", label: "Subtask", hint: "A step of the task above", words: "subtask step sub child" },
  { kind: "event", label: "Event", hint: "On the calendar, sent to your phone", words: "event meeting calendar appointment" },
  { kind: "reminder", label: "Reminder", hint: "Pipsphere reminds you", words: "reminder remind alert bell" },
  { kind: "bullet", label: "Bulleted list", hint: "Points", words: "bullet list unordered points" },
  { kind: "numbered", label: "Numbered list", hint: "Steps in order", words: "numbered list ordered steps" },
  { kind: "quote", label: "Quote", hint: "Someone's words", words: "quote citation" },
  { kind: "callout", label: "Callout", hint: "A box that stands out", words: "callout box info tip note" },
  { kind: "divider", label: "Divider", hint: "A line between parts", words: "divider line rule separator" },
  { kind: "code", label: "Code", hint: "Code or exact text", words: "code snippet mono" },
  { kind: "toggle", label: "Toggle", hint: "Folds its details away", words: "toggle fold collapse details" },
  { kind: "table", label: "Table", hint: "Rows and columns", words: "table grid rows columns" },
  { kind: "image", label: "Image", hint: `A picture from this ${PC}`, words: "image picture photo screenshot" },
];

export function filterCommands(query: string) {
  const q = query.trim().toLowerCase();
  if (!q) return COMMANDS;
  return COMMANDS.filter((c) => c.label.toLowerCase().includes(q) || c.words.split(" ").some((w) => w.startsWith(q)));
}

let seq = 0;
export function newId(): string {
  seq += 1;
  return `new_${Date.now().toString(36)}_${seq}`;
}

export function blank(kind: Kind = "paragraph", body = "", extra: Partial<Block> = {}): Block {
  return { id: newId(), kind, body, ...extra };
}

/** Turn a block into another kind, keeping its text (and its indent only where it means something). */
export function turnInto(b: Block, kind: Kind): Block {
  const out: Block = { id: b.id, kind, body: SOLID_KINDS.includes(kind) && kind !== "image" ? "" : b.body };
  if (LIST_KINDS.includes(kind) && LIST_KINDS.includes(b.kind) && b.indent) out.indent = b.indent;
  if (kind === "subtask") out.indent = Math.max(1, b.indent ?? 1);
  if (kind === "todo") out.checked = false;
  // an item block keeps its item only when it stays the same kind (a task's id means nothing to an event)
  if (kind === b.kind && b.ref) out.ref = b.ref;
  if (kind === "table") out.rows = b.rows ?? [["", "", ""], ["", "", ""], ["", "", ""]];
  if (kind === "image" && b.src) out.src = b.src;
  if (kind === "callout") out.tone = b.tone ?? "note";
  if (kind === "toggle") out.inner = b.inner ?? "";
  if (kind === "code") out.lang = b.lang ?? "";
  return out;
}

/** Markdown typed at the start of a text block changes its kind ("# ", "- ", "1. ", "[] ", "> ", "```", "---"). */
export function shortcut(body: string): { kind: Kind; rest: string; checked?: boolean } | null {
  const rules: [RegExp, Kind, boolean?][] = [
    [/^### /, "h3"], [/^## /, "h2"], [/^# /, "h1"],
    [/^\[ ?\] /, "todo"], [/^- \[ ?\] /, "todo"], [/^\[x\] /i, "todo", true],
    [/^[-*+] /, "bullet"], [/^1[.)] /, "numbered"], [/^> /, "quote"], [/^```$/, "code"], [/^(---|\*\*\*)$/, "divider"],
  ];
  for (const [rx, kind, checked] of rules) {
    const m = rx.exec(body);
    if (m) return { kind, rest: body.slice(m[0].length), checked };
  }
  return null;
}

/** The number a numbered item shows: its place in the run of list items at its indent. */
export function numberOf(blocks: Block[], i: number): number {
  const ind = blocks[i].indent ?? 0;
  let n = 1;
  for (let k = i - 1; k >= 0; k--) {
    const b = blocks[k];
    if (!LIST_KINDS.includes(b.kind)) break;
    const bi = b.indent ?? 0;
    if (bi < ind) break;
    if (bi === ind) {
      if (b.kind !== "numbered") break;
      n += 1;
    }
  }
  return n;
}

/** Move block `from` to sit before index `to` (to = length: last). */
export function move<T>(list: T[], from: number, to: number): T[] {
  if (from === to || from + 1 === to) return list;
  const out = list.slice();
  const [b] = out.splice(from, 1);
  out.splice(to > from ? to - 1 : to, 0, b);
  return out;
}

/** What the user is typing right before the caret: "/head" (a command), "[[Pa" (a link) or "@wat" (a mention). */
export function trigger(text: string, caret: number): { type: "slash" | "link" | "mention"; start: number; query: string } | null {
  const before = text.slice(0, caret);
  const link = /\[\[([^\]\n[]{0,60})$/.exec(before);
  if (link) return { type: "link", start: link.index, query: link[1] };
  const mention = /(^|\s)@([^\s@[\]()]{0,40})$/.exec(before);
  if (mention) return { type: "mention", start: mention.index + mention[1].length, query: mention[2] };
  const slash = /(^|\s)\/([a-z0-9 -]{0,20})$/i.exec(before);
  if (slash && !/\s{2}/.test(slash[2])) return { type: "slash", start: slash.index + slash[1].length, query: slash[2] };
  return null;
}

/** Wrap the selection in a Markdown mark (**, _, `), or put the mark pair at the caret. */
export function wrap(text: string, start: number, end: number, left: string, right = left) {
  const sel = text.slice(start, end);
  const out = text.slice(0, start) + left + sel + right + text.slice(end);
  return { text: out, start: start + left.length, end: start + left.length + sel.length };
}

/** Blocks as the host wants them (no editor-only ids for new blocks). */
export function forSave(blocks: Block[]): Omit<NoteBlock, "position">[] {
  return blocks.map(({ id, kind, body, indent, checked, lang, tone, inner, ref, rows, src }) => ({
    id: id.startsWith("new_") ? "" : id, kind, body,
    ...(indent ? { indent } : {}), ...(checked ? { checked } : {}), ...(lang ? { lang } : {}),
    ...(tone ? { tone } : {}), ...(inner ? { inner } : {}), ...(ref ? { ref } : {}), ...(rows ? { rows } : {}),
    ...(src ? { src } : {}),
  }));
}

/** A page as Markdown text (what "Copy page" and Ctrl+A, Ctrl+C put on the clipboard). */
export function toMarkdown(blocks: Block[]): string {
  return blocks.map((b, i) => {
    const pad = "  ".repeat(b.indent ?? 0);
    switch (b.kind) {
      case "h1": return `# ${b.body}`;
      case "h2": return `## ${b.body}`;
      case "h3": return `### ${b.body}`;
      case "bullet": return `${pad}- ${b.body}`;
      case "numbered": return `${pad}${numberOf(blocks, i)}. ${b.body}`;
      case "todo": case "task": case "subtask": case "reminder": return `${pad}- [${b.checked ? "x" : " "}] ${b.body}`;
      case "event": return `${pad}- ${b.body}`;
      case "table": {
        const rows = b.rows ?? [];
        const line = (r: string[]) => `| ${r.map((c) => c.replace(/\|/g, "\\|") || " ").join(" | ")} |`;
        return rows.length ? [line(rows[0]), `| ${rows[0].map(() => "---").join(" | ")} |`, ...rows.slice(1).map(line)].join("\n") : "";
      }
      case "image": return b.src ? `![${b.body}](${b.src})` : "";
      case "quote": case "callout": return `> ${b.body}`;
      case "divider": return "---";
      case "code": return `\`\`\`${b.lang ?? ""}\n${b.body}\n\`\`\``;
      case "toggle": return b.inner ? `${b.body}\n${b.inner}` : b.body;
      default: return b.body;
    }
  }).join("\n\n");
}

/** Pasted text with line breaks as blocks: "# ", "- ", "1. ", "- [ ] ", "> ", "---" and ``` fences keep their kind. */
export function fromText(text: string): Block[] {
  const out: Block[] = [];
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = /^```(.*)$/.exec(line.trim());
    if (fence) {
      const code: string[] = [];
      i += 1;
      while (i < lines.length && !/^```\s*$/.test(lines[i].trim())) { code.push(lines[i]); i += 1; }
      out.push(blank("code", code.join("\n"), { lang: fence[1].trim() }));
      continue;
    }
    if (!line.trim()) continue;
    const lead = /^ */.exec(line)![0].length;
    const body = line.trim();
    const sc = shortcut(body);
    if (!sc) { out.push(blank("paragraph", body)); continue; }
    const extra: Partial<Block> = {};
    if (LIST_KINDS.includes(sc.kind) && lead >= 2) extra.indent = Math.min(MAX_INDENT, Math.floor(lead / 2));
    if (sc.checked) extra.checked = true;
    out.push(blank(sc.kind, sc.kind === "divider" ? "" : sc.rest, extra));
  }
  return out;
}
