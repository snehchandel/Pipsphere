import { ArrowUpDown, BookOpen, Briefcase, Calendar, ChevronDown, ChevronRight, CircleCheck, Copy, FileText, Flag, Folder, Heart, Home,
  Leaf, Lightbulb, Mic, Music, MoreHorizontal, NotebookPen, Pin, Plus, Search, Sparkles, Star, Trash2, Users, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive, usePip } from "../api/live";
import { type NoteList, notesApi } from "../api/notes";
import type { NoteBrief, NoteHit, NotePage } from "../api/types";
import { BlockEditor, type EditorHandle } from "../components/notes/BlockEditor";
import { NotesToolbar } from "../components/notes/Toolbar";
import { TagInput } from "../components/TagInput";
import { DictatePill } from "../components/notes/DictatePill";
import { PipRecorder } from "../components/notes/PipRecorder";
import { type Block, blank, forSave, toMarkdown } from "../components/notes/blocks";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/primitives";
import { cn, todayIso } from "../lib/utils";
import { Select } from "../components/ui/controls";
import { TopBar } from "../components/ui/shell";
import { deleteWithUndo, toast, usePendingDeletes } from "../lib/toast";
import { MOD, PC } from "../lib/platform";

/* Notes (ADR-054): Markdown pages in a tree (pages inside pages), with folders shared with tasks and reminders,
   favourites, recently viewed, full-text search, [[links]] with backlinks, @mentions and voice notes from PIP. */

export const NOTE_ICONS: Record<string, LucideIcon> = {
  note: FileText, star: Star, pin: Pin, book: BookOpen, bulb: Lightbulb, flag: Flag, heart: Heart, home: Home,
  work: Briefcase, mic: Mic, calendar: Calendar, check: CircleCheck, leaf: Leaf, music: Music, people: Users, idea: Sparkles,
};
const COVERS = ["none", "red", "ink", "mint", "sky", "sun"] as const;
const COVER_CLASS: Record<string, string> = {
  none: "", red: "bg-today-soft", ink: "bg-ink", mint: "bg-tint-task", sky: "bg-tint-event", sun: "bg-tint-alarm",
};

/* Folder colours and page colours as the sidebar shows them: the icon in the colour, on the colour's soft fill. */
export const TONES: Record<string, { icon: string; fill: string; swatch: string }> = {
  red: { icon: "text-today", fill: "bg-today-soft", swatch: "bg-today" },
  green: { icon: "text-ok", fill: "bg-ok-soft", swatch: "bg-ok" },
  blue: { icon: "text-event", fill: "bg-event-soft", swatch: "bg-event" },
  rose: { icon: "text-tint-reminder-sub", fill: "bg-tint-reminder", swatch: "bg-tint-reminder-sub" },
  sun: { icon: "text-tint-alarm-sub", fill: "bg-tint-alarm", swatch: "bg-tint-alarm-sub" },
  ink: { icon: "text-ink", fill: "bg-paper-2", swatch: "bg-ink" },
};
const FOLDER_COLORS = ["none", "red", "green", "blue", "rose", "sun", "ink"] as const;
// a page's colour (page options) in the sidebar
const COVER_TONE: Record<string, string> = { red: "red", ink: "ink", mint: "green", sky: "blue", sun: "sun" };
const LAST_PAGE = "pip.notes.last";

function NoteIcon({ icon, size = 16, className }: { icon?: string; size?: number; className?: string }) {
  const Glyph = NOTE_ICONS[icon ?? "note"] ?? FileText;
  return <Glyph size={size} aria-hidden className={className} />;
}

// ---- the page ----------------------------------------------------------------------------------------------------
function Page({ note, list, onSaved, onOpen, onDeleted }: {
  note: NotePage; list: NoteList; onSaved: (n: NotePage) => void; onOpen: (id: string) => void; onDeleted: (del: () => Promise<unknown>) => void;
}) {
  const nav = useNavigate();
  const [blocks, setBlocks] = useState<Block[]>(() => (note.blocks.length ? note.blocks as Block[] : [blank()]));
  const [title, setTitle] = useState(note.title);
  const [suggested, setSuggested] = useState<{ name: string; why: string }[]>([]);
  const [saved, setSaved] = useState<"saved" | "saving" | "error">("saved");
  // short messages go to the toasts at the bottom right (DESIGN v3 §4.8), never over the text
  const setFlash = useCallback((t: string) => { if (t) toast(t); }, []);
  const pending = useRef<number | null>(null);
  const latest = useRef(blocks);
  const options = useRef<HTMLDetailsElement>(null);
  useEffect(() => { // the page options menu closes on a click anywhere else, or Escape
    const outside = (e: PointerEvent) => {
      const d = options.current;
      if (d?.open && !d.contains(e.target as Node)) d.open = false;
    };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && options.current?.open) options.current.open = false; };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", esc); };
  }, []);

  const loadSuggestions = useCallback(() => {
    void notesApi.tagSuggestions(note.id).then((r) => setSuggested(r.suggestions)).catch(() => setSuggested([]));
  }, [note.id]);
  useEffect(() => { loadSuggestions(); }, [loadSuggestions]);

  const flush = useCallback(async () => {
    if (pending.current !== null) { window.clearTimeout(pending.current); pending.current = null; }
    setSaved("saving");
    try {
      onSaved(await notesApi.patch(note.id, { blocks: forSave(latest.current) }));
      setSaved("saved");
    } catch {
      setSaved("error");
    }
  }, [note.id, onSaved]);
  // save a moment after the last keystroke, and when leaving the page
  useEffect(() => () => { if (pending.current !== null) void flush(); }, [flush]);
  const change = (next: Block[]) => {
    latest.current = next;
    setBlocks(next);
    setSaved("saving");
    if (pending.current !== null) window.clearTimeout(pending.current);
    pending.current = window.setTimeout(() => { pending.current = null; void flush(); }, 700);
  };
  const patch = async (body: Parameters<typeof notesApi.patch>[1]) => onSaved(await notesApi.patch(note.id, body));
  const saveTags = async (names: string[]) => {
    const r = await api.setItemTags("note", note.id, names);
    onSaved({ ...note, tags: r.tags });
    loadSuggestions();
  };
  const openPage = async (t: string) => {
    const hit = list.notes.find((n) => n.title.toLowerCase() === t.toLowerCase());
    if (hit) { onOpen(hit.id); return; }
    const made = await notesApi.resolve(t, note.id);
    onOpen(made.id);
  };
  const openMention = async (kind: string, id: string) => {
    try { nav((await notesApi.mentionTarget(kind, id)).path); } catch (e) { setFlash(e instanceof Error ? e.message : "That item is gone."); }
  };
  const cover = COVER_CLASS[note.cover] ?? "";
  const folder = list.folders.find((f) => f.id === note.folder_id);
  const crumbs = [folder?.name, ...(note.path ?? []).map((p) => p.title)].filter(Boolean) as string[];
  // dictation: the PC already added the words to the stored page; add them here too, after anything typed meanwhile
  // (this page's next save writes the same thing back, so nothing is lost or doubled)
  const changeRef = useRef(change);
  useEffect(() => { changeRef.current = change; });
  const dictated = useCallback((text: string) => {
    const cur = latest.current;
    const last = cur[cur.length - 1];
    const keep = cur.length === 1 && last?.kind === "paragraph" && !last.body.trim() ? [] : cur; // an empty page
    changeRef.current([...keep, blank("paragraph", text)]);
    toast("Added what you said to the end of this page.");
  }, []);
  const mono = "text-xs font-semibold text-muted";
  const editor = useRef<EditorHandle>(null);
  const newInside = async (): Promise<string | null> => {
    const name = window.prompt("Name of the new page", "")?.trim();
    if (!name) return null;
    await flush();
    const made = await notesApi.create({ title: name, parent_id: note.id });
    onSaved({ ...note, children: [...(note.children ?? []), made] });
    return made.title;
  };
  const copyMd = () => void navigator.clipboard.writeText(`# ${note.title}\n\n${toMarkdown(latest.current)}`)
    .then(() => setFlash("Copied the page as Markdown.")).catch(() => setFlash("The clipboard is blocked here."));
  // no dialog: the page goes at once and Undo (or Ctrl+Z) brings it back for a few seconds; pages inside move up a level
  const remove = async () => {
    await flush();
    onDeleted(() => notesApi.remove(note.id));
  };
  const chip = "inline-flex h-6 max-w-[14rem] items-center gap-1.5 rounded-control px-1.5 text-xs text-ink-2";
  return (
    <article aria-label={`Page ${note.title}`} className="flex h-full min-h-0 flex-col">
      {/* the page's bar: where it is, saved or not, favourite, options */}
      <header className="flex h-10 shrink-0 items-center gap-2 border-b border-line px-3">
        <nav aria-label="Where this page is" className="flex min-w-0 flex-1 items-center gap-1 overflow-hidden">
          <span className={chip}><NotebookPen size={15} aria-hidden />Notes</span>
          {crumbs.map((c, k) => (
            <span key={`${c}-${k}`} className="flex min-w-0 items-center gap-1">
              <ChevronRight size={15} aria-hidden className="shrink-0 text-muted" />
              <span className={cn(chip, "min-w-0")}>{k === 0 && folder ? <Folder size={15} aria-hidden className="shrink-0" /> : null}
                <span className="truncate">{c}</span></span></span>))}
          <ChevronRight size={15} aria-hidden className="shrink-0 text-muted" />
          <span className={cn(chip, "min-w-0 font-semibold text-ink")}><span className="truncate">{title || "Untitled"}</span></span>
        </nav>
        <span className="flex shrink-0 items-center gap-1.5 text-xs text-muted" aria-live="polite">
          <span aria-hidden className={cn("h-1.5 w-1.5 rounded-full", saved === "error" ? "bg-danger" : saved === "saving" ? "bg-line-strong" : "bg-ok")} />
          {saved === "saving" ? "Saving…" : saved === "error" ? "Not saved. Check Pipsphere is running." : "Saved"}</span>
        <button type="button" aria-pressed={note.starred === 1} aria-label={note.starred ? "Remove from favourites" : "Add to favourites"}
          title={note.starred ? "Favourite" : "Add to favourites"} onClick={() => void patch({ starred: !note.starred })}
          className={cn("grid h-7 w-7 cursor-pointer place-items-center rounded-control hover:bg-paper-2", note.starred ? "text-ink" : "text-muted")}>
          <Star size={18} aria-hidden fill={note.starred ? "currentColor" : "none"} /></button>
        <details ref={options} className="relative">
          <summary aria-label="Page options" className="grid h-7 w-7 cursor-pointer list-none place-items-center rounded-row text-muted hover:bg-paper-2 hover:text-ink [&::-webkit-details-marker]:hidden">
            <MoreHorizontal size={18} aria-hidden /></summary>
          <div className="absolute right-0 top-9 z-40 w-64 rounded-row bg-surface p-2 text-ink shadow-raised">
            <p className="px-2 pb-1 text-xs font-semibold text-muted">Icon</p>
            <div role="group" aria-label="Icon" className="grid grid-cols-8 gap-1">
              {Object.keys(NOTE_ICONS).map((k) => (
                <button key={k} type="button" aria-label={`Icon ${k}`} aria-pressed={note.icon === k}
                  className={cn("flex h-7 w-7 items-center justify-center rounded-control", note.icon === k ? "bg-accent-soft text-ink" : "hover:bg-paper-2")}
                  onClick={() => void patch({ icon: k })}><NoteIcon icon={k} size={18} /></button>))}
            </div>
            <p className="px-2 pb-1 pt-2 text-xs font-semibold text-muted">Cover</p>
            <div role="group" aria-label="Cover" className="flex gap-1 px-1 pb-1">
              {COVERS.map((c) => (
                <button key={c} type="button" aria-label={`Cover ${c}`} title={c}
                  className={cn("h-5 w-5 rounded-inner", c === "none" ? "bg-paper-2" : COVER_CLASS[c], note.cover === c && "outline outline-1 outline-offset-1 outline-ink")}
                  onClick={() => void patch({ cover: c })} />))}
            </div>
            <button type="button" className="mt-1 mb-0.5 flex w-full items-center gap-2 rounded-row px-2 py-1.5 text-left text-xs hover:bg-paper-2" onClick={copyMd}>
              <Copy size={15} aria-hidden />Copy as Markdown</button>
            <button type="button" className="mt-1.5 flex h-8 w-full items-center gap-2 rounded-control bg-danger px-2.5 text-left text-sm font-semibold text-surface shadow-sm transition-[filter] hover:brightness-110 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-danger"
              onClick={() => void remove()}><Trash2 size={15} aria-hidden />Delete page</button>
          </div>
        </details>
      </header>
      <div className="flex h-9 shrink-0 items-center border-b border-line px-3">
        <NotesToolbar onInsert={(k) => editor.current?.insert(k)} page={[
          { label: note.starred ? "Remove from favourites" : "Add to favourites", icon: Star, run: () => void patch({ starred: !note.starred }) },
          { label: "Copy as Markdown", icon: Copy, run: copyMd },
          { label: "New page inside", icon: Plus, run: () => void notesApi.create({ title: "Untitled", parent_id: note.id }).then((n) => onOpen(n.id)) },
          { label: "Delete page", icon: Trash2, run: () => void remove(), danger: true },
        ]} />
      </div>
      <div className="scroll-soft min-h-0 flex-1 overflow-y-auto">
        {cover && <div className={cn("h-20", cover)} />}
        <div className="mx-auto max-w-[760px] px-6 pb-16 pt-6 lg:px-10">
          <input aria-label="Page title" value={title} placeholder="Untitled" onChange={(e) => setTitle(e.target.value)}
            onBlur={() => { if (title.trim() !== note.title) void patch({ title: title.trim() || "Untitled" }); }}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); (e.target as HTMLInputElement).blur(); } }}
            className="doc-title w-full min-w-0 bg-transparent outline-none placeholder:text-muted" />
          <div className="mt-4 flex flex-wrap items-center gap-2 text-xs text-muted">
            {note.source === "pip" && (
              <span className="inline-flex h-8 items-center gap-1.5 rounded-full bg-ok-soft px-3 font-semibold text-ok">
                <Mic size={15} aria-hidden />from PIP</span>)}
            {note.source === "dictation" && <span className="inline-flex h-8 items-center rounded-full bg-paper-2 px-3 font-semibold">dictated</span>}
            {note.source === "upload" && <span className="inline-flex h-8 items-center rounded-full bg-paper-2 px-3 font-semibold">from an audio file</span>}
            <label className="relative inline-flex h-8 items-center gap-1.5 rounded-control border border-line-strong pl-2.5 pr-7 text-ink-2 hover:bg-paper-2">
              <Folder size={15} aria-hidden />
              <Select aria-label="Folder" value={note.folder_id ?? ""} className="cursor-pointer bg-transparent text-xs outline-none"
                onChange={(e) => void patch({ folder_id: e.target.value || null })}>
                <option value="">No folder</option>
                {list.folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </Select>
              <ChevronDown size={15} aria-hidden className="pointer-events-none absolute right-2" />
            </label>
            <div aria-label="Tags" className="min-w-48 flex-1">
              <TagInput limit={3} value={(note.tags ?? []).map((t) => t.name)} onChange={(names) => void saveTags(names)} />
            </div>
          </div>
          {suggested.length > 0 && (
            <div aria-label="Suggested tags" className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted">
              <span>Suggested tags</span>
              {suggested.map((s) => (
                <button key={s.name} type="button" title={s.why} aria-label={`Add tag ${s.name}`}
                  className="rounded-full bg-paper-2 px-2 py-0.5 font-semibold text-ink-2 hover:bg-line"
                  onClick={() => void saveTags([...(note.tags ?? []).map((t) => t.name), s.name])}>+ {s.name}</button>))}
            </div>)}
          <div className="mt-8">
            <BlockEditor handle={editor} blocks={blocks} onChange={change} pages={list.notes} pageId={note.id} onFlash={setFlash}
              onNewPage={newInside}
              onOpenPage={(t) => void flush().then(() => openPage(t))} onMention={(k, id) => void openMention(k, id)}
              onPromote={(text, as_kind) => void api.promoteNote(note.id, { as_kind, title: text.replace(/\[\[|\]\]/g, "").slice(0, 120), date: todayIso() })
                .then((r) => setFlash(`Made ${as_kind === "event" ? "an event" : `a ${as_kind}`}: ${r.title}`))
                .catch((e: unknown) => setFlash(e instanceof Error ? e.message : "Couldn't make that."))} />
          </div>
          <section aria-label="Pages inside" className="mt-4">
            {(note.children ?? []).length > 0 && <h2 className={cn("mb-1", mono)}>Pages inside</h2>}
            <ul className="space-y-0.5">
              {(note.children ?? []).map((c) => (
                <li key={c.id}><button type="button" onClick={() => onOpen(c.id)}
                  className="flex w-full items-center gap-2 rounded-row px-2 py-1.5 text-left text-sm font-semibold text-ink hover:bg-paper-2">
                  <NoteIcon icon={c.icon} className="text-muted" />{c.title}</button></li>))}
            </ul>
          </section>
          {(note.backlinks ?? []).length > 0 && (
            <section aria-label="Linked from" className="mt-6 rounded-row bg-paper-2 px-4 py-3">
              <h2 className="mb-1 text-sm font-semibold text-ink">Linked from {note.backlinks?.length} page{note.backlinks?.length === 1 ? "" : "s"}</h2>
              <ul className="space-y-1">
                {note.backlinks?.map((b) => (
                  <li key={b.id}><button type="button" onClick={() => onOpen(b.id)} className="w-full rounded-row px-2 py-1 text-left hover:bg-surface">
                    <span className="flex items-center gap-2 text-sm font-semibold text-ink"><NoteIcon icon={b.icon} size={16} className="text-muted" />{b.title}</span>
                    {b.context && <span className="block truncate pl-6 text-xs text-muted">{b.context}</span>}
                  </button></li>))}
              </ul>
            </section>)}
          {note.raw_transcript && (
            <details className="group mt-6 rounded-panel bg-paper-2">
              <summary className="flex cursor-pointer list-none items-center gap-3 px-4 py-3.5 [&::-webkit-details-marker]:hidden">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-ok-soft text-ok"><Mic size={18} aria-hidden /></span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-bold text-ink">What you said, word for word</span>
                  <span className="block font-mono text-xs text-muted">
                    {[note.recording_seconds ? clock(note.recording_seconds) : null, "original recording"].filter(Boolean).join(" · ")}</span>
                </span>
                <span className="flex items-center gap-1 text-sm font-semibold text-ok">
                  <span className="group-open:hidden">Show</span><span className="hidden group-open:inline">Hide</span>
                  <ChevronDown size={16} aria-hidden className="transition-transform group-open:rotate-180" /></span>
              </summary>
              <p className="select-text whitespace-pre-wrap px-4 pb-4 text-sm leading-relaxed text-ink-2">{note.raw_transcript}</p>
            </details>)}
          <div className="mt-5 flex flex-wrap gap-2 border-t border-line pt-4">
            <DictatePill noteId={note.id} onWords={dictated} onError={setFlash} />
          </div>
        </div>
      </div>
    </article>
  );
}

// ---- the sidebar ---------------------------------------------------------------------------------------------------
function clock(s: number): string {
  const t = Math.max(0, Math.round(s));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

const LABEL = "text-xs font-semibold text-muted";

/* How the Pages list is ordered (remembered on this PC); pages inside a page follow the same order. */
const SORTS = {
  name: { label: "Name A-Z", cmp: (a: NoteBrief, b: NoteBrief) => a.title.localeCompare(b.title, undefined, { numeric: true }) },
  "name-desc": { label: "Name Z-A", cmp: (a: NoteBrief, b: NoteBrief) => b.title.localeCompare(a.title, undefined, { numeric: true }) },
  edited: { label: "Last edited", cmp: (a: NoteBrief, b: NoteBrief) => b.updated_at.localeCompare(a.updated_at) },
  opened: { label: "Last opened", cmp: (a: NoteBrief, b: NoteBrief) => (b.viewed_at ?? "").localeCompare(a.viewed_at ?? "") || b.updated_at.localeCompare(a.updated_at) },
  newest: { label: "Newest first", cmp: (a: NoteBrief, b: NoteBrief) => (b.created_at ?? "").localeCompare(a.created_at ?? "") },
  oldest: { label: "Oldest first", cmp: (a: NoteBrief, b: NoteBrief) => (a.created_at ?? "").localeCompare(b.created_at ?? "") },
} as const;
type SortKey = keyof typeof SORTS;
const SORT_KEY = "pip.notes.sort";

function Tree({ notes, parent, depth, current, open, toggle, onOpen, folders, sort }: {
  notes: NoteBrief[]; parent: string | null; depth: number; current?: string; open: Set<string>;
  toggle: (id: string) => void; onOpen: (id: string) => void; folders: Map<string, string>; sort: SortKey;
}) {
  const ids = new Set(notes.map((n) => n.id));
  const level = notes.filter((n) => (parent === null ? !n.parent_id || !ids.has(n.parent_id) : n.parent_id === parent))
    .sort(SORTS[sort].cmp);
  if (!level.length) return null;
  return (
    <ul role={depth ? "group" : "tree"} aria-label={depth ? undefined : "Pages"} className="space-y-px">
      {level.map((n) => {
        const kids = notes.some((c) => c.parent_id === n.id);
        const isOpen = open.has(n.id);
        return (
          <li key={n.id} role="treeitem" aria-expanded={kids ? isOpen : undefined} aria-selected={current === n.id}>
            <div className={cn("group flex items-center rounded-row pr-1 text-sm", current === n.id ? "bg-accent-soft text-ink" : "text-ink-2 hover:bg-paper-2")}
              style={{ paddingLeft: `${depth * 14}px` }}>
              <button type="button" aria-label={isOpen ? `Fold ${n.title}` : `Unfold ${n.title}`} onClick={() => toggle(n.id)}
                className={cn("flex h-6 w-5 shrink-0 items-center justify-center rounded-inner text-muted", !kids && "invisible")}>
                <ChevronRight size={15} aria-hidden className={cn("transition-transform", isOpen && "rotate-90")} /></button>
              <button type="button" onClick={() => onOpen(n.id)} className="flex min-w-0 flex-1 items-center gap-2 py-1 text-left">
                <PageMark note={n} active={current === n.id} />
                <span className="min-w-0">
                  <span className={cn("block truncate text-sm", current === n.id ? "font-semibold text-ink" : "font-medium")}>{n.title}</span>
                  {(() => {
                    const sub = [n.folder_id ? folders.get(n.folder_id) : null, n.source === "pip" ? "from PIP" : null].filter(Boolean).join(" · ");
                    return sub ? <span className="block truncate font-mono text-xs text-muted">{sub}</span> : null;
                  })()}
                </span>
              </button>
            </div>
            {kids && isOpen && <Tree notes={notes} parent={n.id} depth={depth + 1} current={current} open={open} toggle={toggle} onOpen={onOpen} folders={folders} sort={sort} />}
          </li>);
      })}
    </ul>
  );
}

/** A page's icon in the sidebar: in the page's colour on its soft fill when it has one (page options). */
function PageMark({ note, active, size = 16 }: { note: NoteBrief; active?: boolean; size?: number }) {
  const tone = TONES[COVER_TONE[note.cover] ?? ""];
  const icon = note.source === "pip" && note.icon === "note" ? "mic" : note.icon;
  if (!tone) return <NoteIcon icon={icon} size={size} className={cn("shrink-0", active ? "text-ok" : "text-muted")} />;
  return (
    <span className={cn("grid shrink-0 place-items-center rounded-control", tone.fill)} style={{ width: size + 6, height: size + 6 }}>
      <NoteIcon icon={icon} size={size - 2} className={tone.icon} /></span>
  );
}

function ShortList({ title, notes, current, onOpen, label }: {
  title: string; notes: NoteBrief[]; current?: string; onOpen: (id: string) => void; label: string;
}) {
  if (!notes.length) return null;
  return (
    <section aria-label={label}>
      <h2 className="mb-1 px-2 text-xs font-semibold text-muted">{title}</h2>
      <ul className="space-y-px">
        {notes.map((n) => (
          <li key={n.id}><button type="button" onClick={() => onOpen(n.id)}
            className={cn("flex w-full items-center gap-2 rounded-row px-2 py-1 text-left text-sm",
              current === n.id ? "bg-accent-soft text-ink" : "text-ink-2 hover:bg-paper-2")}>
            <PageMark note={n} size={16} /><span className="truncate">{n.title}</span></button></li>))}
      </ul>
    </section>
  );
}

export default function NotesView() {
  const pip = usePip();
  const { id } = useParams();
  const nav = useNavigate();
  const where = useLocation();
  const { state } = useLive();
  // the list as loaded; pages being deleted (Undo still possible) are left out below
  const [loaded, setLoaded] = useState(false);
  const [sort, setSort] = useState<SortKey>(() => {
    const k = localStorage.getItem(SORT_KEY);
    return k && k in SORTS ? (k as SortKey) : "name";
  });
  const [colorFor, setColorFor] = useState<string | null>(null);
  const palette = useRef<HTMLDivElement>(null);
  const [page, setPage] = useState<NotePage | null>(null);
  const [missingId, setMissingId] = useState<string | null>(null);
  const [folder, setFolder] = useState<string | null>(null);
  const [folderName, setFolderName] = useState("");
  const [folderError, setFolderError] = useState("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<NoteHit[] | null>(null);
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [voiceAi, setVoiceAi] = useState<"local" | "off">("local");

  const pending = usePendingDeletes();
  const [rawList, setList] = useState<NoteList>({ folders: [], notes: [], recent: [] });
  const list = useMemo(() => (pending.size ? { ...rawList, notes: rawList.notes.filter((n) => !pending.has(`note:${n.id}`)),
    recent: rawList.recent.filter((n) => !pending.has(`note:${n.id}`)) } : rawList), [rawList, pending]);
  const reload = useCallback(() => notesApi.list().then((l) => { setList(l); setLoaded(true); }).catch(() => undefined), []);
  // a voice note from PIP bumps the state revision: the list picks it up
  useEffect(() => { void reload(); }, [reload, state?.revision]);
  useEffect(() => { void notesApi.settings().then((s) => setVoiceAi(s.voice_note_ai)).catch(() => undefined); }, []);
  useEffect(() => {
    if (!id) return;
    let live = true;
    void notesApi.get(id).then((n) => {
      if (!live) return;
      setPage(n);
      // the pages it sits inside unfold in the tree
      setOpen((s) => { const next = new Set(s); (n.path ?? []).forEach((p) => next.add(p.id)); return next; });
      void notesApi.viewed(n.id).then(reload);
    }).catch(() => { if (live) setMissingId(id); });
    return () => { live = false; };
  }, [id, reload]);
  // the page you had open last is open again whenever you come back to Notes (no page in the address)
  useEffect(() => {
    if (id) { localStorage.setItem(LAST_PAGE, id); return; }
    if (!loaded || (where.state as { cleared?: boolean } | null)?.cleared) return;
    const last = localStorage.getItem(LAST_PAGE);
    // first visit: the newest page you opened, else a favourite (the Tutorial's Start here), else the newest page
    const pick = list.notes.find((n) => n.id === last) ?? list.recent[0] ?? list.notes.find((n) => n.starred) ?? list.notes[0];
    if (pick) nav(`/notes/${pick.id}`, { replace: true });
  }, [id, loaded, list, nav, where.state]);
  useEffect(() => { // the folder colour menu closes on a click anywhere else, or Escape
    if (!colorFor) return;
    const outside = (e: PointerEvent) => { if (!palette.current?.contains(e.target as Node)) setColorFor(null); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setColorFor(null); };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", esc); };
  }, [colorFor]);
  useEffect(() => {
    const q = query.trim();
    if (!q) return;
    const t = window.setTimeout(() => void notesApi.search(q).then((r) => setHits(r.results)).catch(() => setHits([])), 150);
    return () => window.clearTimeout(t);
  }, [query]);

  const openPage = useCallback((nid: string) => nav(`/notes/${nid}`), [nav]);
  const newPageFolderRef = useRef<string | null>(null);
  const newPage = useCallback(() => void notesApi.create({ title: "Untitled", folder_id: newPageFolderRef.current }).then((n) => openPage(n.id)), [openPage]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "n") { e.preventDefault(); newPage(); } };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [newPage]);
  const folderNames = useMemo(() => new Map(list.folders.map((f) => [f.id, f.name])), [list.folders]);
  const shown = useMemo(() => (folder ? list.notes.filter((n) => n.folder_id === folder) : list.notes), [list.notes, folder]);
  const favourites = list.notes.filter((n) => n.starred);
  // a new page goes into the folder you are in: the one picked in the sidebar, else the open page's folder
  const newPageFolder = folder ?? (page && page.id === id ? page.folder_id : null);
  useEffect(() => { newPageFolderRef.current = newPageFolder; }, [newPageFolder]);
  const pickFolder = (fid: string | null) => {
    setFolder(fid);
    if (fid === null) return;
    // the folder's newest page opens (the list comes newest first)
    const latest = [...list.notes].filter((n) => n.folder_id === fid).sort((a, b) => b.updated_at.localeCompare(a.updated_at))[0];
    if (latest) openPage(latest.id);
  };
  const setFolderColor = async (fid: string, color: string) => {
    setColorFor(null);
    await api.folderColor(fid, color).catch(() => undefined);
    void reload();
  };
  const onSaved = useCallback((n: NotePage) => {
    setPage((p) => (p && p.id === n.id ? { ...p, ...n, tags: n.tags ?? p.tags } : p));
    void reload();
  }, [reload]);

  return (
    <div className="grid gap-3 lg:h-[calc(100vh-64px)] lg:grid-cols-[272px_minmax(0,1fr)]">
      <TopBar title="Notes" meta={`${list.notes.length} page${list.notes.length === 1 ? "" : "s"}`}
        tip="In the text: / for blocks, [[ to link a page, @ for a task or reminder."
        primary={<Button variant="primary" aria-keyshortcuts="Control+N" title={newPageFolder ? `A new page in ${folderNames.get(newPageFolder) ?? "this folder"} (${MOD}+N)` : `A new page (${MOD}+N)`}
          onClick={newPage}><Plus size={16} aria-hidden />New page</Button>} />
      {/* two panels: making and finding pages on the left (its lists scroll on their own), the page on the right */}
      <aside aria-label="Pages and folders" className="flex min-h-0 flex-col rounded-panel bg-surface shadow-card">
        <div className="shrink-0 space-y-2 border-b border-line p-2">
          <PipRecorder onOpen={openPage} folderId={newPageFolder} />
          <label className="relative block">
            <Search size={16} aria-hidden className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
            <Input aria-label="Search notes" type="search" value={query} onChange={(e) => setQuery(e.target.value)}
              placeholder="Search notes" className="pl-8" />
          </label>
        </div>
        <div className="scroll-soft min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain px-2 py-2">
          {query.trim() && hits !== null ? (
            <section aria-label="Search results">
              <h2 className="mb-1 px-2 text-xs font-semibold text-muted">{hits.length ? `${hits.length} found` : "Nothing found. Try fewer words."}</h2>
              <ul className="space-y-1">
                {hits.map((h) => (
                  <li key={h.id}><button type="button" onClick={() => openPage(h.id)} className="w-full cursor-pointer rounded-row px-2 py-1.5 text-left hover:bg-paper-2">
                    <span className="flex items-center gap-2 text-sm font-semibold text-ink"><NoteIcon icon={h.icon} size={16} className="text-muted" />{h.title}</span>
                    {h.snippet && <span className="line-clamp-2 block pl-6 text-xs text-muted">{h.snippet}</span>}
                  </button></li>))}
              </ul>
            </section>
          ) : (
            <>
              <ShortList title="Favourites" label="Favourites" notes={favourites} current={id} onOpen={openPage} />
              <section aria-label="Folders">
                <h2 className={cn("mb-1.5 px-2", LABEL)}>Folders</h2>
                <ul className="space-y-px text-sm">
                  {[{ id: null as string | null, name: "All pages", color: null as string | null | undefined }, ...list.folders].map((f) => {
                    const n = f.id === null ? list.notes.length : list.notes.filter((x) => x.folder_id === f.id).length;
                    const tone = TONES[f.color ?? ""];
                    return (
                      <li key={f.id ?? "all"} className="group relative">
                        <button type="button" aria-pressed={folder === f.id} onClick={() => pickFolder(f.id)}
                          className={cn("relative flex h-8 w-full cursor-pointer items-center gap-2 rounded-row px-2 text-left",
                            folder === f.id ? "bg-accent-soft font-semibold text-ink" : "text-ink-2 hover:bg-paper-2")}>
                          <Folder size={18} aria-hidden className={cn("shrink-0", tone ? tone.icon : "text-muted")}
                            fill={tone ? "currentColor" : "none"} fillOpacity={tone ? 0.22 : undefined} />
                          <span className="min-w-0 flex-1 truncate">{f.name}</span>
                          <span className={cn("text-xs font-normal text-muted tabular-nums", f.id && "group-hover:invisible group-focus-within:invisible")}>{n}</span></button>
                        {f.id && (
                          <button type="button" aria-label={`Colour of ${f.name}`} aria-expanded={colorFor === f.id} title="Folder colour"
                            onClick={() => setColorFor(colorFor === f.id ? null : f.id)}
                            className={cn("absolute right-1 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-control text-muted hover:bg-paper-2 hover:text-ink",
                              colorFor === f.id ? "opacity-100" : "opacity-0 focus:opacity-100 group-hover:opacity-100")}>
                            <MoreHorizontal size={16} aria-hidden /></button>)}
                        {f.id && colorFor === f.id && (
                          <div ref={palette} role="group" aria-label={`Colours for ${f.name}`}
                            className="absolute right-0 top-8 z-30 flex gap-1 rounded-row bg-surface p-2 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]">
                            {FOLDER_COLORS.map((c) => (
                              <button key={c} type="button" aria-label={`Colour ${c}`} title={c} aria-pressed={(f.color ?? "none") === c}
                                onClick={() => void setFolderColor(f.id as string, c)}
                                className={cn("h-5 w-5 rounded-full border border-line-strong", c === "none" ? "bg-surface" : TONES[c].swatch,
                                  (f.color ?? "none") === c && "ring-1 ring-ink ring-offset-1 ring-offset-surface")} />))}
                          </div>)}
                      </li>);
                  })}
                </ul>
                <form className="mt-1.5" onSubmit={(e) => { e.preventDefault(); if (!folderName.trim()) return;
                  void api.createFolder(folderName.trim()).then(() => { setFolderName(""); setFolderError(""); void reload(); })
                    .catch((err: unknown) => setFolderError(err instanceof Error ? err.message : "Couldn't make that folder.")); }}>
                  <Input aria-label="New folder" value={folderName} placeholder="+ New folder"
                    onChange={(e) => { setFolderName(e.target.value); setFolderError(""); }} />
                  {folderError && <p role="status" className="mt-1 px-2 text-xs text-danger">{folderError}</p>}
                </form>
              </section>
              <section>
                <div className="mb-1.5 flex items-center justify-between gap-2 px-2">
                  <h2 className={LABEL}>Pages</h2>
                  <label className="relative inline-flex items-center gap-1 text-xs text-muted hover:text-ink">
                    <ArrowUpDown size={14} aria-hidden />
                    <Select aria-label="Sort pages" value={sort} className="cursor-pointer bg-transparent pr-4 text-xs outline-none"
                      onChange={(e) => { const k = e.target.value as SortKey; setSort(k); localStorage.setItem(SORT_KEY, k); }}>
                      {(Object.keys(SORTS) as SortKey[]).map((k) => <option key={k} value={k}>{SORTS[k].label}</option>)}
                    </Select>
                    <ChevronDown size={14} aria-hidden className="pointer-events-none absolute right-0" />
                  </label>
                </div>
                {shown.length ? <Tree notes={shown} parent={null} depth={0} current={id} open={open} onOpen={openPage} folders={folderNames} sort={sort}
                  toggle={(nid) => setOpen((s) => { const n = new Set(s); if (n.has(nid)) n.delete(nid); else n.add(nid); return n; })} />
                  : <p className="px-2 text-sm text-muted">No pages here yet.</p>}
              </section>
            </>
          )}
        </div>
        <details className="group shrink-0 border-t border-line px-4 py-3 text-xs text-muted">
            <summary className="flex cursor-pointer list-none items-center gap-2 px-1 hover:text-ink [&::-webkit-details-marker]:hidden">
              <Mic size={16} aria-hidden />
              <span className="flex-1">{voiceAi === "local" ? `Voice notes tidied on this ${PC}` : "Voice notes kept as spoken"}</span>
              <ChevronDown size={16} aria-hidden className="transition-transform group-open:rotate-180" />
            </summary>
            <div className="mt-2 space-y-3">
              <Select aria-label="Voice notes" value={voiceAi} className="w-full rounded-row bg-paper-2 px-2 py-1 text-ink-2"
                onChange={(e) => { const v = e.target.value as "local" | "off"; setVoiceAi(v); void notesApi.saveSettings(v); }}>
                <option value="local">Tidy with the local AI on this {PC}</option>
                <option value="off">Keep the words as spoken</option>
              </Select>
          </div>
        </details>
      </aside>
      <section aria-label="Page" className="relative min-h-[70vh] min-w-0 overflow-hidden rounded-panel bg-surface shadow-card lg:min-h-0">
        {id && page?.id === id ? (
          <Page key={page.id} note={page} list={list} onSaved={onSaved} onOpen={openPage}
            onDeleted={(del) => {
              localStorage.removeItem(LAST_PAGE);
              deleteWithUndo(`note:${page.id}`, `Deleted “${page.title}”`, async () => { await del(); await reload(); });
              nav("/notes", { state: { cleared: true } });
            }} />
        ) : (
          <p className="px-6 py-24 text-center text-sm text-muted">
            {id && missingId === id ? "That page is gone. Pick another, or start a new one."
              : `Pick a page, or start one.${pip.known ? " Hold KEY on PIP and pick Note, or say “Note” after the wake word, for a voice note." : ""}`}</p>
        )}
      </section>
    </div>
  );
}
