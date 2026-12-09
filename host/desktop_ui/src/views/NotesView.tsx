import { BookOpen, Briefcase, Calendar, ChevronRight, CircleCheck, FilePlus2, FileText, Flag, Heart, Home, Leaf, Lightbulb,
  Mic, Music, Pin, Search, Sparkles, Star, Trash2, Users, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import { type NoteList, notesApi } from "../api/notes";
import type { NoteBrief, NoteHit, NotePage } from "../api/types";
import { BlockEditor } from "../components/notes/BlockEditor";
import { PipRecorder } from "../components/notes/PipRecorder";
import { type Block, blank, forSave } from "../components/notes/blocks";
import { Button } from "../components/ui/button";
import { Pill } from "../components/ui/pill";
import { Input, PageHeader } from "../components/ui/primitives";
import { cn, todayIso } from "../lib/utils";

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

function NoteIcon({ icon, size = 16, className }: { icon?: string; size?: number; className?: string }) {
  const Glyph = NOTE_ICONS[icon ?? "note"] ?? FileText;
  return <Glyph size={size} aria-hidden className={className} />;
}

async function recordPcm(ms = 7000): Promise<ArrayBuffer> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const ctx = new AudioContext();
  const source = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];
  proc.onaudioprocess = (ev) => chunks.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
  source.connect(proc);
  proc.connect(ctx.destination);
  await new Promise((r) => window.setTimeout(r, ms));
  proc.disconnect();
  source.disconnect();
  stream.getTracks().forEach((t) => t.stop());
  const rate = ctx.sampleRate;
  await ctx.close();
  const length = chunks.reduce((n, c) => n + c.length, 0);
  const mono = new Float32Array(length);
  let o = 0;
  for (const c of chunks) { mono.set(c, o); o += c.length; }
  const outRate = 16000;
  const outLen = Math.floor(mono.length * outRate / rate);
  const pcm = new Int16Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const s = mono[Math.min(mono.length - 1, Math.floor(i * rate / outRate))] ?? 0;
    pcm[i] = Math.max(-1, Math.min(1, s)) * 0x7fff;
  }
  return pcm.buffer;
}

// ---- the page ----------------------------------------------------------------------------------------------------
function Page({ note, list, onSaved, onOpen }: {
  note: NotePage; list: NoteList; onSaved: (n: NotePage) => void; onOpen: (id: string) => void;
}) {
  const nav = useNavigate();
  const [blocks, setBlocks] = useState<Block[]>(() => (note.blocks.length ? note.blocks as Block[] : [blank()]));
  const [title, setTitle] = useState(note.title);
  const [tagText, setTagText] = useState((note.tags ?? []).map((t) => t.name).join(", "));
  const [suggested, setSuggested] = useState<{ name: string; why: string }[]>([]);
  const [saved, setSaved] = useState<"saved" | "saving" | "error">("saved");
  const [flash, setFlash] = useState("");
  const pending = useRef<number | null>(null);
  const latest = useRef(blocks);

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
    setTagText(r.tags.map((t) => t.name).join(", "));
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
  return (
    <article aria-label={`Page ${note.title}`} className="min-w-0 overflow-visible rounded-[var(--radius-card)] bg-surface">
      {cover && <div className={cn("h-24 rounded-t-[var(--radius-card)]", cover)} />}
      <div className="px-8 pb-10 pt-6 sm:px-16">
        <nav aria-label="Where this page is" className="mb-3 flex flex-wrap items-center gap-1 text-xs text-muted">
          {folder && <span>{folder.name}</span>}
          {(note.path ?? []).map((p) => (
            <span key={p.id} className="flex items-center gap-1">
              {(folder || p !== note.path?.[0]) && <ChevronRight size={12} aria-hidden />}
              <button type="button" className="flex items-center gap-1 rounded-[6px] px-1 hover:bg-paper-2 hover:text-ink" onClick={() => onOpen(p.id)}>
                <NoteIcon icon={p.icon} size={12} />{p.title}</button>
            </span>))}
        </nav>
        <div className="flex items-start gap-3">
          <details className="relative">
            <summary aria-label="Page icon" className="flex h-11 w-11 cursor-pointer list-none items-center justify-center rounded-[10px] bg-paper-2 text-ink hover:bg-line">
              <NoteIcon icon={note.icon} size={22} /></summary>
            <div className="absolute left-0 top-12 z-20 w-64 rounded-[12px] bg-surface p-2 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]">
              <div role="group" aria-label="Icon" className="grid grid-cols-8 gap-1">
                {Object.keys(NOTE_ICONS).map((k) => (
                  <button key={k} type="button" aria-label={`Icon ${k}`} aria-pressed={note.icon === k}
                    className={cn("flex h-7 w-7 items-center justify-center rounded-[6px]", note.icon === k ? "bg-today-soft text-today" : "hover:bg-paper-2")}
                    onClick={() => void patch({ icon: k })}><NoteIcon icon={k} size={15} /></button>))}
              </div>
              <div role="group" aria-label="Cover" className="mt-2 flex gap-1">
                {COVERS.map((c) => (
                  <button key={c} type="button" aria-label={`Cover ${c}`} title={c}
                    className={cn("h-5 w-5 rounded-[5px]", c === "none" ? "bg-paper-2" : COVER_CLASS[c], note.cover === c && "ring-2 ring-today ring-offset-1")}
                    onClick={() => void patch({ cover: c })} />))}
              </div>
            </div>
          </details>
          <input aria-label="Page title" value={title} placeholder="Untitled" onChange={(e) => setTitle(e.target.value)}
            onBlur={() => { if (title.trim() !== note.title) void patch({ title: title.trim() || "Untitled" }); }}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); (e.target as HTMLInputElement).blur(); } }}
            className="min-w-0 flex-1 bg-transparent text-[32px] font-bold leading-tight text-ink outline-none placeholder:text-muted" />
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">
          {note.source === "pip" && <Pill kind="neutral" icon={false}><Mic size={12} aria-hidden className="mr-1 inline align-[-2px]" />from PIP</Pill>}
          {note.source === "dictation" && <Pill kind="neutral" icon={false}>dictated</Pill>}
          <button type="button" aria-pressed={note.starred === 1} onClick={() => void patch({ starred: !note.starred })}
            className={cn("flex items-center gap-1 rounded-[8px] px-2 py-0.5 hover:bg-paper-2", note.starred ? "text-today" : "")}>
            <Star size={13} aria-hidden fill={note.starred ? "currentColor" : "none"} />{note.starred ? "Favourite" : "Add to favourites"}</button>
          <select aria-label="Folder" value={note.folder_id ?? ""} className="rounded-[8px] bg-paper-2 px-2 py-0.5 text-ink-2"
            onChange={(e) => void patch({ folder_id: e.target.value || null })}>
            <option value="">No folder</option>
            {list.folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
          <input aria-label="Tags" value={tagText} placeholder="Tags, comma separated" onChange={(e) => setTagText(e.target.value)}
            onBlur={() => void saveTags(tagText.split(",").map((s) => s.trim()).filter(Boolean))}
            className="min-w-44 rounded-[8px] bg-paper-2 px-2 py-0.5 text-ink outline-none" />
          <span className="ml-auto" aria-live="polite">{saved === "saving" ? "Saving…" : saved === "error" ? "Not saved. Check PIP is running." : "Saved"}</span>
        </div>
        {suggested.length > 0 && (
          <div aria-label="Suggested tags" className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted">
            <span>Suggested tags</span>
            {suggested.map((s) => (
              <button key={s.name} type="button" title={s.why} aria-label={`Add tag ${s.name}`}
                className="rounded-full bg-paper-2 px-2 py-0.5 font-semibold text-ink-2 hover:bg-line"
                onClick={() => void saveTags([...(note.tags ?? []).map((t) => t.name), s.name])}>+ {s.name}</button>))}
          </div>)}
        {flash && <p role="status" className="mt-2 text-sm text-danger">{flash}</p>}
        <div className="mt-6">
          <BlockEditor blocks={blocks} onChange={change} pages={list.notes} pageId={note.id}
            onOpenPage={(t) => void flush().then(() => openPage(t))} onMention={(k, id) => void openMention(k, id)}
            onPromote={(text, as_kind) => void api.promoteNote(note.id, { as_kind, title: text.replace(/\[\[|\]\]/g, "").slice(0, 120), date: todayIso() })
              .then((r) => setFlash(`Made ${as_kind === "event" ? "a calendar item" : `a ${as_kind}`}: ${r.title}`))
              .catch((e: unknown) => setFlash(e instanceof Error ? e.message : "Couldn't make that."))} />
        </div>
        <section aria-label="Pages inside" className="mt-6">
          {(note.children ?? []).length > 0 && <h2 className="mb-1 text-sm font-semibold text-muted">Pages inside</h2>}
          <ul className="space-y-0.5">
            {(note.children ?? []).map((c) => (
              <li key={c.id}><button type="button" onClick={() => onOpen(c.id)}
                className="flex w-full items-center gap-2 rounded-[8px] px-2 py-1.5 text-left text-[15px] font-semibold text-ink hover:bg-paper-2">
                <NoteIcon icon={c.icon} className="text-muted" />{c.title}</button></li>))}
          </ul>
          <Button size="sm" variant="ghost" className="mt-1" onClick={() => void notesApi.create({ title: "Untitled", parent_id: note.id }).then((n) => onOpen(n.id))}>
            <FilePlus2 size={14} aria-hidden />Add a page inside</Button>
        </section>
        {(note.backlinks ?? []).length > 0 && (
          <section aria-label="Linked from" className="mt-6 rounded-[12px] bg-paper-2 px-4 py-3">
            <h2 className="mb-1 text-sm font-semibold text-ink">Linked from {note.backlinks?.length} page{note.backlinks?.length === 1 ? "" : "s"}</h2>
            <ul className="space-y-1">
              {note.backlinks?.map((b) => (
                <li key={b.id}><button type="button" onClick={() => onOpen(b.id)} className="w-full rounded-[8px] px-2 py-1 text-left hover:bg-surface">
                  <span className="flex items-center gap-2 text-sm font-semibold text-ink"><NoteIcon icon={b.icon} size={14} className="text-muted" />{b.title}</span>
                  {b.context && <span className="block truncate pl-6 text-xs text-muted">{b.context}</span>}
                </button></li>))}
            </ul>
          </section>)}
        {note.raw_transcript && (
          <details className="mt-4 text-sm text-muted">
            <summary className="cursor-pointer select-none hover:text-ink">What you said, word for word</summary>
            <p className="mt-2 whitespace-pre-wrap rounded-[10px] bg-paper-2 px-4 py-3 text-ink-2">{note.raw_transcript}</p>
          </details>)}
        <div className="mt-6 flex flex-wrap gap-2 border-t border-line pt-4">
          <Button size="sm" onClick={async () => {
            try {
              const r = await api.dictateNote(note.id, await recordPcm());
              const next = r.note.blocks as Block[];
              latest.current = next;
              setBlocks(next);
              onSaved(r.note);
            } catch (e) { setFlash(e instanceof Error ? e.message : "Couldn't record."); }
          }}><Mic size={14} aria-hidden />Record 7 seconds into this page</Button>
          <Button size="sm" variant="danger" onClick={async () => {
            if (!window.confirm(`Delete "${note.title}"? Pages inside it move up a level.`)) return;
            await notesApi.remove(note.id);
            nav("/notes");
          }}><Trash2 size={14} aria-hidden />Delete page</Button>
        </div>
      </div>
    </article>
  );
}

// ---- the sidebar ---------------------------------------------------------------------------------------------------
function Tree({ notes, parent, depth, current, open, toggle, onOpen }: {
  notes: NoteBrief[]; parent: string | null; depth: number; current?: string; open: Set<string>;
  toggle: (id: string) => void; onOpen: (id: string) => void;
}) {
  const ids = new Set(notes.map((n) => n.id));
  const level = notes.filter((n) => (parent === null ? !n.parent_id || !ids.has(n.parent_id) : n.parent_id === parent))
    .sort((a, b) => a.title.localeCompare(b.title));
  if (!level.length) return null;
  return (
    <ul role={depth ? "group" : "tree"} aria-label={depth ? undefined : "Pages"} className="space-y-px">
      {level.map((n) => {
        const kids = notes.some((c) => c.parent_id === n.id);
        const isOpen = open.has(n.id);
        return (
          <li key={n.id} role="treeitem" aria-expanded={kids ? isOpen : undefined} aria-selected={current === n.id}>
            <div className={cn("group flex items-center rounded-[8px] pr-1 text-sm", current === n.id ? "bg-today-soft text-today" : "text-ink-2 hover:bg-surface")}
              style={{ paddingLeft: `${depth * 14}px` }}>
              <button type="button" aria-label={isOpen ? `Fold ${n.title}` : `Unfold ${n.title}`} onClick={() => toggle(n.id)}
                className={cn("flex h-6 w-5 shrink-0 items-center justify-center rounded-[5px] text-muted", !kids && "invisible")}>
                <ChevronRight size={13} aria-hidden className={cn("transition-transform", isOpen && "rotate-90")} /></button>
              <button type="button" onClick={() => onOpen(n.id)} className="flex min-w-0 flex-1 items-center gap-2 py-1 text-left">
                <NoteIcon icon={n.icon} size={14} className="shrink-0 text-muted" /><span className="truncate">{n.title}</span>
                {n.source === "pip" && <Mic size={11} aria-label="from PIP" className="shrink-0 text-muted" />}
              </button>
            </div>
            {kids && isOpen && <Tree notes={notes} parent={n.id} depth={depth + 1} current={current} open={open} toggle={toggle} onOpen={onOpen} />}
          </li>);
      })}
    </ul>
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
            className={cn("flex w-full items-center gap-2 rounded-[8px] px-2 py-1 text-left text-sm",
              current === n.id ? "bg-today-soft text-today" : "text-ink-2 hover:bg-surface")}>
            <NoteIcon icon={n.icon} size={14} className="shrink-0 text-muted" /><span className="truncate">{n.title}</span></button></li>))}
      </ul>
    </section>
  );
}

export default function NotesView() {
  const { id } = useParams();
  const nav = useNavigate();
  const { state } = useLive();
  const [list, setList] = useState<NoteList>({ folders: [], notes: [], recent: [] });
  const [page, setPage] = useState<NotePage | null>(null);
  const [missingId, setMissingId] = useState<string | null>(null);
  const [folder, setFolder] = useState<string | null>(null);
  const [folderName, setFolderName] = useState("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<NoteHit[] | null>(null);
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [voiceAi, setVoiceAi] = useState<"local" | "off">("local");

  const reload = useCallback(() => notesApi.list().then(setList).catch(() => undefined), []);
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
  useEffect(() => {
    const q = query.trim();
    if (!q) return;
    const t = window.setTimeout(() => void notesApi.search(q).then((r) => setHits(r.results)).catch(() => setHits([])), 150);
    return () => window.clearTimeout(t);
  }, [query]);

  const openPage = useCallback((nid: string) => nav(`/notes/${nid}`), [nav]);
  const shown = useMemo(() => (folder ? list.notes.filter((n) => n.folder_id === folder) : list.notes), [list.notes, folder]);
  const favourites = list.notes.filter((n) => n.starred);
  const onSaved = useCallback((n: NotePage) => {
    setPage((p) => (p && p.id === n.id ? { ...p, ...n, tags: n.tags ?? p.tags } : p));
    void reload();
  }, [reload]);

  return (
    <>
      <PageHeader title="Notes" subtitle="Pages in Markdown. Type / for blocks, [[ to link a page, @ for a task. Record on PIP, or say “Note” to it, for a voice note."
        actions={<Button size="sm" variant="primary" onClick={() => void notesApi.create({ title: "Untitled", folder_id: folder }).then((n) => openPage(n.id))}>
          <FilePlus2 size={14} aria-hidden />New page</Button>} />
      <div className="grid items-start gap-5 lg:grid-cols-[260px_minmax(0,1fr)]">
        <aside aria-label="Pages and folders" className="space-y-5">
          <PipRecorder onOpen={openPage} />
          <label className="relative block">
            <Search size={14} aria-hidden className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
            <Input aria-label="Search notes" type="search" value={query} onChange={(e) => setQuery(e.target.value)}
              placeholder="Search notes" className="pl-8" />
          </label>
          {query.trim() && hits !== null ? (
            <section aria-label="Search results">
              <h2 className="mb-1 px-2 text-xs font-semibold text-muted">{hits.length ? `${hits.length} found` : "Nothing found. Try fewer words."}</h2>
              <ul className="space-y-1">
                {hits.map((h) => (
                  <li key={h.id}><button type="button" onClick={() => openPage(h.id)} className="w-full rounded-[8px] px-2 py-1.5 text-left hover:bg-surface">
                    <span className="flex items-center gap-2 text-sm font-semibold text-ink"><NoteIcon icon={h.icon} size={14} className="text-muted" />{h.title}</span>
                    {h.snippet && <span className="line-clamp-2 block pl-6 text-xs text-muted">{h.snippet}</span>}
                  </button></li>))}
              </ul>
            </section>
          ) : (
            <>
              <ShortList title="Favourites" label="Favourites" notes={favourites} current={id} onOpen={openPage} />
              <ShortList title="Recently viewed" label="Recently viewed" notes={list.recent.slice(0, 5)} current={id} onOpen={openPage} />
              <section aria-label="Folders">
                <h2 className="mb-1 px-2 text-xs font-semibold text-muted">Folders</h2>
                <ul className="space-y-px text-sm">
                  {[{ id: null as string | null, name: "All pages" }, ...list.folders].map((f) => (
                    <li key={f.id ?? "all"}><button type="button" aria-pressed={folder === f.id} onClick={() => setFolder(f.id)}
                      className={cn("w-full rounded-[8px] px-2 py-1 text-left", folder === f.id ? "bg-paper-2 font-semibold text-ink" : "text-muted hover:bg-surface")}>
                      {f.name}</button></li>))}
                </ul>
                <form className="mt-1" onSubmit={(e) => { e.preventDefault(); if (!folderName.trim()) return;
                  void api.createFolder(folderName.trim()).then(() => { setFolderName(""); void reload(); }); }}>
                  <Input aria-label="New folder" value={folderName} onChange={(e) => setFolderName(e.target.value)} placeholder="New folder" />
                </form>
              </section>
              <section>
                <h2 className="mb-1 px-2 text-xs font-semibold text-muted">Pages</h2>
                {shown.length ? <Tree notes={shown} parent={null} depth={0} current={id} open={open} onOpen={openPage}
                  toggle={(nid) => setOpen((s) => { const n = new Set(s); if (n.has(nid)) n.delete(nid); else n.add(nid); return n; })} />
                  : <p className="px-2 text-sm text-muted">No pages here yet.</p>}
              </section>
            </>
          )}
          <label className="block px-2 text-xs text-muted">
            <span className="mb-1 block font-semibold">Voice notes from PIP</span>
            <select aria-label="Voice notes from PIP" value={voiceAi} className="w-full rounded-[8px] bg-paper-2 px-2 py-1 text-ink-2"
              onChange={(e) => { const v = e.target.value as "local" | "off"; setVoiceAi(v); void notesApi.saveSettings(v); }}>
              <option value="local">Tidy with the local AI on this PC</option>
              <option value="off">Keep the words as spoken</option>
            </select>
          </label>
        </aside>
        {id && page?.id === id ? (
          <Page key={page.id} note={page} list={list} onSaved={onSaved} onOpen={openPage} />
        ) : (
          <p className="rounded-[var(--radius-card)] bg-surface px-6 py-16 text-center text-sm text-muted">
            {id && missingId === id ? "That page is gone. Pick another, or start a new one."
              : "Pick a page, or start one. Hold KEY on PIP and pick Note, or say “Note” after the wake word, for a voice note."}</p>
        )}
      </div>
    </>
  );
}
