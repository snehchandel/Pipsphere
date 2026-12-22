import { Bell, CalendarPlus, Check, ChevronRight, Copy, FilePlus2, FileText, GripVertical, Lightbulb, Plus, SquareCheck, Trash2 } from "lucide-react";
import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import type { ChangeEvent, ClipboardEvent, DragEvent, KeyboardEvent, ReactNode, Ref } from "react";
import { useNavigate } from "react-router-dom";
import { useLive } from "../../api/live";
import { notesApi } from "../../api/notes";
import type { NoteBrief, NoteItem, NoteMention } from "../../api/types";
import { cn, todayIso } from "../../lib/utils";
import { ImageBlock } from "./ImageBlock";
import { Inline } from "./Inline";
import { ItemBlock, type ItemPatch } from "./ItemBlock";
import { TableBlock } from "./TableBlock";
import type { Insert } from "./Toolbar";
import { type Block, COMMANDS, type ItemKind, type Kind, LIST_KINDS, MAX_INDENT, SOLID_KINDS, blank, filterCommands, fromText,
  isItem, move, numberOf, shortcut, toMarkdown, trigger, turnInto, wrap } from "./blocks";
import { MOD } from "../../lib/platform";

/** What the toolbar asks of the editor: put a block where the user is. */
export type EditorHandle = { insert: (k: Insert) => void; addImages: (files: File[]) => void };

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
  task: "text-lg font-medium leading-[1.6] text-ink",
  subtask: "text-base leading-[1.6] text-ink-2",
  reminder: "text-lg font-medium leading-[1.6] text-ink",
  event: "text-lg font-medium leading-[1.6] text-ink",
  table: "",
  image: "",
};
const PLACEHOLDER: Partial<Record<Kind, string>> = {
  h1: "Heading 1", h2: "Heading 2", h3: "Heading 3", todo: "To-do", bullet: "List", numbered: "List",
  quote: "Quote", callout: "Something to stand out", code: "Code", toggle: "Toggle",
  task: "Task", subtask: "Subtask", reminder: "Reminder", event: "Event",
};
const IMAGE_FILE = /^image\/(png|jpe?g|gif|webp)$/;
const refKey = (b: Block) => `${b.kind}:${b.ref}`;
/** The words of a line as an item's name: link and mark syntax gone. */
const plain = (t: string) => t.replace(/\[@([^\]]+)\]\([^)]*\)/g, "$1").replace(/\[\[([^\]|]+)(\|[^\]]+)?\]\]/g, "$1")
  .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/[*_`]/g, "").replace(/\s+/g, " ").trim().slice(0, 120);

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

export function BlockEditor({ blocks, onChange, pages, pageId, onOpenPage, onMention, onPromote, handle, onFlash, onNewPage }: {
  blocks: Block[]; onChange: (b: Block[]) => void; pages: NoteBrief[]; pageId: string;
  onOpenPage: (title: string) => void; onMention: (kind: string, id: string) => void;
  onPromote: (text: string, as: Promote) => void; handle?: Ref<EditorHandle>; onFlash?: (msg: string) => void;
  /** "Page inside" from the toolbar: make the page and give back its title for a [[link]] */
  onNewPage?: () => Promise<string | null>;
}) {
  const nav = useNavigate();
  const { state } = useLive();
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
  const [linked, setLinked] = useState<Record<string, NoteItem>>({});
  const [making, setMaking] = useState<Set<string>>(() => new Set());
  const lastFocus = useRef<string | null>(null);  // the block the toolbar puts things after
  const latest = useRef(blocks);
  useLayoutEffect(() => { latest.current = blocks; }, [blocks]);
  const [imageFor, setImageFor] = useState<string | null>(null);
  const pickImage = (after: string | null) => { setImageFor(after); document.getElementById(`note-pic-${pageId}`)?.click(); };
  const flash = useCallback((m: string) => (onFlash ? onFlash(m) : setCopied(m)), [onFlash]);
  const changeLatest = useCallback((fn: (b: Block[]) => Block[]) => onChange(fn(latest.current)), [onChange]);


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
  // the items the page's item blocks stand for: what they look like now (another tab may have changed them)
  const refs = blocks.filter((b) => isItem(b.kind) && b.ref).map(refKey).sort().join(",");
  const rev = state?.revision;
  useEffect(() => {
    if (!refs) return;
    let live = true;
    void notesApi.items(refs.split(",")).then((r) => {
      if (!live) return;
      setLinked(r.items);
      // the item's name and done state are the truth: a block not being edited follows them
      const editing = document.activeElement?.getAttribute("data-edit");
      const cur = latest.current;
      let changed = false;
      const next = cur.map((b) => {
        const it = b.ref ? r.items[refKey(b)] : undefined;
        if (!it || it.gone || b.id === editing) return b;
        const title = it.title ?? b.body;
        const done = !!it.done;
        if (plain(b.body) === title && !!b.checked === done) return b;
        changed = true;
        return { ...b, body: plain(b.body) === title ? b.body : title, checked: b.kind === "event" ? undefined : done };
      });
      if (changed) onChange(next);
    }).catch(() => undefined);
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refs, rev]);

  /** The task a subtask belongs to: the nearest task above it at a smaller indent. */
  const parentOf = (list: Block[], id: string): Block | undefined => {
    const i = list.findIndex((b) => b.id === id);
    const ind = list[i]?.indent ?? 1;
    for (let k = i - 1; k >= 0; k--) {
      const b = list[k];
      if (b.kind === "task" && (b.indent ?? 0) < ind) return b;
      if (!isItem(b.kind) && b.kind !== "paragraph") return undefined;
    }
    return undefined;
  };
  /** Make the item a block stands for (once it has a name). A subtask makes its task first if needed. */
  const ensureItem = async (id: string): Promise<string | null> => {
    const b = latest.current.find((x) => x.id === id);
    if (!b || !isItem(b.kind)) return null;
    if (b.ref) return b.ref;
    const title = plain(b.body);
    if (!title || making.has(id)) return null;
    setMaking((m) => new Set(m).add(id));
    try {
      let parent: string | undefined;
      if (b.kind === "subtask") {
        const p = parentOf(latest.current, id);
        parent = p ? (await ensureItem(p.id)) ?? undefined : undefined;
        if (!parent) { flash("A subtask goes under a task: write the task first."); return null; }
      }
      const made = await notesApi.makeItem(pageId, { kind: b.kind as ItemKind, title, date: todayIso(), parent });
      setLinked((m) => ({ ...m, [`${b.kind}:${made.id}`]: made }));
      changeLatest((list) => list.map((x) => (x.id === id ? { ...x, ref: made.id } : x)));
      return made.id;
    } catch (e) {
      flash(e instanceof Error ? e.message : "Couldn't make that.");
      return null;
    } finally {
      setMaking((m) => { const n = new Set(m); n.delete(id); return n; });
    }
  };
  const saveItem = async (b: Block, p: ItemPatch) => {
    if (!b.ref) return;
    try {
      const it = await notesApi.changeItem(b.kind as ItemKind, b.ref, p);
      setLinked((m) => ({ ...m, [refKey(b)]: it }));
    } catch (e) { flash(e instanceof Error ? e.message : "Couldn't change that."); }
  };
  const toggleItem = (b: Block) => {
    const done = !(b.ref ? linked[refKey(b)]?.done ?? b.checked : b.checked);
    patch(b.id, { checked: done });
    if (b.ref) void saveItem(b, { done });
    else void ensureItem(b.id).then((rid) => {
      if (rid) void notesApi.changeItem(b.kind as ItemKind, rid, { done }).then((it) => setLinked((m) => ({ ...m, [`${b.kind}:${rid}`]: it })));
    });
  };
  const openItem = (b: Block) => {
    const it = linked[refKey(b)];
    if (!b.ref) return;
    if (b.kind === "event") nav(`/calendar?date=${it?.date ?? todayIso()}&item=${b.ref}`);
    else if (b.kind === "reminder") nav(`/reminders?open=${b.ref}`);
    else nav(`/tasks?open=${b.kind === "subtask" ? it?.task_id ?? "" : b.ref}`);
  };

  // pictures: picked, pasted or dropped -> uploaded to PIP -> an image block after `after` (or in place of an empty line)
  const addImages = async (files: File[], after?: string | null) => {
    const pics = files.filter((f) => IMAGE_FILE.test(f.type));
    if (!pics.length) { if (files.length) flash("Only PNG, JPEG, GIF or WebP pictures."); return; }
    flash(pics.length > 1 ? `Adding ${pics.length} pictures…` : "Adding the picture…");
    const made: Block[] = [];
    for (const f of pics) {
      try { made.push(blank("image", "", { src: (await notesApi.uploadImage(f)).src })); } catch (e) {
        flash(e instanceof Error ? e.message : "Couldn't add that picture.");
      }
    }
    if (!made.length) return;
    changeLatest((list) => {
      const at = after ?? lastFocus.current;
      const i = at ? list.findIndex((b) => b.id === at) : list.length - 1;
      const next = list.slice();
      const target = next[i];
      if (target && target.kind === "paragraph" && !target.body.trim()) next.splice(i, 1, ...made);
      else next.splice(i + 1, 0, ...made);
      return next;
    });
    flash(made.length > 1 ? `Added ${made.length} pictures.` : "Added the picture.");
  };

  const place = (b: Block, caret: number | "end" = 0, afterId?: string) => {
    const list = latest.current;
    const at = list.findIndex((x) => x.id === (afterId ?? lastFocus.current));
    const next = list.slice();
    next.splice(at >= 0 ? at + 1 : next.length, 0, b);
    latest.current = next;
    onChange(next);
    lastFocus.current = b.id;
    if (!SOLID_KINDS.includes(b.kind) || b.kind === "table") focusAt(b.id, caret);
  };
  // the toolbar: a block where the user is (after the block last edited, or in place of an empty line)
  const insert = (k: Insert) => {
    if (k === "image") { pickImage(lastFocus.current); return; }
    if (k === "page") {
      void onNewPage?.().then((t) => { if (t) place(blank("paragraph", `[[${t}]]`)); });
      return;
    }
    if (k === "link" || k === "mention") {
      const b = blank("paragraph", k === "link" ? "[[" : "@");
      place(b, k === "link" ? 2 : 1);
      setMenu({ type: k, id: b.id, start: 0, query: "", index: 0 });
      return;
    }
    const list = latest.current;
    const at = list.findIndex((b) => b.id === lastFocus.current);
    const here = list[at] ?? list[list.length - 1];
    let kind: Kind = k;
    if (k === "subtask" && !(here && (here.kind === "task" || here.kind === "subtask"))) {
      kind = "task";
      flash("A subtask goes under a task: here is a task first.");
    }
    if (here && here.kind === "paragraph" && !here.body.trim() && kind !== "divider") {
      const turned = turnInto(here, kind);
      onChange(list.map((b) => (b.id === here.id ? turned : b)));
      focusAt(here.id, 0);
      if (kind === "table") setTimeout(() => focusAt(here.id), 0);
      return;
    }
    const nb = kind === "subtask" ? blank("subtask", "", { indent: Math.min(MAX_INDENT, (here?.indent ?? 0) + (here?.kind === "task" ? 1 : 0)) })
      : turnInto(blank(), kind);
    place(nb);
    if (kind === "divider") place(blank(), 0, nb.id);
  };
  useImperativeHandle(handle, () => ({ insert, addImages: (f) => void addImages(f) }));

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
    } catch { setCopied(`The clipboard is blocked here. Use ${MOD}+C / ${MOD}+V.`); }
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
          if (c.kind === "image") {
            set(blocks.map((x) => (x.id === b.id ? { ...x, body } : x)));
            pickImage(b.id);
            return;
          }
          if (c.kind === "table") {
            const next = blocks.slice();
            const tb = turnInto(blank(), "table");
            next.splice(i, 1, ...(body.trim() ? [{ ...b, body }, tb] : [tb]));
            set(next);
            focusAt(tb.id);
            return;
          }
          if (c.kind === "subtask" && !parentOf(blocks, b.id) && !(i > 0 && (blocks[i - 1].kind === "task" || blocks[i - 1].kind === "subtask"))) {
            flash("A subtask goes under a task.");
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
      const items: Item[] = hits.map((p) => ({ key: p.id, label: <><FileText size={16} aria-hidden className="text-muted" />{p.title}</>,
        run: () => replace(`[[${p.title}]]`) }));
      if (q && !pages.some((p) => p.title.toLowerCase() === q)) {
        const title = menu.query.trim();
        items.push({ key: "new", label: <><FilePlus2 size={16} aria-hidden className="text-muted" />New page “{title}”</>,
          hint: "inside this page", run: () => {
            replace(`[[${title}]]`);
            void notesApi.resolve(title, pageId).catch(() => undefined);
          } });
      }
      return items;
    }
    return mentions.map((m) => ({
      key: `${m.kind}:${m.id}`, hint: m.date,
      label: <>{m.kind === "task" ? <SquareCheck size={16} aria-hidden className="text-tint-task-sub" />
        : <Bell size={16} aria-hidden className="text-tint-reminder-sub" />}{m.title}</>,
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
    if (e.key === "Tab" && isItem(b.kind) && (b.kind === "task" || b.kind === "subtask")) {
      e.preventDefault();
      if (b.ref) { flash("Made already: it stays where it is. Add a new line for a subtask."); return; }
      const prev = blocks[i - 1];
      if (!e.shiftKey && b.kind === "task" && prev && (prev.kind === "task" || prev.kind === "subtask")) {
        patch(b.id, { kind: "subtask", indent: Math.min(MAX_INDENT, (prev.kind === "task" ? (prev.indent ?? 0) : (prev.indent ?? 1) - 1) + 1) });
      } else if (e.shiftKey && b.kind === "subtask") {
        patch(b.id, { kind: "task", indent: 0 });
      }
      focusAt(b.id, s);
      return;
    }
    if (e.key === "Enter" && !e.shiftKey && isItem(b.kind) && value.trim()) {
      void ensureItem(b.id);  // make it now; the next line is the same kind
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
      if (isItem(b.kind) && b.ref && after) { patch(b.id, {}); }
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
      placeholder={b.kind === "paragraph" ? "Write, or type / for blocks…" : PLACEHOLDER[b.kind]}
      className={cn(TEXT_CLASS[b.kind], extra)}
      onChange={(e) => onInput(b, e)} onKeyDown={(e) => onKey(b, e)}
      onFocus={() => { lastFocus.current = b.id; }}
      onPaste={(e: ClipboardEvent<HTMLTextAreaElement>) => {
        const pics = [...e.clipboardData.files].filter((f) => IMAGE_FILE.test(f.type));
        if (pics.length) { e.preventDefault(); void addImages(pics, b.id); return; }
        const text = e.clipboardData.getData("text/plain");
        if (text.includes("\n") && b.kind !== "code") { e.preventDefault(); insertText(b, e.currentTarget, text); }
      }}
      onContextMenu={(e) => { e.preventDefault(); setCtx({ x: e.clientX, y: e.clientY, id: b.id }); }}
      onBlur={() => {
        setFocused((f) => (f === b.id ? null : f)); setMenu((m) => (m?.id === b.id ? null : m));
        if (!isItem(b.kind)) return;
        const cur = latest.current.find((x) => x.id === b.id);
        if (!cur) return;
        if (!cur.ref) void ensureItem(b.id);
        else if (plain(cur.body) && plain(cur.body) !== linked[refKey(cur)]?.title) void saveItem(cur, { title: plain(cur.body) });
      }} />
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
              className={cn("mt-[0.3em] flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-inner",
                b.checked ? "bg-ok text-on-accent" : "border border-line-strong hover:bg-paper-2")}>
              {b.checked && <Check size={15} strokeWidth={3} aria-hidden />}</button>
            {body(b, b.checked ? "text-done line-through" : undefined)}
          </div>);
      case "quote":
        return <div className="border-l-[3px] border-ink-2 pl-3">{body(b)}</div>;
      case "callout":
        return (
          <div className="flex gap-3 rounded-control bg-paper-2 px-4 py-3">
            <Lightbulb size={20} aria-hidden className="mt-0.5 shrink-0 text-ink-2" />{body(b)}</div>);
      case "divider":
        return (
          <div role="separator" tabIndex={0} data-edit={b.id} aria-label="Divider (Backspace removes it)"
            className="rounded-control py-2 outline-none focus:bg-paper-2"
            onKeyDown={(e) => {
              if (e.key === "Backspace" || e.key === "Delete") { e.preventDefault(); remove(i); if (i > 0) focusAt(blocks[i - 1].id); }
              if (e.key === "Enter") { e.preventDefault(); insertAfter(i, blank()); }
            }}>
            <hr className="border-line-strong" /></div>);
      case "code":
        return (
          <div className="rounded-control bg-paper-2 px-4 py-3">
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
                className="mt-[0.25em] flex h-5 w-5 shrink-0 items-center justify-center rounded-inner text-muted hover:bg-paper-2">
                <ChevronRight size={18} aria-hidden className={cn("transition-transform", isOpen && "rotate-90")} /></button>
              {body(b)}
            </div>
            {isOpen && (
              <AutoText aria-label="Inside the toggle" value={b.inner ?? ""} placeholder="Details, folded away"
                onChange={(e) => patch(b.id, { inner: e.target.value })}
                className="ml-6 mt-1 text-sm leading-relaxed text-ink-2" />)}
          </div>);
      }
      case "table":
        return <TableBlock id={b.id} rows={b.rows ?? [["", ""], ["", ""]]} onChange={(rows) => patch(b.id, { rows })} />;
      case "image":
        return b.src ? <ImageBlock id={b.id} src={b.src} caption={b.body} onCaption={(v) => patch(b.id, { body: v })} />
          : <p className="text-sm text-muted">Adding the picture…</p>;
      case "task": case "subtask": case "reminder": case "event": {
        const it = b.ref ? linked[refKey(b)] : undefined;
        let sub: { done: number; total: number } | undefined;
        if (b.kind === "task") {
          const kids: Block[] = [];
          for (let k = i + 1; k < blocks.length && blocks[k].kind === "subtask" && (blocks[k].indent ?? 1) > (b.indent ?? 0); k++) kids.push(blocks[k]);
          if (kids.length) sub = { total: kids.length, done: kids.filter((x) => (x.ref ? linked[refKey(x)]?.done : x.checked)).length };
        }
        return <ItemBlock block={b} item={it} text={body(b)} subtasks={sub} saving={making.has(b.id)}
          onToggle={() => toggleItem(b)} onSave={(p) => void saveItem(b, p)} onOpen={b.ref ? () => openItem(b) : undefined}
          onUnlink={() => set(blocks.map((x) => (x.id === b.id ? { ...turnInto(x, b.kind === "event" ? "bullet" : "todo"), body: x.body } : x)))} />;
      }
      default:
        return body(b);
    }
  };

  const blockMenuFor = (b: Block, i: number) => (
    <div role="menu" aria-label="Block menu" className="absolute left-0 top-7 z-30 w-60 rounded-row bg-surface p-1.5 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]"
      onMouseDown={(e) => e.preventDefault()}>
      {!SOLID_KINDS.includes(b.kind) && <p className="px-2 pb-1 pt-0.5 text-xs font-semibold text-muted">Turn into</p>}
      <div className="grid grid-cols-2 gap-0.5">
        {COMMANDS.filter((c) => !SOLID_KINDS.includes(c.kind) && !SOLID_KINDS.includes(b.kind)).map((c) => (
          <button key={c.kind} type="button" role="menuitem" onClick={() => { set(blocks.map((x) => (x.id === b.id ? turnInto(x, c.kind) : x))); setBlockMenu(null); }}
            className={cn("rounded-row px-2 py-1 text-left text-xs hover:bg-paper-2", b.kind === c.kind && "bg-paper-2 font-semibold")}>{c.label}</button>))}
      </div>
      <div className="my-1 h-px bg-line" />
      {([["Move up", () => moveBy(i, -1), i === 0], ["Move down", () => moveBy(i, 1), i === blocks.length - 1]] as const).map(([label, run, off]) => (
        <button key={label} type="button" role="menuitem" disabled={off} onClick={() => { run(); setBlockMenu(null); }}
          className="block w-full rounded-row px-2 py-1 text-left text-xs hover:bg-paper-2 disabled:opacity-40">{label}</button>))}
      <button type="button" role="menuitem" onClick={() => { insertAfter(i, { ...b, id: blank().id }); setBlockMenu(null); }}
        className="flex w-full items-center gap-2 rounded-row px-2 py-1 text-left text-xs hover:bg-paper-2"><Copy size={15} aria-hidden />Duplicate</button>
      {b.body.trim() && b.kind !== "code" && !isItem(b.kind) && !SOLID_KINDS.includes(b.kind) && (["task", "reminder", "event"] as const).map((as) => (
        <button key={as} type="button" role="menuitem" onClick={() => { onPromote(b.body.trim(), as); setBlockMenu(null); }}
          className="flex w-full items-center gap-2 rounded-row px-2 py-1 text-left text-xs hover:bg-paper-2">
          {as === "task" ? <SquareCheck size={15} aria-hidden /> : as === "reminder" ? <Bell size={15} aria-hidden /> : <CalendarPlus size={15} aria-hidden />}
          Make {as === "event" ? "a calendar item" : `a ${as}`}</button>))}
      <button type="button" role="menuitem" onClick={() => { remove(i); setBlockMenu(null); }}
        className="flex w-full items-center gap-2 rounded-row px-2 py-1 text-left text-xs text-danger hover:bg-danger-soft"><Trash2 size={15} aria-hidden />Delete</button>
    </div>
  );

  return (
    <div ref={root} className={cn("relative", allSel && "rounded-row bg-accent-soft")} onDragEnd={() => { setDragId(null); setDropAt(null); }}
      onDragOver={(e: DragEvent) => { if (!dragId && e.dataTransfer.types.includes("Files")) e.preventDefault(); }}
      onDrop={(e: DragEvent) => {
        if (dragId || !e.dataTransfer.files.length) return;
        e.preventDefault();
        const over = (e.target as HTMLElement).closest<HTMLElement>("[data-block-id]")?.dataset.blockId ?? null;
        void addImages([...e.dataTransfer.files], over);
      }}>
      <input id={`note-pic-${pageId}`} type="file" accept="image/png,image/jpeg,image/gif,image/webp" multiple hidden aria-label="Pick a picture"
        onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ""; if (f.length) void addImages(f, imageFor); }} />
      {blocks.map((b, i) => (
        <div key={b.id} data-block={b.kind} data-block-id={b.id}
          className={cn("group relative -ml-14 flex items-start gap-1 rounded-row py-0.5 pl-14", dragId === b.id && "opacity-40",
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
              onClick={() => insertAfter(i, blank())} className="flex h-6 w-6 items-center justify-center rounded-control text-muted hover:bg-paper-2">
              <Plus size={18} aria-hidden /></button>
            <button type="button" draggable aria-label="Drag to move, click for options" title="Drag to move, click for options"
              aria-haspopup="menu" aria-expanded={blockMenu === b.id}
              onDragStart={(e) => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", b.id); setDragId(b.id); setBlockMenu(null); }}
              onClick={() => setBlockMenu((m) => (m === b.id ? null : b.id))}
              className="flex h-6 w-5 cursor-grab items-center justify-center rounded-control text-muted hover:bg-paper-2">
              <GripVertical size={18} aria-hidden /></button>
          </span>
          {blockMenu === b.id && blockMenuFor(b, i)}
          <div className="min-w-0 flex-1">{content(b, i)}</div>
          {menu?.id === b.id && items.length > 0 && (
            <div role="listbox" aria-label={menu.type === "slash" ? "Blocks" : menu.type === "link" ? "Link a page" : "Mention a task or reminder"}
              className="absolute left-14 top-full z-30 mt-1 max-h-72 w-72 overflow-y-auto rounded-row bg-surface p-1.5 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]"
              onMouseDown={(e) => e.preventDefault()}>
              {items.map((it, k) => (
                <button key={it.key} type="button" role="option" aria-selected={k === menu.index} onClick={it.run}
                  onMouseEnter={() => setMenu({ ...menu, index: k })}
                  className={cn("flex w-full items-center gap-2 rounded-row px-2 py-1.5 text-left text-sm text-ink",
                    k === menu.index && "bg-paper-2")}>
                  <span className="flex min-w-0 flex-1 items-center gap-2 truncate">{it.label}</span>
                  {it.hint && <span className="shrink-0 text-xs text-muted">{it.hint}</span>}
                </button>))}
            </div>)}
        </div>))}
      {ctx && (
        <div role="menu" aria-label="Edit" style={{ left: ctx.x, top: ctx.y }} onMouseDown={(e) => e.stopPropagation()}
          className="fixed z-50 w-44 rounded-control bg-surface p-1 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]">
          {([["cut", "Cut", `${MOD}+X`], ["copy", "Copy", `${MOD}+C`], ["paste", "Paste", `${MOD}+V`], ["all", "Select all", `${MOD}+A`]] as const).map(([k, label, hint]) => (
            <button key={k} type="button" role="menuitem" onMouseDown={(e) => e.preventDefault()} onClick={() => void ctxAction(k)}
              className="flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-xs text-ink hover:bg-paper-2">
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
