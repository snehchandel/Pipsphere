import { Cpu, Laptop, LayoutList, Loader2, Mic, Plus, Search, Smartphone, Sparkles, Trash2, Upload, Users, Waypoints, X } from "lucide-react";
import type { DragEvent } from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive, usePip } from "../api/live";
import type { Folder, MeetingHit, MeetingList, MeetingListItem } from "../api/types";
import type { AskEngine } from "../components/AskPanel";
import { FileMeetingsDialog, MeetingFolderPicker } from "../components/MeetingFolders";
import { MeetingGraphView, meetingOf } from "../components/MeetingGraph";
import { MeetingReview, StatusBadge } from "../components/MeetingReview";
import { useMentionMenu } from "../components/MentionMenu";
import { NewRecordingDialog, RecordingStrip } from "../components/RecordPanel";
import { Button } from "../components/ui/button";
import { Dialog } from "../components/ui/dialog";
import { Empty, Input } from "../components/ui/primitives";
import { IconButton, Tabs } from "../components/ui/controls";
import { TopBar } from "../components/ui/shell";
import { folderName, inMeetingFolder, NO_FOLDER, setMeetingFolder, useMeetingFolder } from "../lib/meetingFolder";
import { clock } from "../lib/meetingFormat";
import { cn } from "../lib/utils";
import { formatTime } from "../lib/format";
import { PC } from "../lib/platform";

/* Meetings: a sidebar to start a recording, find a meeting (words in any transcript, or a question) and pick one;
   the meeting itself on the right (MeetingReview). Everything is transcribed and summarised on this PC. */

const AUDIO = /\.(m4a|mp3|wav|ogg|oga|opus|flac|webm|aac|mp4|mov|mkv|wma)$/i;
const SOURCE_ICON = { DEVICE: Mic, PC: Laptop, PHONE: Smartphone, APP: Smartphone, IMPORT: Upload } as const;

function dayLabel(iso: string): string {
  const d = new Date(iso), today = new Date();
  const days = Math.round((new Date(today.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 86400000);
  return days === 0 ? "Today" : days === 1 ? "Yesterday" : days < 7 ? "This week" : d.toLocaleDateString([], { month: "long", year: "numeric" });
}

/* Find (exact words, no AI: the hits are listed here) or Ask (a conversation on its own page, kept under Recent) -
   both across every meeting (ADR-053), or only the open folder's (ADR-076). */
function FindBox({ folder, where, onOpen, onAsk }: {
  folder: string; where: string; onOpen: (id: string, at?: number) => void; onAsk: (q: string, engine: AskEngine) => void;
}) {
  const { run } = useLive();
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [hits, setHits] = useState<MeetingHit[] | null>(null);
  const box = useRef<HTMLInputElement>(null);
  const mention = useMentionMenu({ value: q, setValue: setQ, field: box, placement: "below", folder });
  const ok = q.trim().length >= 2;
  const find = async () => {
    if (!ok) return;
    setBusy(true);
    const r = await run(() => api.searchMeetings(q.trim(), folder));
    if (r) setHits(r.hits);
    setBusy(false);
  };
  const ask = (engine: AskEngine) => {
    if (q.trim().length < 3) return;
    onAsk(q.trim(), engine);
  };
  const clear = () => { setQ(""); setHits(null); };
  return (
    <div className="space-y-2">
      <div className="relative">
        <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
        <Input ref={box} aria-label={where ? `Search the meetings in ${where} or ask a question` : "Search all meetings or ask a question"} className="h-8 pl-8 pr-7 text-sm" value={q}
          placeholder={where ? `Search or ask: ${where}…  (@ for a person or meeting)` : "Search or ask your meetings…  (@ for a person or meeting)"} {...mention.fieldProps}
          onChange={(e) => { setQ(e.target.value); mention.track(); }}
          onKeyDown={(e) => {
            if (mention.onKeyDown(e)) return;
            if (e.key === "Enter") void find();
            if (e.key === "Escape") clear();
          }} />
        {mention.menu}
        {q && <button aria-label="Clear the search" onClick={clear} className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-1 text-muted hover:bg-paper-2">
          <X size={15} /></button>}
      </div>
      {ok && <div className="flex flex-wrap gap-1">
        <Button size="sm" disabled={busy} onClick={() => void find()}>
          {busy ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Search size={14} aria-hidden />} Find</Button>
        <Button size="sm" variant="secondary" disabled={q.trim().length < 3} onClick={() => ask("local")} title={`Answer it from ${where ? `the meetings in ${where} only` : "all your meetings"}, on this ${PC}`}>
          <Cpu size={14} aria-hidden /> Ask</Button>
        <Button size="sm" variant="ghost" disabled={q.trim().length < 3} onClick={() => ask("kimi")} title="Ask Kimi instead (uses your AI budget)">
          <Sparkles size={14} aria-hidden /> Kimi</Button>
      </div>}
      {/* the hits scroll in their own box (at most ~a third of the window) so the meeting list stays in view */}
      {hits && <div className="flex items-center justify-between text-xs text-muted">
        <span>{hits.length === 0 ? `Nothing found in ${where || "your meetings"}.` : `${hits.length} match${hits.length === 1 ? "" : "es"} in ${where || "your meetings"}`}</span>
        <button aria-label="Close the results" title="Close" onClick={() => setHits(null)} className="rounded-full p-1 hover:bg-paper-2"><X size={15} /></button></div>}
      {hits && hits.length > 0 && (
        <ul className="max-h-[30vh] overflow-y-auto rounded-row border border-line bg-surface p-1">
          {hits.map((h, i) => (
            <li key={i}><button className="w-full cursor-pointer rounded-inner px-2 py-1.5 text-left text-xs hover:bg-paper-2/70" onClick={() => onOpen(h.meeting_id, h.start_s)}>
              <span className="font-semibold">{h.title}</span> <span className="text-muted">{h.date}{h.at && ` @ ${h.at}`}</span>
              <span className="block text-muted">{h.snippet.split("**").map((part, j) => (j % 2 ? <b key={j} className="text-ink">{part}</b> : <span key={j}>{part}</span>))}</span>
            </button></li>))}
        </ul>)}
    </div>
  );
}

function MeetingRow({ m, selected, onPick }: { m: MeetingListItem; selected: boolean; onPick: () => void }) {
  const Icon = SOURCE_ICON[m.source as keyof typeof SOURCE_ICON] ?? Mic;
  return (
    <button onClick={onPick} aria-pressed={selected}
      className={cn("relative w-full cursor-pointer rounded-row px-2 py-1.5 text-left", selected ? "bg-accent-soft text-ink" : "hover:bg-paper-2")}>
      {selected && <span aria-hidden className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-accent" />}
      <p className="flex items-center gap-1.5 truncate text-sm font-medium"><Icon size={14} className="shrink-0 text-muted" aria-hidden />
        <span className="truncate">{m.title}</span></p>
      <p className="pl-[18px] font-mono text-2xs text-muted">
        {formatTime(new Date(m.started_at))} · <span className="tabular">{clock(m.duration_s)}</span>
        {m.speaker_names.length > 0 && <> · <Users size={12} className="inline" aria-hidden /> {m.speaker_names.length}</>}</p>
      {(m.status !== "READY" || m.summary_status === "QUEUED" || m.summary_status === "SUMMARIZING") && <div className="mt-1">
        {m.status !== "READY" ? <StatusBadge m={m} /> : <span className="text-xs">Writing the note…</span>}</div>}
    </button>
  );
}

export default function MeetingsView() {
  const pip = usePip();
  const { meetingEvt, run, streamsN, pcRec } = useLive();
  const [list, setList] = useState<MeetingList | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [jump, setJump] = useState<{ t: number; n: number } | null>(null);
  const [node, setNode] = useState<string | null>(null);
  const [drop, setDrop] = useState(false);
  const [rec, setRec] = useState(false);
  const folder = useMeetingFolder();
  const [folders, setFolders] = useState<Folder[]>([]);
  const [filing, setFiling] = useState(false);
  const where = folderName(folder, folders);
  const [voicesOpen, setVoicesOpen] = useState(false);
  const [importing, setImporting] = useState("");
  const [params, setParams] = useSearchParams();
  const tab = params.get("view") === "graph" ? "graph" : "list";
  const setTab = (t: "list" | "graph") => setParams(t === "graph" ? { view: "graph" } : {}, { replace: true });
  const input = useRef<HTMLInputElement>(null);
  const nav = useNavigate();
  const pick = (id: string | null) => { setSel(id); setNode(id ? `meeting:${id}` : null); };
  // ?id=<meeting>[&at=<seconds>] (a task's "Meeting" pill, a folder, an answer's source): open that meeting once
  // (at that moment), then drop it from the address
  const wantId = params.get("id");
  const wantAt = params.get("at");
  if (wantId && sel !== wantId) { setSel(wantId); setNode(`meeting:${wantId}`); }
  const want = wantId && wantAt !== null && Number.isFinite(Number(wantAt)) ? `${wantId}@${wantAt}` : "";
  const [jumped, setJumped] = useState("");
  if (want && jumped !== want) { setJumped(want); setJump({ t: Number(wantAt), n: (jump?.n ?? 0) + 1 }); }
  if (!wantId && jumped) setJumped("");  // the same source may be opened again later
  useEffect(() => {
    if (wantId) setParams(params.get("view") === "graph" ? { view: "graph" } : {}, { replace: true });
  }, [wantId, params, setParams]);
  const open = (id: string, at?: number) => {
    pick(id); setTab("list"); setJump(at !== undefined ? { t: at, n: Date.now() } : null);
  };
  // a question opens its own conversation page (kept under Recent)
  const ask = (q: string, engine: AskEngine) => nav(`/meetings/ask${folder ? `?folder=${encodeURIComponent(folder)}` : ""}`, { state: { q, engine } });
  const pickNode = (id: string | null) => { setNode(id); const mid = meetingOf(id); if (mid) setSel(mid); };
  const [voices, setVoices] = useState<{ id: string; name: string }[]>([]);
  // ?title=<name> (a meeting pill that only knows the meeting's name): open the newest meeting of that name
  const wantTitle = params.get("title");
  const [titled, setTitled] = useState("");
  if (wantTitle && list && titled !== wantTitle) {
    setTitled(wantTitle);
    const t = wantTitle.trim().toLowerCase();
    const hit = list.meetings.find((m) => m.title.trim().toLowerCase() === t)
      ?? list.meetings.find((m) => m.title.toLowerCase().includes(t));
    if (hit) { setSel(hit.id); setNode(`meeting:${hit.id}`); }
  }
  if (!wantTitle && titled) setTitled("");
  useEffect(() => {
    if (wantTitle && titled === wantTitle) setParams(params.get("view") === "graph" ? { view: "graph" } : {}, { replace: true });
  }, [wantTitle, titled, params, setParams]);
  const load = useCallback(() => {
    void api.meetings().then((l) => {
      setList(l);
      setSel((s) => (s && l.meetings.some((m) => m.id === s) ? s : l.meetings.find((m) => !m.archived && inMeetingFolder(m, folder))?.id ?? null));
    }).catch(() => undefined);
    void api.folders().then((r) => {
      setFolders(r.folders);
      if (folder && folder !== NO_FOLDER && !r.folders.some((f) => f.id === folder)) setMeetingFolder("");  // it was deleted
    }).catch(() => undefined);
    void api.voices().then(setVoices).catch(() => undefined);
  }, [folder]);
  // a recording made or imported here belongs to the open folder
  const file = async (id: string) => { if (folder && folder !== NO_FOLDER) { await run(() => api.moveMeetings([id], folder)); load(); } };
  useEffect(() => { load(); }, [load, streamsN, pcRec.active]);
  const tick = meetingEvt.status === "TRANSCRIBING" && meetingEvt.progress !== undefined;
  useEffect(() => { if (meetingEvt.n > 0 && !tick) load(); }, [meetingEvt, tick, load]);
  const upload = async (f: File) => {
    setImporting(f.name);
    const r = await run(() => api.importMeeting(f, f.name.replace(/\.[^.]+$/, "")));
    setImporting("");
    if (r) { await file(r.id); pick(r.id); load(); }
  };

  const all: MeetingListItem[] = (list?.meetings ?? []).map((m) => (tick && m.id === meetingEvt.id
    ? { ...m, status: "TRANSCRIBING", progress: meetingEvt.progress ?? m.progress } : m));
  const active = all.filter((m) => !m.archived);
  const items = active.filter((m) => inMeetingFolder(m, folder));
  const archived = all.filter((m) => m.archived && inMeetingFolder(m, folder));
  const groups: [string, MeetingListItem[]][] = [];
  for (const m of items) {
    const g = dayLabel(m.started_at);
    if (!groups.length || groups[groups.length - 1][0] !== g) groups.push([g, []]);
    groups[groups.length - 1][1].push(m);
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDrop(false);
    const f = [...e.dataTransfer.files].find((x) => x.type.startsWith("audio/") || x.type.startsWith("video/") || AUDIO.test(x.name));
    if (f) void upload(f);
  };

  return (
    <div onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDrop(true); } }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDrop(false); }} onDrop={onDrop}
      className="relative grid gap-3 lg:h-[calc(100vh-64px)] lg:grid-cols-[272px_minmax(0,1fr)]">
      <TopBar title="Meetings" meta={`${items.length}${list && list.status.queued > 0 ? ` · ${list.status.queued} waiting` : ""}`}
        tip={`Everything is transcribed and summarised on this ${PC}. Drop an audio file on this page to transcribe it.`}
        tabs={<Tabs label="Meetings view" value={tab} onChange={setTab}
          tabs={[{ value: "list", label: "List", icon: <LayoutList size={16} aria-hidden /> }, { value: "graph", label: "Graph", icon: <Waypoints size={16} aria-hidden /> }]} />}
        primary={!pcRec.active && <Button variant="primary" onClick={() => setRec(true)}><Plus size={16} aria-hidden /> New recording</Button>}>
        <input ref={input} type="file" accept="audio/*,video/*,.m4a,.mp3,.wav,.ogg,.flac,.webm" className="hidden" aria-label="Audio file to transcribe"
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void upload(f); }} />
        <IconButton disabled={!!importing} onClick={() => input.current?.click()} title="Import a recording (or drop a file on this page)" label="Import a recording">
          {importing ? <Loader2 size={18} className="animate-spin" aria-hidden /> : <Upload size={18} aria-hidden />}</IconButton>
      </TopBar>
      {drop && <div className="pointer-events-none absolute inset-0 z-40 flex items-center justify-center rounded-panel border border-dashed border-accent bg-paper/85 text-lg font-semibold">
        Drop the recording to transcribe it</div>}

      {/* two panels: the meetings (making, finding, the list) and the one open; each scrolls on its own */}
      <aside aria-label="Meetings" className="flex min-h-0 min-w-0 flex-col gap-2 rounded-panel bg-surface p-2 shadow-card max-lg:max-h-[70vh]">
        <MeetingFolderPicker folder={folder} folders={folders} meetings={active} onFile={() => setFiling(true)} />
        <FindBox key={folder} folder={folder} where={where} onOpen={open} onAsk={ask} />
        <nav aria-label="All meetings" className="scroll-soft -mx-2 min-h-[9rem] min-w-0 flex-1 overflow-y-auto overflow-x-hidden overscroll-contain px-2">
          {items.length === 0 ? <Empty>{folder
            ? "No meetings in here yet. Use the folder button above to move some in." : "No meetings yet. Press New recording, or drop an audio file here."}</Empty> : groups.map(([g, ms]) => (
            <div key={g} className="mb-2">
              <p className="panel-title px-2 pb-1 pt-2">{g}</p>
              <ul>{ms.map((m) => <li key={m.id}><MeetingRow m={m} selected={sel === m.id} onPick={() => open(m.id)} /></li>)}</ul>
            </div>))}
          {archived.length > 0 && (
            <details className="mt-2 border-t border-line pt-2">
              <summary className="cursor-pointer px-2.5 text-xs font-semibold text-muted">Archived ({archived.length})</summary>
              <ul className="mt-1 space-y-0.5">{archived.map((m) => <li key={m.id}><MeetingRow m={m} selected={sel === m.id} onPick={() => open(m.id)} /></li>)}</ul>
            </details>)}
        </nav>
        <div className="flex items-center justify-between border-t border-line pt-2 text-xs text-muted">
          <span>{list && list.status.queued > 0 ? `${list.status.queued} waiting to be transcribed` : `${items.length} meeting${items.length === 1 ? "" : "s"}`}</span>
          <button className="underline" onClick={() => setVoicesOpen(true)}>Voices Pipsphere knows ({voices.length})</button>
        </div>
      </aside>

      <div className="scroll-soft min-h-0 min-w-0 lg:overflow-y-auto lg:overscroll-contain lg:pr-1">
        <RecordingStrip onOpen={(id) => { load(); open(id); }} />
        {tab === "graph" ? (
          <div role="tabpanel" id="meetings-panel-graph" aria-label="Graph">
            <MeetingGraphView selected={node} onSelect={pickNode} onOpenMeeting={(mid) => open(mid)} />
          </div>
        ) : (
          <div role="tabpanel" id="meetings-panel-list" aria-label="List">
            {sel ? <MeetingReview key={sel} id={sel} jumpTo={jump} onDeleted={() => { pick(null); load(); }}
              onOpenMeeting={(x) => { pick(x); load(); }}
              onShowInGraph={() => { setNode(`meeting:${sel}`); setTab("graph"); }} />
              : <div className="flex h-[60vh] flex-col items-center justify-center gap-2 rounded-panel bg-surface text-center shadow-card">
                <p className="text-lg font-semibold">Record your first meeting</p>
                <p className="max-w-md text-sm text-muted">Press New recording: this {PC}'s microphone (and the sound of a call), or a phone{pip.known && ", or your PIP board"}. Speak English: it's the only language for now.
                  It's transcribed and summarised on this {PC}. Nothing leaves it.</p>
              </div>}
          </div>
        )}
      </div>

      <NewRecordingDialog open={rec} onOpenChange={setRec} onStarted={(id) => void file(id)}
        into={folder !== NO_FOLDER ? where : ""} />
      <FileMeetingsDialog open={filing} onOpenChange={setFiling} meetings={active} folders={folders} folder={folder} onDone={load} />
      <Dialog open={voicesOpen} onOpenChange={setVoicesOpen} title="Voices Pipsphere knows"
        description="Name a speaker in a meeting and Pipsphere recognises that voice next time. Forget one to stop that.">
        {voices.length === 0 ? <p className="text-sm text-muted">None yet.</p> : (
          <ul className="space-y-1">{voices.map((v) => (
            <li key={v.id} className="flex items-center justify-between gap-2 text-sm"><span className="truncate">{v.name}</span>
              <Button size="sm" variant="ghost" aria-label={`Forget ${v.name}'s voice`} onClick={async () => { await run(() => api.forgetVoice(v.id)); load(); }}>
                <Trash2 size={15} aria-hidden /> Forget</Button></li>))}</ul>)}
      </Dialog>
    </div>
  );
}
