import { Bell, CalendarPlus, Check, ChevronRight, Copy, FilePlus2, FileText, GripVertical, Lightbulb, Plus, SquareCheck, Trash2 } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ChangeEvent, ClipboardEvent, KeyboardEvent, ReactNode } from "react";
import { notesApi } from "../../api/notes";
import type { NoteBrief, NoteMention } from "../../api/types";
import { cn } from "../../lib/utils";
import { Inline } from "./Inline";
import { type Block, COMMANDS, type Kind, LIST_KINDS, MAX_INDENT, blank, filterCommands, fromText, move, numberOf, shortcut,
  toMarkdown, trigger, turnInto, wrap } from "./blocks";

/* The notes editor (ADR-054): one block per paragraph, heading, list item, to-do, quote, callout, divider, code or
   toggle. The block being edited is a plain text area holding Markdown; the others show it formatted. `/` opens the
   block menu, `[[` links a page, `@` mentions a task or reminder, Markdown typed at the start of a line ("# ", "- ",
   "[] ", "> ") changes the block, Ctrl+B / I / E / K mark the selection, the grip drags a block (Alt+Shift+arrows
   move it from the keyboard). No editor library: see ADR-054. */

type Menu = { type: "slash" | "link" | "mention"; id: string; start: number; query: string; index: number };
type Focus = { id: string; caret: number | "end" };
type Promote = "task" | "reminder" | "event";

const TEXT_CLASS: Record<Kind, string> = {
  paragraph: "text-lg leading-[1.75] text-ink-2",
  h1: "text-2xl font-bold leading-tight text-ink",
  h2: "text-xl font-bold leading-snug text-ink",
  h3: "text-lg font-semibold leading-snug text-ink",
  bullet: "text-lg leading-[1.75] text-ink-2",
  numbered: "text-lg leading-[1.75] text-ink-2",
  todo: "text-lg leading-[1.75] text-ink-2",
  quote: "text-lg leading-[1.75] text-ink-2",
  callout: "text-lg leading-[1.7] text-ink",
  divider: "",
  code: "font-mono text-xs leading-relaxed text-ink",
  toggle: "text-sm font-semibold leading-relaxed text-ink",
};
const PLACEHOLDER: Partial<Record<Kind, string>> = {
  h1: "Heading 1", h2: "Heading 2", h3: "Heading 3", todo: "To-do", bullet: "List", numbered: "List",
  quote: "Quote", callout: "Something to stand out", code: "Code", toggle: "Toggle",
};

function AutoText({ className, value, ...p }: React.TextareaHTMLAttributes<HTMLTextAreaElement> & { value: string }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);
  return <textarea ref={ref} rows={1} value={value} spellCheck
    className={cn("block w-full resize-none overflow-hidden bg-transparent outline-none placeholder:text-muted", className)} {...p} />;
}

export function BlockEditor({ blocks, onChange, pages, pageId, onOpenPage, onMention, onPromote }: {
  blocks: Block[]; onChange: (b: Block[]) => void; pages: NoteBrief[]; pageId: string;
  onOpenPage: (title: string) => void; onMention: (kind: string, id: string) => void;
  onPromote: (text: string, as: Promote) => void;
}) {
  const [focused, setFocused] = useState<string | null>(null);
  const [want, setWant] = useState<Focus | null>(null);
  const [menu, setMenu] = useState<Menu | null>(null);
  const [mentions, setMentions] = useState<NoteMention[]>([]);
  const [dragId, setDragId] = useState<string | null>(null);
  const [dropAt, setDropAt] = useState<number | null>(null);
  const [blockMenu, setBlockMenu] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const root = useRef<HTMLDivElement>(null);
  const [ctx, setCtx] = useState<{ x: number; y: number; id: string } | null>(null);
  const [allSel, setAllSel] = useState(false); // Ctrl+A twice: every block is selected, Ctrl+C copies the whole page
  const [copied, setCopied] = useState("");

  // while every block is selected: Ctrl+C / Ctrl+X copy the page as Markdown, any other key lets go
  useEffect(() => {
    if (!allSel) return;
    const key = (e: globalThis.KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && (e.key === "c" || e.key === "x")) {
        e.preventDefault();
        void navigator.clipboard.writeText(toMarkdown(blocks)).then(() => setCopied("Copied the whole page"));
        if (e.key === "x") onChange([blank()]);
      }
      if (e.key !== "Shift" && e.key !== "Control" && e.key !== "Meta") setAllSel(false);
    };
    const click = () => setAllSel(false);
    window.addEventListener("keydown", key, true);
    window.addEventListener("mousedown", click, true);
    return () => { window.removeEventListener("keydown", key, true); window.removeEventListener("mousedown", click, true); };
  }, [allSel, blocks, onChange]);
  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(""), 2200);
    return () => window.clearTimeout(t);
  }, [copied]);
  useEffect(() => {
    if (!ctx) return;
    const close = () => setCtx(null);
    window.addEventListener("mousedown", close);
    window.addEventListener("blur", close);
    return () => { window.removeEventListener("mousedown", close); window.removeEventListener("blur", close); };
  }, [ctx]);

  // put the caret where the last action wants it (after a split, a merge, a move, a new block)
  useLayoutEffect(() => {
    if (!want) return;
    const el = root.current?.querySelector<HTMLElement>(`[data-edit="${want.id}"]`);
    if (!el) return;
    el.focus();
    if (el instanceof HTMLTextAreaElement) {
      const at = want.caret === "end" ? el.value.length : Math.min(want.caret, el.value.length);
      el.setSelectionRange(at, at);
    }
    setWant(null);
  }, [want, blocks, focused]);

  // @mentions ask the host for open tasks and reminders as the user types
  const mentionQuery = menu?.type === "mention" ? menu.query : null;
  useEffect(() => {
    if (mentionQuery === null) return;
    let live = true;
    const t = window.setTimeout(() => {
      void notesApi.mentions(mentionQuery).then((r) => { if (live) setMentions(r.items); }).catch(() => undefined);
    }, 120);
    return () => { live = false; window.clearTimeout(t); };
  }, [mentionQuery]);

  const focusAt = (id: string, caret: number | "end" = "end") => { setFocused(id); setWant({ id, caret }); };
  const idx = (id: string) => blocks.findIndex((b) => b.id === id);
  const set = (next: Block[]) => onChange(next);
  const patch = (id: string, p: Partial<Block>) => set(blocks.map((b) => (b.id === id ? { ...b, ...p } as Block : b)));
  const insertAfter = (i: number, b: Block) => {
    const next = blocks.slice();
    next.splice(i + 1, 0, b);
    set(next);
    focusAt(b.id, 0);
  };
  const remove = (i: number) => set(blocks.filter((_, k) => k !== i).length ? blocks.filter((_, k) => k !== i) : [blank()]);
  const moveBy = (i: number, d: number) => {
    const to = d < 0 ? Math.max(0, i - 1) : Math.min(blocks.length, i + 2);
    set(move(blocks, i, to));
    focusAt(blocks[i].id);
  };

  // text from the clipboard: one line goes in at the caret, several lines become blocks (headings, lists and to-dos kept)
  const insertText = (b: Block, ta: HTMLTextAreaElement, text: string) => {
    const s = ta.selectionStart, t = ta.selectionEnd;
    const clean = text.replace(/\r\n?/g, "\n");
    if (b.kind === "code" || !clean.includes("\n")) {
      patch(b.id, { body: b.body.slice(0, s) + clean + b.body.slice(t) });
      focusAt(b.id, s + clean.length);
      return;
    }
    const parsed = fromText(clean);
    if (!parsed.length) return;
    const before = b.body.slice(0, s), after = b.body.slice(t);
    let head: Block;
    if (before === "" && b.kind === "paragraph") head = { ...parsed.shift()!, id: b.id };
    else if (parsed[0].kind === "paragraph") head = { ...b, body: before + parsed.shift()!.body };
    else head = { ...b, body: before };
    const seq = [head, ...parsed];
    const last = seq[seq.length - 1];
    if (after) {
      if (last.kind === "divider" || last.kind === "code") seq.push(blank("paragraph", after));
      else seq[seq.length - 1] = { ...last, body: last.body + after };
    }
    const next = blocks.slice();
    next.splice(idx(b.id), 1, ...seq);
    set(next);
    focusAt(seq[seq.length - 1].id, "end");
  };
  const ctxAction = async (what: "cut" | "copy" | "paste" | "all") => {
    const id = ctx?.id;
    setCtx(null);
    const ta = id ? root.current?.querySelector<HTMLTextAreaElement>(`textarea[data-edit="${id}"]`) : null;
    const b = blocks.find((x) => x.id === id);
    if (!ta || !b) return;
    ta.focus();
    try {
      if (what === "all") { ta.select(); return; }
      if (what === "paste") { insertText(b, ta, await navigator.clipboard.readText()); return; }
      const sel = ta.value.slice(ta.selectionStart, ta.selectionEnd);
      if (!sel) return;
      await navigator.clipboard.writeText(sel);
      if (what === "cut") { patch(b.id, { body: ta.value.slice(0, ta.selectionStart) + ta.value.slice(ta.selectionEnd) }); focusAt(b.id, ta.selectionStart); }
    } catch { setCopied("The clipboard is blocked here. Use Ctrl+C / Ctrl+V."); }
  };

  // ---- the three menus: / (block kinds), [[ (pages), @ (tasks and reminders) ------------------------------------
  type Item = { key: string; label: ReactNode; hint?: string; run: () => void };
  const menuItems = (): Item[] => {
    if (!menu) return [];
    const i = idx(menu.id);
    const b = blocks[i];
    if (!b) return [];
    const caretEnd = menu.start + 1 + menu.query.length + (menu.type === "link" ? 1 : 0);
    const replace = (insert: string) => {
      const body = b.body.slice(0, menu.start) + insert + b.body.slice(caretEnd);
      patch(b.id, { body });
      setMenu(null);
      focusAt(b.id, menu.start + insert.length);
    };
    if (menu.type === "slash") {
      return filterCommands(menu.query).map((c) => ({
        key: c.kind, label: c.label, hint: c.hint, run: () => {
          const body = b.body.slice(0, menu.start) + b.body.slice(caretEnd);
          setMenu(null);
          if (c.kind === "divider") {
            const next = blocks.slice();
            const after = blank();
            next.splice(i, 1, ...(body.trim() ? [{ ...b, body }, turnInto(b, "divider")] : [turnInto(b, "divider")]), after);
            set(next);
            focusAt(after.id, 0);
            return;
          }
          const turned = { ...turnInto(b, c.kind), body };
          set(blocks.map((x) => (x.id === b.id ? turned : x)));
          if (c.kind === "toggle") setOpen((s) => new Set(s).add(b.id));
          focusAt(b.id, menu.start);
        },
      }));
    }
    if (menu.type === "link") {
      const q = menu.query.trim().toLowerCase();
      const hits = pages.filter((p) => p.id !== pageId && (!q || p.title.toLowerCase().includes(q))).slice(0, 7);
      const items: Item[] = hits.map((p) => ({ key: p.id, label: <><FileText size={14} aria-hidden className="text-muted" />{p.title}</>,
        run: () => replace(`[[${p.title}]]`) }));
      if (q && !pages.some((p) => p.title.toLowerCase() === q)) {
        const title = menu.query.trim();
        items.push({ key: "new", label: <><FilePlus2 size={14} aria-hidden className="text-muted" />New page “{title}”</>,
          hint: "inside this page", run: () => {
            replace(`[[${title}]]`);
            void notesApi.resolve(title, pageId).catch(() => undefined);
          } });
      }
      return items;
    }
    return mentions.map((m) => ({
      key: `${m.kind}:${m.id}`, hint: m.date,
      label: <>{m.kind === "task" ? <SquareCheck size={14} aria-hidden className="text-tint-task-sub" />
        : <Bell size={14} aria-hidden className="text-tint-reminder-sub" />}{m.title}</>,
      run: () => replace(`[@${m.title.replace(/[[\]]/g, "")}](pip:${m.kind}/${m.id})`),
    }));
  };
  const items = menuItems();

  // ---- typing ----------------------------------------------------------------------------------------------
  const onInput = (b: Block, e: ChangeEvent<HTMLTextAreaElement>) => {
    const v = e.target.value;
    const caret = e.target.selectionStart ?? v.length;
    if (b.kind === "paragraph") {
      const sc = shortcut(v);
      if (sc && caret === v.length - sc.rest.length) {
        const turned = { ...turnInto(b, sc.kind), body: sc.kind === "divider" ? "" : sc.rest, ...(sc.checked ? { checked: true } : {}) };
        if (sc.kind === "divider") {
          const i = idx(b.id);
          const after = blank();
          const next = blocks.slice();
          next.splice(i, 1, turned, after);
          set(next);
          focusAt(after.id, 0);
        } else {
          set(blocks.map((x) => (x.id === b.id ? turned : x)));
          focusAt(b.id, 0);
        }
        setMenu(null);
        return;
      }
    }
    patch(b.id, { body: v });
    const t = b.kind === "code" ? null : trigger(v, caret);
    setMenu(t && !(t.type === "slash" && !filterCommands(t.query).length) ? { ...t, id: b.id, index: 0 } : null);
  };

  const onKey = (b: Block, e: KeyboardEvent<HTMLTextAreaElement>) => {
    const ta = e.currentTarget;
    const { selectionStart: s, selectionEnd: t, value } = ta;
    const i = idx(b.id);
    if (menu && menu.id === b.id && items.length) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const d = e.key === "ArrowDown" ? 1 : -1;
        setMenu({ ...menu, index: (menu.index + d + items.length) % items.length });
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        items[Math.min(menu.index, items.length - 1)].run();
        return;
      }
    }
    if (e.key === "Escape") { setMenu(null); setBlockMenu(null); return; }
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === "a" && !e.shiftKey && blocks.length > 1 && s === 0 && t === value.length && value.length > 0) {
      e.preventDefault();  // the block was already all selected: the next Ctrl+A selects the whole page
      ta.blur();
      setAllSel(true);
      return;
    }
    const marks: Record<string, [string, string]> = { b: ["**", "**"], i: ["_", "_"], e: ["`", "`"], k: ["[", "](https://)"] };
    const typedMark: Record<string, [string, string]> = { "*": ["**", "**"], _: ["_", "_"], "`": ["`", "`"] };
    const mark = mod && !e.shiftKey && !e.altKey ? marks[e.key.toLowerCase()] : (!mod && s !== t ? typedMark[e.key] : undefined);
    if (mark && b.kind !== "code") {
      e.preventDefault();
      const w = wrap(value, s, t, mark[0], mark[1]);
      patch(b.id, { body: w.text });
      requestAnimationFrame(() => ta.setSelectionRange(w.start, w.end));
      return;
    }
    if (e.altKey && e.shiftKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      moveBy(i, e.key === "ArrowUp" ? -1 : 1);
      return;
    }
    if (e.key === "Enter" && !e.shiftKey && (b.kind !== "code" || mod)) {
      e.preventDefault();
      if (LIST_KINDS.includes(b.kind) && !value.trim()) {  // an empty list item: leave the list
        if (b.indent) patch(b.id, { indent: b.indent - 1 });
        else set(blocks.map((x) => (x.id === b.id ? turnInto(x, "paragraph") : x)));
        focusAt(b.id, 0);  // a new kind is a new text area: keep the caret in it
        return;
      }
      const before = value.slice(0, s);
      const after = value.slice(t);
      const kind: Kind = LIST_KINDS.includes(b.kind) ? b.kind : "paragraph";
      const nb = blank(kind, b.kind === "code" ? "" : after, LIST_KINDS.includes(b.kind) && b.indent ? { indent: b.indent } : {});
      const next = blocks.slice();
      next[i] = { ...b, body: b.kind === "code" ? value : before };
      next.splice(i + 1, 0, nb);
      set(next);
      focusAt(nb.id, 0);
      return;
    }
    if (e.key === "Backspace" && s === 0 && t === 0) {
      if (b.indent) { e.preventDefault(); patch(b.id, { indent: b.indent - 1 }); return; }
      if (b.kind !== "paragraph") {
        e.preventDefault();
        set(blocks.map((x) => (x.id === b.id ? { ...turnInto(x, "paragraph"), body: x.body } : x)));
        focusAt(b.id, 0);
        return;
      }
      if (i > 0) {
        e.preventDefault();
        const prev = blocks[i - 1];
        if (prev.kind === "divider") { set(blocks.filter((_, k) => k !== i - 1)); focusAt(b.id, 0); return; }
        const next = blocks.filter((_, k) => k !== i);
        next[i - 1] = { ...prev, body: prev.body + value };
        set(next);
        focusAt(prev.id, prev.body.length);
      }
      return;
    }
    if (e.key === "Delete" && s === value.length && t === s && i < blocks.length - 1) {
      const nx = blocks[i + 1];
      if (nx.kind !== "divider" && nx.kind !== "code") {
        e.preventDefault();
        const next = blocks.filter((_, k) => k !== i + 1);
        next[i] = { ...b, body: value + nx.body };
        set(next);
        focusAt(b.id, value.length);
      }
      return;
    }
    if (e.key === "Tab" && LIST_KINDS.includes(b.kind)) {
      e.preventDefault();
      const ind = Math.max(0, Math.min(MAX_INDENT, (b.indent ?? 0) + (e.shiftKey ? -1 : 1)));
      patch(b.id, { indent: ind });
      return;
    }
    if (e.key === "ArrowUp" && !e.shiftKey && i > 0 && value.lastIndexOf("\n", s - 1) === -1 && s === t) {
      e.preventDefault();
      focusAt(blocks[i - 1].id, "end");
      return;
    }
    if (e.key === "ArrowDown" && !e.shiftKey && i < blocks.length - 1 && value.indexOf("\n", t) === -1 && s === t) {
      e.preventDefault();
      focusAt(blocks[i + 1].id, 0);
    }
  };

  // ---- one block ---------------------------------------------------------------------------------------------
  const textArea = (b: Block, extra?: string) => (
    <AutoText data-edit={b.id} aria-label={COMMANDS.find((c) => c.kind === b.kind)?.label ?? "Text"} value={b.body}
      placeholder={b.kind === "paragraph" ? "Type / for commands, [[ to link a page, @ for a task" : PLACEHOLDER[b.kind]}
      className={cn(TEXT_CLASS[b.kind], extra)}
      onChange={(e) => onInput(b, e)} onKeyDown={(e) => onKey(b, e)}
      onPaste={(e: ClipboardEvent<HTMLTextAreaElement>) => {
        const text = e.clipboardData.getData("text/plain");
        if (text.includes("\n") && b.kind !== "code") { e.preventDefault(); insertText(b, e.currentTarget, text); }
      }}
      onContextMenu={(e) => { e.preventDefault(); setCtx({ x: e.clientX, y: e.clientY, id: b.id }); }}
      onBlur={() => { setFocused((f) => (f === b.id ? null : f)); setMenu((m) => (m?.id === b.id ? null : m)); }} />
  );
  const shown = (b: Block, extra?: string) => (
    <div role="textbox" tabIndex={0} aria-label={COMMANDS.find((c) => c.kind === b.kind)?.label ?? "Text"}
      data-block-view={b.id} onClick={() => focusAt(b.id)}
      onFocus={(e) => { if (e.target === e.currentTarget) focusAt(b.id); }}  // not when a link inside takes focus
      className={cn("min-h-[1.6em] cursor-text whitespace-pre-wrap break-words outline-none", TEXT_CLASS[b.kind], extra)}>
      {b.body ? <Inline text={b.body} onPage={onOpenPage} onMention={onMention} /> : <span>&nbsp;</span>}
    </div>
  );
  const body = (b: Block, extra?: string) => (focused === b.id || b.kind === "code" ? textArea(b, extra) : shown(b, extra));

  const content = (b: Block, i: number) => {
    switch (b.kind) {
      case "bullet":
        return <div className="flex gap-2"><span aria-hidden className="mt-[0.7em] h-1.5 w-1.5 shrink-0 rounded-full bg-ink-2" />{body(b)}</div>;
      case "numbered":
        return <div className="flex gap-2"><span aria-hidden className="tabular min-w-5 text-sm leading-relaxed text-muted">{numberOf(blocks, i)}.</span>{body(b)}</div>;
      case "todo":
        return (
          <div className="flex gap-2">
            <button type="button" role="checkbox" aria-checked={!!b.checked} aria-label={`Done: ${b.body || "to-do"}`}
              onClick={() => patch(b.id, { checked: !b.checked })}
              className={cn("mt-[0.3em] flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-[5px]",
                b.checked ? "bg-ok text-on-accent" : "border-2 border-line-strong hover:bg-paper-2")}>
              {b.checked && <Check size={13} strokeWidth={3} aria-hidden />}</button>
            {body(b, b.checked ? "text-done line-through" : undefined)}
          </div>);
      case "quote":
        return <div className="border-l-[3px] border-ink-2 pl-3">{body(b)}</div>;
      case "callout":
        return (
          <div className="flex gap-3 rounded-[10px] bg-paper-2 px-4 py-3">
            <Lightbulb size={18} aria-hidden className="mt-0.5 shrink-0 text-ink-2" />{body(b)}</div>);
      case "divider":
        return (
          <div role="separator" tabIndex={0} data-edit={b.id} aria-label="Divider (Backspace removes it)"
            className="rounded-[6px] py-2 outline-none focus:bg-paper-2"
            onKeyDown={(e) => {
              if (e.key === "Backspace" || e.key === "Delete") { e.preventDefault(); remove(i); if (i > 0) focusAt(blocks[i - 1].id); }
              if (e.key === "Enter") { e.preventDefault(); insertAfter(i, blank()); }
            }}>
            <hr className="border-line-strong" /></div>);
      case "code":
        return (
          <div className="rounded-[10px] bg-paper-2 px-4 py-3">
            <input aria-label="Code language" value={b.lang ?? ""} placeholder="language" onChange={(e) => patch(b.id, { lang: e.target.value })}
              className="mb-1 w-28 bg-transparent text-xs text-muted outline-none" />
            {body(b)}
          </div>);
      case "toggle": {
        const isOpen = open.has(b.id);
        return (
          <div>
            <div className="flex gap-1">
              <button type="button" aria-expanded={isOpen} aria-label={isOpen ? "Fold" : "Unfold"}
                onClick={() => setOpen((s) => { const n = new Set(s); if (n.has(b.id)) n.delete(b.id); else n.add(b.id); return n; })}
                className="mt-[0.25em] flex h-5 w-5 shrink-0 items-center justify-center rounded-[5px] text-muted hover:bg-paper-2">
                <ChevronRight size={15} aria-hidden className={cn("transition-transform", isOpen && "rotate-90")} /></button>
              {body(b)}
            </div>
            {isOpen && (
              <AutoText aria-label="Inside the toggle" value={b.inner ?? ""} placeholder="Details, folded away"
                onChange={(e) => patch(b.id, { inner: e.target.value })}
                className="ml-6 mt-1 text-sm leading-relaxed text-ink-2" />)}
          </div>);
      }
      default:
        return body(b);
    }
  };

  const blockMenuFor = (b: Block, i: number) => (
    <div role="menu" aria-label="Block menu" className="absolute left-0 top-7 z-30 w-60 rounded-[12px] bg-surface p-1.5 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]"
      onMouseDown={(e) => e.preventDefault()}>
      <p className="px-2 pb-1 pt-0.5 text-xs font-semibold text-muted">Turn into</p>
      <div className="grid grid-cols-2 gap-0.5">
        {COMMANDS.filter((c) => c.kind !== "divider").map((c) => (
          <button key={c.kind} type="button" role="menuitem" onClick={() => { set(blocks.map((x) => (x.id === b.id ? turnInto(x, c.kind) : x))); setBlockMenu(null); }}
            className={cn("rounded-[8px] px-2 py-1 text-left text-xs hover:bg-paper-2", b.kind === c.kind && "bg-paper-2 font-semibold")}>{c.label}</button>))}
      </div>
      <div className="my-1 h-px bg-line" />
      {([["Move up", () => moveBy(i, -1), i === 0], ["Move down", () => moveBy(i, 1), i === blocks.length - 1]] as const).map(([label, run, off]) => (
        <button key={label} type="button" role="menuitem" disabled={off} onClick={() => { run(); setBlockMenu(null); }}
          className="block w-full rounded-[8px] px-2 py-1 text-left text-xs hover:bg-paper-2 disabled:opacity-40">{label}</button>))}
      <button type="button" role="menuitem" onClick={() => { insertAfter(i, { ...b, id: blank().id }); setBlockMenu(null); }}
        className="flex w-full items-center gap-2 rounded-[8px] px-2 py-1 text-left text-xs hover:bg-paper-2"><Copy size={13} aria-hidden />Duplicate</button>
      {b.body.trim() && b.kind !== "code" && (["task", "reminder", "event"] as const).map((as) => (
        <button key={as} type="button" role="menuitem" onClick={() => { onPromote(b.body.trim(), as); setBlockMenu(null); }}
          className="flex w-full items-center gap-2 rounded-[8px] px-2 py-1 text-left text-xs hover:bg-paper-2">
          {as === "task" ? <SquareCheck size={13} aria-hidden /> : as === "reminder" ? <Bell size={13} aria-hidden /> : <CalendarPlus size={13} aria-hidden />}
          Make {as === "event" ? "a calendar item" : `a ${as}`}</button>))}
      <button type="button" role="menuitem" onClick={() => { remove(i); setBlockMenu(null); }}
        className="flex w-full items-center gap-2 rounded-[8px] px-2 py-1 text-left text-xs text-danger hover:bg-danger-soft"><Trash2 size={13} aria-hidden />Delete</button>
    </div>
  );

  return (
    <div ref={root} className={cn("relative", allSel && "rounded-[8px] bg-accent-soft")} onDragEnd={() => { setDragId(null); setDropAt(null); }}>
      {blocks.map((b, i) => (
        <div key={b.id} data-block={b.kind} data-block-id={b.id}
          className={cn("group relative -ml-14 flex items-start gap-1 rounded-[8px] py-0.5 pl-14", dragId === b.id && "opacity-40",
            b.kind === "h1" ? "mt-5" : b.kind === "h2" ? "mt-4" : b.kind === "h3" ? "mt-3" : "")}
          style={LIST_KINDS.includes(b.kind) && b.indent ? { paddingLeft: `${3.5 + 1.5 * b.indent}rem` } : undefined}
          onDragOver={(e) => {
            if (!dragId) return;
            e.preventDefault();
            const r = e.currentTarget.getBoundingClientRect();
            setDropAt(e.clientY < r.top + r.height / 2 ? i : i + 1);
          }}
          onDrop={(e) => {
            e.preventDefault();
            const from = dragId ? idx(dragId) : -1;
            if (from >= 0 && dropAt !== null) set(move(blocks, from, dropAt));
            setDragId(null);
            setDropAt(null);
          }}>
          {dropAt === i && <span aria-hidden className="absolute -top-px left-14 right-0 h-0.5 rounded-full bg-today" />}
          {dropAt === blocks.length && i === blocks.length - 1 && <span aria-hidden className="absolute -bottom-px left-14 right-0 h-0.5 rounded-full bg-today" />}
          <span className="absolute left-0 top-0.5 flex gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
            <button type="button" aria-label="Add a block below" title="Add a block below"
              onClick={() => insertAfter(i, blank())} className="flex h-6 w-6 items-center justify-center rounded-[6px] text-muted hover:bg-paper-2">
              <Plus size={15} aria-hidden /></button>
            <button type="button" draggable aria-label="Drag to move, click for options" title="Drag to move, click for options"
              aria-haspopup="menu" aria-expanded={blockMenu === b.id}
              onDragStart={(e) => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", b.id); setDragId(b.id); setBlockMenu(null); }}
              onClick={() => setBlockMenu((m) => (m === b.id ? null : b.id))}
              className="flex h-6 w-5 cursor-grab items-center justify-center rounded-[6px] text-muted hover:bg-paper-2">
              <GripVertical size={15} aria-hidden /></button>
          </span>
          {blockMenu === b.id && blockMenuFor(b, i)}
          <div className="min-w-0 flex-1">{content(b, i)}</div>
          {menu?.id === b.id && items.length > 0 && (
            <div role="listbox" aria-label={menu.type === "slash" ? "Blocks" : menu.type === "link" ? "Link a page" : "Mention a task or reminder"}
              className="absolute left-14 top-full z-30 mt-1 max-h-72 w-72 overflow-y-auto rounded-[12px] bg-surface p-1.5 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]"
              onMouseDown={(e) => e.preventDefault()}>
              {items.map((it, k) => (
                <button key={it.key} type="button" role="option" aria-selected={k === menu.index} onClick={it.run}
                  onMouseEnter={() => setMenu({ ...menu, index: k })}
                  className={cn("flex w-full items-center gap-2 rounded-[8px] px-2 py-1.5 text-left text-sm text-ink",
                    k === menu.index && "bg-paper-2")}>
                  <span className="flex min-w-0 flex-1 items-center gap-2 truncate">{it.label}</span>
                  {it.hint && <span className="shrink-0 text-xs text-muted">{it.hint}</span>}
                </button>))}
            </div>)}
        </div>))}
      {ctx && (
        <div role="menu" aria-label="Edit" style={{ left: ctx.x, top: ctx.y }} onMouseDown={(e) => e.stopPropagation()}
          className="fixed z-50 w-44 rounded-[10px] bg-surface p-1 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]">
          {([["cut", "Cut", "Ctrl+X"], ["copy", "Copy", "Ctrl+C"], ["paste", "Paste", "Ctrl+V"], ["all", "Select all", "Ctrl+A"]] as const).map(([k, label, hint]) => (
            <button key={k} type="button" role="menuitem" onMouseDown={(e) => e.preventDefault()} onClick={() => void ctxAction(k)}
              className="flex w-full items-center justify-between rounded-[7px] px-2.5 py-1.5 text-left text-xs text-ink hover:bg-paper-2">
              {label}<span className="text-xs text-muted">{hint}</span></button>))}
        </div>)}
      {copied && <p role="status" className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-full bg-accent px-4 py-2 text-sm font-semibold text-on-accent">{copied}</p>}
      <button type="button" aria-label="Add a block at the end" onClick={() => {
        const last = blocks[blocks.length - 1];
        if (last && last.kind === "paragraph" && !last.body) focusAt(last.id, 0);
        else insertAfter(blocks.length - 1, blank());
      }} className="mt-1 block h-16 w-full cursor-text" />
    </div>
  );
}
