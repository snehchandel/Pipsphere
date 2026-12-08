import { BookOpen, Flag, Lightbulb, Pin, Star } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { NoteBlock, NoteBrief, NotePage } from "../api/types";
import { Button } from "../components/ui/button";
import { Input, PageHeader } from "../components/ui/primitives";
import { cn, todayIso } from "../lib/utils";

const ICONS = { note: BookOpen, star: Star, pin: Pin, book: BookOpen, bulb: Lightbulb, flag: Flag };
const COVERS = ["none", "red", "ink", "mint", "sky", "sun"] as const;
const COVER_CLASS: Record<string, string> = {
  none: "bg-paper-2", red: "bg-today-soft", ink: "bg-ink", mint: "bg-tint-task", sky: "bg-tint-event", sun: "bg-tint-alarm",
};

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

function Editor({ note, folders, onChange }: {
  note: NotePage; folders: { id: string; name: string }[]; onChange: (n: NotePage) => void;
}) {
  const [blocks, setBlocks] = useState<NoteBlock[]>(note.blocks);
  const [title, setTitle] = useState(note.title);
  const [tagText, setTagText] = useState((note.tags ?? []).map((t) => t.name).join(", "));
  const save = async (next: NoteBlock[], nextTitle = title) => {
    const saved = await api.patchNote(note.id, {
      title: nextTitle, blocks: next.map((b) => ({ id: b.id, kind: b.kind, body: b.body })),
    });
    onChange(saved);
  };
  const add = (kind: NoteBlock["kind"]) => {
    const next = [...blocks, { id: "", kind, body: "" }];
    setBlocks(next);
    void save(next);
  };
  const Icon = ICONS[note.icon as keyof typeof ICONS] ?? BookOpen;
  return (
    <article className="overflow-hidden rounded-[var(--radius-card)] bg-surface">
      <div className={cn("flex h-28 items-end px-6 pb-4", COVER_CLASS[note.cover] ?? COVER_CLASS.none)}>
        <span className={cn("flex h-10 w-10 items-center justify-center rounded-[10px] bg-surface text-ink", note.cover === "ink" && "bg-ink text-paper")}>
          <Icon size={18} aria-hidden /></span>
      </div>
      <div className="px-6 py-4">
        <input aria-label="Note title" value={title} onChange={(e) => setTitle(e.target.value)}
          onBlur={() => void save(blocks, title)}
          className="w-full bg-transparent text-[28px] font-bold text-ink outline-none" />
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
          <span>Edited {note.updated_at?.slice(0, 16).replace("T", " ") || "just now"}</span>
          <select aria-label="Folder" value={note.folder_id ?? ""}
            className="rounded-[var(--radius-tag)] bg-paper-2 px-2 py-0.5 text-ink"
            onChange={(e) => void api.patchNote(note.id, { folder_id: e.target.value || null }).then(onChange)}>
            <option value="">No folder</option>
            {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
          <button type="button" aria-pressed={note.starred === 1} className="rounded-[var(--radius-tag)] bg-paper-2 px-2 py-0.5"
            onClick={() => void api.patchNote(note.id, { starred: note.starred ? 0 : 1 }).then(onChange)}>
            {note.starred ? "Favorite" : "Add to favorites"}</button>
          <input aria-label="Tags" value={tagText} placeholder="Tags, comma separated" onChange={(e) => setTagText(e.target.value)}
            onBlur={() => {
              const names = tagText.split(",").map((s) => s.trim()).filter(Boolean);
              void api.setItemTags("note", note.id, names).then((r) => onChange({ ...note, tags: r.tags }));
            }}
            className="min-w-44 rounded-[var(--radius-tag)] bg-paper-2 px-2 py-0.5 text-ink outline-none" />
        </div>
        {/* look of the page, folded away so the row above stays readable */}
        <details className="mt-2 text-xs text-muted">
          <summary className="cursor-pointer select-none hover:text-ink">Icon and cover</summary>
          <div className="mt-2 flex flex-wrap items-center gap-4">
            <span className="flex gap-1" role="group" aria-label="Icon">
            {(Object.keys(ICONS) as (keyof typeof ICONS)[]).map((name) => {
              const Glyph = ICONS[name];
              return <button key={name} type="button" aria-label={`Icon ${name}`} title={name} aria-pressed={note.icon === name}
                className={cn("rounded-[6px] p-1", note.icon === name ? "bg-today-soft text-today" : "hover:bg-paper-2")}
                onClick={() => void api.patchNote(note.id, { icon: name }).then(onChange)}><Glyph size={14} aria-hidden /></button>;
            })}
          </span>
          <span className="flex gap-1" role="group" aria-label="Cover">{COVERS.map((c) => (
            <button key={c} type="button" aria-label={`Cover ${c}`} title={c}
              className={cn("h-4 w-4 rounded-[4px] ring-offset-1", COVER_CLASS[c], note.cover === c && "ring-2 ring-today")}
              onClick={() => void api.patchNote(note.id, { cover: c }).then(onChange)} />))}</span>
          </div>
        </details>
        <div className="mt-4 space-y-2">
          {blocks.map((b, i) => (
            <div key={b.id || i} className="group">
              {b.kind === "heading" ? (
                <input aria-label="Heading" value={b.body} className="w-full bg-transparent text-lg font-bold outline-none"
                  onChange={(e) => setBlocks(blocks.map((x, k) => k === i ? { ...x, body: e.target.value } : x))}
                  onBlur={() => void save(blocks)} />
              ) : (
                <textarea aria-label={b.kind === "paragraph" ? "Paragraph" : b.kind} value={b.body} rows={b.kind === "paragraph" ? 3 : 2}
                  placeholder={b.kind === "task" ? "Task…" : b.kind === "event" ? "Event…" : "Write…"}
                  className="w-full resize-y bg-transparent text-sm leading-relaxed outline-none"
                  onChange={(e) => setBlocks(blocks.map((x, k) => k === i ? { ...x, body: e.target.value } : x))}
                  onBlur={() => void save(blocks)} />
              )}
              {b.body.trim() && b.kind !== "heading" && (
                <span className="mt-1 flex flex-wrap gap-1">
                  {(["task", "reminder", "event"] as const).map((as_kind) => (
                    <Button key={as_kind} size="sm" variant="ghost" onClick={() => void api.promoteNote(note.id, {
                      as_kind, title: b.body.trim(), date: todayIso(),
                    })}>Make {as_kind === "event" ? "a calendar item" : as_kind === "task" ? "a task" : "a reminder"}</Button>
                  ))}
                </span>
              )}
            </div>))}
        </div>
        <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-3">
          <Button size="sm" onClick={() => add("paragraph")}>Text</Button>
          <Button size="sm" onClick={() => add("heading")}>Heading</Button>
          <Button size="sm" onClick={() => add("task")}>Task</Button>
          <Button size="sm" onClick={() => add("event")}>Event</Button>
          <Button size="sm" onClick={() => add("note")}>Note</Button>
          <Button size="sm" variant="primary" onClick={async () => {
            const pcm = await recordPcm();
            const r = await api.dictateNote(note.id, pcm);
            setBlocks(r.note.blocks);
            setTitle(r.note.title);
            onChange(r.note);
          }}>Record a note</Button>
        </div>
      </div>
    </article>
  );
}

export default function NotesView() {
  const { id } = useParams();
  const nav = useNavigate();
  const [list, setList] = useState<{ folders: { id: string; name: string }[]; notes: NoteBrief[] }>({ folders: [], notes: [] });
  const [page, setPage] = useState<NotePage | null>(null);
  const [folderName, setFolderName] = useState("");
  const [folder, setFolder] = useState<string | null>(null);
  const [listTick, setListTick] = useState(0);
  useEffect(() => {
    void api.notes(folder ?? undefined).then(setList).catch(() => undefined);
  }, [id, folder, listTick]);
  useEffect(() => {
    if (!id) return;
    let live = true;
    void api.note(id).then((n) => { if (live) setPage(n); }).catch(() => { if (live) setPage(null); });
    return () => { live = false; };
  }, [id]);
  return (
    <>
      <PageHeader title="Notes" subtitle="Pages, folders, and a voice note cleaned into text" actions={
        <Button size="sm" variant="primary" onClick={() => void api.createNote("Untitled", folder).then((n) => { nav(`/notes/${n.id}`); })}>
          New note</Button>} />
      <div className="grid items-start gap-5 lg:grid-cols-[240px_minmax(0,1fr)]">
        <aside aria-label="Folders and notes" className="space-y-4">
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (!folderName.trim()) return;
            void api.createFolder(folderName.trim()).then(() => { setFolderName(""); setListTick((n) => n + 1); }); }}>
            <Input aria-label="New folder" value={folderName} onChange={(e) => setFolderName(e.target.value)} placeholder="New folder" />
          </form>
          <ul className="space-y-1 text-sm">
            <li><button type="button" onClick={() => setFolder(null)}
              className={cn("w-full rounded-[10px] px-2 py-1 text-left", folder === null ? "bg-today-soft text-today" : "text-muted hover:bg-surface")}>
              All notes</button></li>
            {list.folders.map((f) => (
              <li key={f.id}><button type="button" onClick={() => setFolder(f.id)}
                className={cn("w-full rounded-[10px] px-2 py-1 text-left", folder === f.id ? "bg-today-soft text-today" : "text-muted hover:bg-surface")}>
                {f.name}</button></li>))}
          </ul>
          <ul className="space-y-1">
            {list.notes.map((n) => (
              <li key={n.id}>
                <button type="button" onClick={() => nav(`/notes/${n.id}`)}
                  className={cn("flex w-full items-center gap-2 rounded-[10px] px-2 py-1.5 text-left text-sm",
                    id === n.id ? "bg-today-soft text-today" : "hover:bg-surface")}>
                  {n.starred ? <Star size={14} aria-hidden /> : null}
                  <span className="truncate">{n.title}</span>
                </button>
              </li>))}
          </ul>
        </aside>
        {id && page?.id === id ? <Editor key={page.id} note={page} folders={list.folders} onChange={(n) => {
          setPage(n);
          setListTick((n0) => n0 + 1);
        }} /> : (
          <p className="rounded-[var(--radius-card)] bg-surface px-6 py-16 text-center text-sm text-muted">
            Pick a note, or start one. A recording is transcribed, cleaned, and left as text until you promote it.</p>)}
      </div>
    </>
  );
}
