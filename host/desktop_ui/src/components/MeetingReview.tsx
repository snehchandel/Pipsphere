import { Archive, ArchiveRestore, Bot, Check, ClipboardCopy, Cpu, Download, FolderOpen, LayoutTemplate, Loader2, Merge, MoreHorizontal,
  Pencil, Play, RefreshCw, Scissors, Search, Sparkles, Trash2, UserPlus, Users, Waypoints } from "lucide-react";
import type { CSSProperties } from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Folder, MadeItem, MeetingDetail, MeetingListItem, Segment, Speaker, SpeechModelOption, SummaryTemplate } from "../api/types";
import { actionsText, copyText, summaryText, transcriptText } from "../lib/copy";
import { canDeleteAction, deleteAction, isDeleting } from "../lib/actionDelete";
import { usePendingDeletes } from "../lib/toast";
import { cleanPoint, clock, speakerColor, when } from "../lib/meetingFormat";
import { cn } from "../lib/utils";
import { ActionItems } from "./ActionItems";
import { MadeNotice } from "./MadeNotice";
import { SummaryHandoff } from "./SummaryHandoff";
import { FolderSelect } from "./TaskPanel";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Menu } from "./ui/menu";
import { KindIcon } from "./ui/pill";
import { Badge, Empty, Input, Label, Select, Textarea } from "./ui/primitives";
import { Checkbox } from "./ui/controls";
import { AudioPlayer, RowAction } from "./ui/listrow";
import { PC } from "../lib/platform";

/* One meeting, laid out like a document editor: the transcript on the left (its own toolbar, the recording, and a box
   for context the AI should know), the summary on the right as a page (toolbar: Generate note, AI model, Template,
   Copy, Export). The divider can be dragged. Keyboard: Space play/pause, J / L back / ahead 5 s, / search the
   transcript, N / Shift+N next / previous match. */

const SOURCE: Record<string, string> = { DEVICE: "recorded on PIP", IMPORT: "imported", PC: `recorded on this ${PC}`,
  PHONE: "recorded on a phone", APP: "recorded by an app" };
const RATIO_KEY = "pip.review.ratio";
type Engine = "local" | "kimi" | "other";
const ENGINES: Record<Engine, string> = { local: `On this ${PC}`, kimi: "Kimi", other: "Another AI" };

export function StatusBadge({ m }: { m: { status: string; progress: number; trimming?: boolean } }) {
  if (m.trimming) return <Badge tone="accent"><Loader2 size={13} className="animate-spin" aria-hidden />Trimming</Badge>;
  if (m.status === "RECORDING") return <Badge tone="accent"><span className="h-2 w-2 animate-pulse rounded-full bg-danger" />Recording</Badge>;
  if (m.status === "TRANSCRIBING") return <Badge tone="accent"><Loader2 size={13} className="animate-spin" aria-hidden />Transcribing {Math.round(m.progress * 100)}%</Badge>;
  if (m.status === "QUEUED") return <Badge>Waiting to transcribe</Badge>;
  if (m.status === "FAILED") return <Badge className="border-danger-line bg-danger-soft text-danger">Failed</Badge>;
  return <Badge tone="ok">Ready</Badge>;
}

function ToolButton({ children, ...p }: React.ComponentProps<typeof Button>) {
  return <Button size="sm" variant="outline" {...p}>{children}</Button>;
}

function SpeakerRow({ m, sp, others, reload }: { m: MeetingDetail; sp: Speaker; others: Speaker[]; reload: () => void }) {
  const { run } = useLive();
  const [name, setName] = useState(sp.name);
  const [remember, setRemember] = useState(true);
  const dirty = name.trim() && name.trim() !== sp.name;
  const save = async () => {
    if (!dirty) return;
    await run(() => api.renameSpeaker(m.id, sp.key, name.trim(), remember));
    reload();
  };
  return (
    <li className="rounded-row bg-paper-2 p-2">
      <div className="flex items-center gap-2">
        <span className="h-3 w-3 shrink-0 rounded-full" style={{ background: speakerColor(sp.key) }} aria-hidden />
        <Input aria-label={`Name for ${sp.name}`} value={name} className="h-8" onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void save(); }} />
        <Button size="sm" variant={dirty ? "secondary" : "outline"} disabled={!dirty} onClick={() => void save()}>Save</Button>
      </div>
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 pl-5 text-xs text-muted">
        <span className="tabular">{sp.segments} lines · {clock(sp.talk_s)}</span>
        {sp.auto && <Badge tone="ok" title="Named from a voice Pipsphere remembers">recognised</Badge>}
        {dirty && <label className="flex items-center gap-1"><Checkbox label="Remember this voice" checked={remember}
          onChange={(checked: boolean) => setRemember(checked)} /> Remember this voice</label>}
        {others.length > 0 && (
          <Select aria-label={`Merge ${sp.name} into another speaker`} className="ml-auto h-7 w-auto py-0 text-xs" value=""
            onChange={async (e) => {
              if (!e.target.value) return;
              await run(() => api.mergeSpeaker(m.id, sp.key, e.target.value));
              reload();
            }}>
            <option value="">Same person as…</option>
            {others.map((o) => <option key={o.key} value={o.key}>{o.name}</option>)}
          </Select>
        )}
      </div>
    </li>
  );
}

function SegmentRow({ m, seg, speakers, playing, hit, onSeek, reload }: {
  m: MeetingDetail; seg: Segment; speakers: Speaker[]; playing: boolean; hit: boolean; onSeek: (t: number) => void; reload: () => void;
}) {
  const { run } = useLive();
  const [edit, setEdit] = useState(false);
  const [text, setText] = useState(seg.text);
  const save = async () => {
    setEdit(false);
    if (text.trim() && text.trim() !== seg.text) {
      await run(() => api.patchSegment(m.id, seg.id, { text: text.trim() }));
      reload();
    }
  };
  return (
    <li className={cn("group/row relative grid grid-cols-[44px_128px_minmax(0,1fr)] items-start gap-x-2 rounded-row px-2 py-1 [content-visibility:auto] [contain-intrinsic-size:auto_32px]",
      playing ? "bg-accent-soft" : hit ? "bg-highlight" : "hover:bg-paper-2")} data-testid="segment">
      {playing && <span aria-hidden className="absolute inset-y-1 left-0 w-0.5 rounded-full bg-accent" />}
      <button className="tabular h-6 cursor-pointer text-left font-mono text-2xs text-muted hover:text-ink" onClick={() => onSeek(seg.start_s)}
        aria-label={`Play from ${clock(seg.start_s)}`}>{clock(seg.start_s)}</button>
      <span className="flex min-w-0 items-center gap-1.5">
        {/* the speaker's colour is data (one per voice), so the dot carries it; the picker stays the app's own */}
        <span aria-hidden className="h-2 w-2 shrink-0 rounded-full" style={{ background: speakerColor(seg.speaker_key) }} />
        <Select aria-label="Speaker of this line" value={seg.speaker_key} size="sm"
          className="h-6 min-w-0 border-transparent bg-transparent px-1 text-xs font-semibold hover:border-line" onChange={async (e) => {
            await run(() => api.patchSegment(m.id, seg.id, { speaker_key: e.target.value }));
            reload();
          }}>
          {speakers.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
        </Select>
      </span>
      <div className="min-w-0">
        {edit ? (
          <Textarea autoFocus value={text} className="min-h-16" onChange={(e) => setText(e.target.value)} onBlur={() => void save()}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void save(); } if (e.key === "Escape") { setText(seg.text); setEdit(false); } }} />
        ) : (
          <p className="flex gap-1 text-sm leading-6">
            <span className="flex-1">{seg.text}</span>
            <button className="row-actions grid h-6 w-6 shrink-0 cursor-pointer place-items-center rounded-control text-muted hover:bg-surface hover:text-ink"
              aria-label="Edit this line" title="Edit this line" onClick={() => setEdit(true)}><Pencil size={15} aria-hidden /></button>
          </p>
        )}
      </div>
    </li>
  );
}

function RetranscribeDialog({ m, open, onOpenChange, onDone }: { m: MeetingDetail; open: boolean; onOpenChange: (o: boolean) => void; onDone: () => void }) {
  const { run } = useLive();
  const [models, setModels] = useState<SpeechModelOption[]>([]);
  const [model, setModel] = useState("");
  const [people, setPeople] = useState("auto");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!open) return;
    void api.speechModels().then((r) => { setModels(r.models); setModel((x) => x || r.models[0]?.id || ""); }).catch(() => undefined);
  }, [open]);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Transcribe again"
      description="For a better transcript (a bigger model) or another language. Names you gave carry over; the summary is made again and what you did with its action items is kept.">
      <div className="space-y-3">
        <div><Label htmlFor="rt-model">Speech model</Label>
          <Select id="rt-model" value={model} onChange={(e) => setModel(e.target.value)}>
            {models.map((x) => <option key={x.id} value={x.id}>{x.name} · {x.languages}</option>)}
          </Select>
          {m.speech_model && <p className="mt-1 text-xs text-muted">This transcript was made with {m.speech_model}.</p>}</div>
        <div><Label htmlFor="rt-people">People in the meeting</Label>
          <Select id="rt-people" value={people} onChange={(e) => setPeople(e.target.value)} className="w-32">
            <option value="auto">Count them</option>
            {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n}</option>)}
          </Select></div>
        <div className="flex justify-end gap-2">
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" disabled={busy || !model} onClick={async () => {
            setBusy(true);
            await run(() => api.retranscribe(m.id, model, people === "auto" ? null : Number(people)));
            setBusy(false);
            onOpenChange(false);
            onDone();
          }}>{busy && <Loader2 size={16} className="animate-spin" aria-hidden />} Transcribe again</Button>
        </div>
      </div>
    </Dialog>
  );
}

const toHms = (sec: number) => { const s = Math.max(0, Math.floor(sec)); return [String(Math.floor(s / 3600)), String(Math.floor(s / 60) % 60), String(s % 60)]; };
const fromHms = (v: string[]) => (Number(v[0]) || 0) * 3600 + (Number(v[1]) || 0) * 60 + (Number(v[2]) || 0);

function TimeFields({ label, value, onChange, at, onListen }: {
  label: string; value: string[]; onChange: (v: string[]) => void; at: number; onListen: () => void;
}) {
  const field = (i: number, unit: string, max: number) => (
    <label className="flex items-center gap-1 text-sm text-muted">
      <Input aria-label={`${label} ${unit}`} type="number" min={0} max={max} value={value[i]} className="h-9 w-16 text-center tabular"
        onChange={(e) => onChange(value.map((x, j) => (j === i ? e.target.value : x)))} />{unit[0]}
    </label>);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="w-40 text-sm font-semibold">{label}</span>
      {field(0, "hours", 23)}{field(1, "minutes", 59)}{field(2, "seconds", 59)}
      <Button size="sm" variant="ghost" disabled={at <= 0} title="Where the player is now" onClick={() => onChange(toHms(at))}>
        Player position{at > 0 && ` (${clock(at)})`}</Button>
      <Button size="sm" variant="ghost" onClick={onListen}><Play size={15} aria-hidden /> Listen</Button>
    </div>);
}

/** The recording started before the meeting or ran on after it: keep only the part between two times the user picks.
    The strip shows where people spoke (gaps stand out), the kept part in colour; a click on it moves the nearer edge. */
/** Join parts of one meeting (the recording stopped and was started again). Lists the other recordings nearest in
 * time; a part that starts within 10 minutes of this one ending (or ends within 10 minutes of it starting) is ticked,
 * since a restart is quick and a meeting before or after is usually another meeting. The earliest part is kept. */
function MergeDialog({ m, onOpenChange, onDone }: {
  m: MeetingDetail; onOpenChange: (o: boolean) => void; onDone: (kept: string) => void;
}) {
  const { run } = useLive();
  const [all, setAll] = useState<MeetingListItem[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const t = (iso: string | null) => (iso ? new Date(iso).getTime() : 0);
  // seconds between this recording and x: positive = a gap, negative = they overlap
  const gapTo = (x: { started_at: string; ended_at: string | null }) =>
    x.started_at > m.started_at ? (t(x.started_at) - t(m.ended_at ?? m.started_at)) / 1000 : (t(m.started_at) - t(x.ended_at ?? x.started_at)) / 1000;
  useEffect(() => {
    let live = true;
    void run(() => api.meetings()).then((r) => {
      if (!live || !r) return;
      const near = r.meetings.filter((x) => x.id !== m.id && x.status === "READY")
        .sort((a, b) => Math.abs(gapTo(a)) - Math.abs(gapTo(b))).slice(0, 8);
      setAll(near);
      setPicked(new Set(near.filter((x) => gapTo(x) >= 0 && gapTo(x) <= 10 * 60).map((x) => x.id)));
    });
    return () => { live = false; };
  }, [m.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const chosen = (all ?? []).filter((x) => picked.has(x.id));
  const parts = [m, ...chosen].sort((a, b) => a.started_at.localeCompare(b.started_at));
  const total = parts.reduce((n, x) => n + x.duration_s, 0);
  const gapText = (x: MeetingListItem) => {
    const g = gapTo(x);
    const later = x.started_at > m.started_at;
    if (g < 0) return "overlaps this one";
    if (g < 1) return later ? "starts as this one ends" : "ends as this one starts";
    return later ? `starts ${clock(g)} after this one ends` : `ended ${clock(g)} before this one started`;
  };
  return (
    <Dialog open onOpenChange={onOpenChange} title="Merge with another recording"
      description="Recording stopped partway through and was started again? Join the parts into one meeting. The recordings are put end to end in time order, speakers are found again across the whole meeting, and the meeting's notes say when the recording stopped and how long was not recorded. The other parts are removed; a note made from a part is cleared, so make it again.">
      <div className="space-y-3">
        {all === null ? <p className="text-sm text-muted"><Loader2 size={15} className="mr-1 inline animate-spin" aria-hidden />Loading recordings…</p>
          : all.length === 0 ? <Empty>No other recordings to merge with.</Empty> : (
            <ul className="max-h-72 space-y-1 overflow-y-auto">
              {all.map((x) => (
                <li key={x.id} className="rounded-lg bg-paper-2 px-3 py-2">
                  <Checkbox checked={picked.has(x.id)} onChange={(on) => setPicked((s) => { const n = new Set(s); if (on) n.add(x.id); else n.delete(x.id); return n; })}>
                    <span className="min-w-0"><span className="block truncate font-medium text-ink">{x.title}</span>
                      <span className="block text-xs text-muted tabular">{when(x)} · {clock(x.duration_s)} · {gapText(x)}</span></span>
                  </Checkbox>
                </li>))}
            </ul>)}
        {chosen.length > 0 && <p className="text-sm" role="status">
          {parts.length} parts, <b className="tabular">{clock(total)}</b> recorded. Kept as <b>{parts[0].title}</b>.</p>}
        <div className="flex justify-end gap-2">
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" disabled={busy || chosen.length === 0} onClick={async () => {
            setBusy(true);
            const r = await run(() => api.mergeMeetings([m.id, ...chosen.map((x) => x.id)]));
            setBusy(false);
            if (!r) return;
            onOpenChange(false);
            onDone(r.id);
          }}>{busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Merge size={16} aria-hidden />} Merge</Button>
        </div>
      </div>
    </Dialog>
  );
}

function TrimDialog({ m, at, seek, onOpenChange, onDone }: {
  m: MeetingDetail; at: number; seek: (t: number) => void; onOpenChange: (o: boolean) => void; onDone: () => void;
}) {
  const { run } = useLive();
  const [from, setFrom] = useState(() => toHms(0)); // mounted on open
  const [to, setTo] = useState(() => toHms(m.duration_s));
  const [busy, setBusy] = useState(false);
  const total = m.duration_s;
  const start = fromHms(from);
  const end = Math.min(fromHms(to), total);
  const endOpen = fromHms(to) >= Math.floor(total); // the end field shows the recording's end: nothing cut there
  const problem = start >= total ? `The start must be before ${clock(total)}.` : fromHms(to) > Math.ceil(total) ? `The recording is only ${clock(total)} long.`
    : end - start < 5 ? "Keep at least 5 seconds: the start must come before the end." : start < 1 && endOpen ? "Nothing to trim yet: pick a later start or an earlier end." : "";
  const keptLines = m.segments.filter((x) => x.end_s > start && x.start_s < (endOpen ? Infinity : end));
  const before = m.segments.filter((x) => x.end_s <= start).length;
  const after = endOpen ? 0 : m.segments.filter((x) => x.start_s >= end).length;
  const lines = (n: number) => `${n} ${n === 1 ? "line" : "lines"}`;
  const pct = (t: number) => `${(Math.min(total, Math.max(0, t)) / Math.max(total, 1)) * 100}%`;
  const strip = (e: React.MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const t = ((e.clientX - r.left) / r.width) * total;
    if (Math.abs(t - start) <= Math.abs(t - end)) setFrom(toHms(t)); else setTo(toHms(t));
  };
  return (
    <Dialog open onOpenChange={onOpenChange} title="Trim the recording"
      description="Recording started before the meeting, or ran on after it? Keep only the part in between. The lines outside are removed, the rest keep their speakers and names, and the note is written again. The trimmed audio is kept, so you can undo this.">
      <div className="space-y-3">
        <TimeFields label="The meeting started at" value={from} onChange={setFrom} at={at} onListen={() => seek(start)} />
        <TimeFields label="The meeting ended at" value={to} onChange={setTo} at={at} onListen={() => seek(Math.max(0, end - 8))} />
        <div role="presentation" title="Where people spoke. Click to move the nearer edge." onClick={strip}
          className="relative h-9 cursor-pointer overflow-hidden rounded-lg border border-line bg-paper-2">
          {m.segments.map((x) => <span key={x.id} className="absolute top-2 h-5 rounded-inner"
            style={{ left: pct(x.start_s), width: `max(1px, calc(${pct(x.end_s)} - ${pct(x.start_s)}))`, background: speakerColor(x.speaker_key) }} />)}
          <span className="absolute inset-y-0 left-0 bg-paper/80" style={{ width: pct(start) }} />
          <span className="absolute inset-y-0 right-0 bg-paper/80" style={{ left: pct(end) }} />
          <span className="absolute inset-y-0 w-0.5 bg-ink" style={{ left: pct(start) }} aria-hidden />
          <span className="absolute inset-y-0 w-0.5 bg-ink" style={{ left: `calc(${pct(end)} - 2px)` }} aria-hidden />
        </div>
        <div className="flex justify-between text-xs text-muted tabular"><span>0:00</span><span>{clock(total)}</span></div>
        <p className="text-sm tabular" role="status">{problem ? <span className="text-danger">{problem}</span> : <>
          Keeps <b>{clock(start)}–{clock(end)}</b> ({clock(end - start)} of {clock(total)})
          {start >= 1 && <>; takes off the first <b>{clock(start)}</b>{m.segments.length > 0 && ` (${lines(before)})`}</>}
          {!endOpen && <>; takes off the last <b>{clock(total - end)}</b>{m.segments.length > 0 && ` (${lines(after)})`}</>}.</>}</p>
        {!problem && keptLines.length > 0 && <div className="grid gap-2 sm:grid-cols-2">
          {[["First line kept", keptLines[0]], ["Last line kept", keptLines[keptLines.length - 1]]].map(([k, x]) => typeof x === "object" && (
            <p key={String(k)} className="rounded-lg bg-paper-2 px-3 py-2 text-sm"><span className="text-xs text-muted">{String(k)} · [{clock(x.start_s)}]</span><br />
              <span className="line-clamp-2">{x.text}</span></p>))}
        </div>}
        <div className="flex justify-end gap-2">
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="primary" disabled={busy || !!problem} onClick={async () => {
            setBusy(true);
            await run(() => api.trimMeeting(m.id, start, endOpen ? null : end));
            setBusy(false);
            onOpenChange(false);
            onDone();
          }}>{busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Scissors size={16} aria-hidden />} Trim</Button>
        </div>
      </div>
    </Dialog>
  );
}

function SpeakersDialog({ m, open, onOpenChange, reload }: { m: MeetingDetail; open: boolean; onOpenChange: (o: boolean) => void; reload: () => void }) {
  const { run } = useLive();
  const [count, setCount] = useState("auto");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Speakers"
      description="Name a speaker once and Pipsphere recognises that voice in later meetings. Wrong line? Change its speaker in the transcript.">
      <ul className="max-h-[50vh] space-y-2 overflow-y-auto">{m.speakers.map((sp) => <SpeakerRow key={`${sp.key}:${sp.name}`} m={m} sp={sp} reload={reload}
        others={m.speakers.filter((o) => o.key !== sp.key)} />)}</ul>
      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
        <Button size="sm" variant="ghost" onClick={async () => { await run(() => api.addSpeaker(m.id)); reload(); }}><UserPlus size={16} aria-hidden /> Add a speaker</Button>
        <Label htmlFor="spk-count" className="mb-0 ml-auto normal-case">People</Label>
        <Select id="spk-count" value={count} onChange={(e) => setCount(e.target.value)} className="h-8 w-24 py-0">
          <option value="auto">Auto</option>{[1, 2, 3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n}</option>)}
        </Select>
        <Button size="sm" disabled={busy} title="Re-run speaker detection (keeps the words)" onClick={async () => {
          setBusy(true);
          await run(() => api.rediarize(m.id, count === "auto" ? null : Number(count)));
          setBusy(false);
          reload();
        }}>{busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <RefreshCw size={16} aria-hidden />} Detect again</Button>
      </div>
    </Dialog>
  );
}

function stamp(raw: string, seek: (t: number) => void) {
  const k = cleanPoint(raw);
  const at = k.match(/^\[?(\d{1,2}:\d{2}(?::\d{2})?)\]?/);
  if (!at) return <span>{k}</span>;
  const p = at[1].split(":").map(Number);
  const sec = p.length === 3 ? p[0] * 3600 + p[1] * 60 + p[2] : p[0] * 60 + p[1];
  return <><button className="tabular mr-1.5 text-xs text-muted hover:text-ink" onClick={() => seek(sec)}>[{at[1]}]</button>
    <span>{k.slice(at[0].length).replace(/^[\s:\-–]+/, "")}</span></>;
}

function H({ children }: { children: string }) {
  return <h3 className="mb-1.5 mt-5 text-base font-bold">{children}</h3>;
}

/** The summary as a page: Summary, sections of the chosen format (or key points), decisions, action items. */
function SummaryDoc({ m, seek, reload }: { m: MeetingDetail; seek: (t: number) => void; reload: () => void }) {
  const s = m.summary;
  const [triage, setTriage] = useState(false);
  const deleting = usePendingDeletes();
  // what the last click made: kept here, because the action list rebuilds itself when the items' status changes
  const [made, setMade] = useState<MadeItem[]>([]);
  const closeMade = useCallback(() => setMade([]), []);
  if (!s) return null;
  const hasActions = s.action_items.some((a) => !isDeleting(deleting, m.id, a));
  const toSec = (at?: string | null) => { const x = at?.match(/^(?:(\d+):)?(\d{1,2}):(\d{2})$/); return x ? Number(x[1] ?? 0) * 3600 + Number(x[2]) * 60 + Number(x[3]) : null; };
  return (
    <article className="text-sm leading-relaxed">
      <p><b>Summary</b> {s.summary}</p>
      {s.outcome && <p className="mt-2 rounded-lg bg-paper-2 px-3 py-2 text-sm"><b>Outcome:</b> {s.outcome}</p>}
      {s.sections?.length ? s.sections.map((sec) => (
        <section key={sec.title}><H>{sec.title}</H>
          {Array.isArray(sec.content) ? (sec.content.length ? <ul className="list-disc space-y-1 pl-5">{sec.content.map((x, i) => <li key={i}>{stamp(x, seek)}</li>)}</ul>
            : <p className="text-muted">Nothing for this one.</p>) : <p>{sec.content}</p>}
        </section>)) : (s.key_points?.length ?? 0) > 0 && <section><H>Key points</H>
          <ul className="list-disc space-y-1 pl-5">{s.key_points?.map((k, i) => <li key={i}>{stamp(k, seek)}</li>)}</ul></section>}
      <H>Key decisions</H>
      {s.decisions.length ? <ul className="list-disc space-y-0.5 pl-5">{s.decisions.map((d, i) => <li key={i}>{d}</li>)}</ul> : <p className="text-muted">None recorded.</p>}
      {(s.changes?.length ?? 0) > 0 && <section><H>Changes agreed</H>
        <ul className="list-disc space-y-0.5 pl-5">{s.changes!.map((c, i) => <li key={i}>
          <span className="font-semibold">{c.area}</span>: {c.said_at ? stamp(`[${c.said_at}] ${c.change}`, seek) : c.change}</li>)}</ul></section>}
      <div className="mt-5 flex items-center gap-2"><h3 className="text-base font-bold">Action items</h3>
        {hasActions && <Button size="sm" variant={triage ? "primary" : "ghost"} className="ml-auto" onClick={() => setTriage((t) => !t)}>
          {triage ? "Done planning" : "Plan these…"}</Button>}</div>
      {!hasActions ? <p className="text-muted">None.</p> : triage
        ? <div className="mt-2"><ActionItems key={JSON.stringify(s.action_items.map((a) => [a.status, a.due_date, a.due_time]))} m={m} onSeek={seek} reload={reload} onMade={setMade} />
          <MadeNotice made={made} onClose={closeMade} /></div>
        : <div className="mt-2 overflow-x-auto rounded-xl border border-line">
          <table className="w-full text-left text-sm">
            <thead className="bg-paper-2/60 text-xs text-muted"><tr>
              <th className="px-3 py-2 font-semibold">Owner</th><th className="px-3 py-2 font-semibold">Task</th>
              <th className="px-3 py-2 font-semibold">Due</th><th className="px-3 py-2 font-semibold">Said at</th>
              <th className="w-10"><span className="sr-only">Delete</span></th></tr></thead>
            <tbody>{s.action_items.map((a, i) => {
              if (isDeleting(deleting, m.id, a)) return null;
              const t = toSec(a.said_at);
              return (
                <tr key={i} className="border-t border-line align-top">
                  <td className="px-3 py-2 font-semibold">{a.owner ?? "—"}{a.mine && <Badge tone="ok" className="ml-1">you</Badge>}</td>
                  <td className="px-3 py-2">{a.task}{a.status === "task" || a.status === "reminder"
                    ? <KindIcon kind={a.status} size={16} className="ml-1.5 inline align-[-3px]" label={a.status === "task" ? "Made a task" : "Made a reminder"} />
                    : a.status && a.status !== "new" && <Badge className="ml-1">{a.status === "dismissed" ? "not for me" : a.status}</Badge>}</td>
                  <td className="px-3 py-2 text-muted">{a.due_date ?? a.due ?? "—"}</td>
                  <td className="px-3 py-2">{t !== null ? <button className="tabular text-xs text-muted hover:text-ink" onClick={() => seek(t)}>[{a.said_at}]</button> : "—"}</td>
                  <td className="py-1 pr-1">{canDeleteAction(a) && <RowAction icon={Trash2} tone="danger" label={`Delete ${a.task}`}
                    title="Not an action item: delete it (Undo for a few seconds)" onClick={() => deleteAction(m.id, i, a)} />}</td>
                </tr>);
            })}</tbody>
          </table></div>}
      {(s.topics?.length ?? 0) > 0 && <div className="mt-5 flex flex-wrap gap-1.5">{s.topics?.map((t) => <Badge key={t}>{t}</Badge>)}</div>}
      {s.template_error && <p className="mt-3 text-xs text-danger">The "{s.template_name}" format failed, so the standard one is shown: {s.template_error}</p>}
      <p className="mt-5 text-xs text-muted">Summary by {m.summary_engine?.startsWith("local/") ? `this ${PC} (${m.summary_engine.slice(6)})`
        : m.summary_engine?.startsWith("upload") ? "another AI (uploaded)" : m.summary_engine ?? "AI"}
        {m.vault_note && <> · in Obsidian: <span className="break-all">{m.vault_note}</span></>}</p>
    </article>
  );
}

export function MeetingReview({ id, onDeleted, onShowInGraph, onOpenMeeting, jumpTo }: {
  id: string; onDeleted: () => void; onShowInGraph: () => void; onOpenMeeting?: (id: string) => void;
  jumpTo?: { t: number; n: number } | null;
}) {
  const { run, meetingEvt } = useLive();
  const [data, setM] = useState<MeetingDetail | null>(null);
  const [title, setTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [query, setQuery] = useState("");
  const [matchAt, setMatchAt] = useState(0);
  const [now, setNow] = useState(0);
  const [follow, setFollow] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [engine, setEngine] = useState<Engine>("local");
  const [pane, setPane] = useState<"transcript" | "summary">("transcript");
  const [dlg, setDlg] = useState<"" | "delete" | "handoff" | "merge" | "redo" | "speakers" | "trim">("");
  const [folders, setFolders] = useState<Folder[]>([]);
  const [templates, setTemplates] = useState<SummaryTemplate[]>([]);
  const [copied, setCopied] = useState("");
  const [ratio, setRatio] = useState(() => Number(localStorage.getItem(RATIO_KEY)) || 0.42);
  const audio = useRef<HTMLAudioElement>(null);
  const list = useRef<HTMLOListElement>(null);
  const split = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const lastScroll = useRef(0);

  const reload = useCallback(() => {
    void api.meeting(id).then((d) => { setM(d); setTitle(d.title); setNotes(d.notes ?? ""); }).catch(() => setM(null));
  }, [id]);
  useEffect(() => { reload(); }, [reload]);
  const loadFolders = useCallback(() => { void api.folders().then((r) => setFolders(r.folders)).catch(() => undefined); }, []);
  useEffect(() => { loadFolders(); }, [loadFolders, data?.folder_id]);  // it may have moved into a folder made just now
  useEffect(() => { void api.templates().then((r) => setTemplates(r.templates)).catch(() => undefined); }, []);
  const liveProgress = meetingEvt.id === id && meetingEvt.status === "TRANSCRIBING" && meetingEvt.progress !== undefined;
  useEffect(() => { if (meetingEvt.id === id && !liveProgress) reload(); }, [meetingEvt, id, liveProgress, reload]);

  const names = useMemo(() => Object.fromEntries((data?.speakers ?? []).map((s) => [s.key, s.name.toLowerCase()])), [data]);
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !data) return [] as number[];
    return data.segments.map((s, i) => (s.text.toLowerCase().includes(q) || names[s.speaker_key]?.includes(q) ? i : -1)).filter((i) => i >= 0);
  }, [data, query, names]);
  const seek = useCallback((t: number) => {
    if (!audio.current) return;
    audio.current.currentTime = t;
    void audio.current.play();
  }, []);
  const scrollTo = useCallback((i: number) => { list.current?.children[i]?.scrollIntoView({ block: "center", behavior: "smooth" }); }, []);
  useEffect(() => { if (matches.length) scrollTo(matches[0]); }, [matches, scrollTo]);
  useEffect(() => {
    if (!jumpTo || !data) return;
    const i = data.segments.findIndex((s) => s.end_s > jumpTo.t);
    if (i >= 0) { scrollTo(i); if (audio.current) audio.current.currentTime = data.segments[i].start_s; }
  }, [jumpTo, data, scrollTo]);
  const playingIdx = useMemo(() => (data?.segments ?? []).findIndex((s) => now > 0 && now >= s.start_s && now < s.end_s), [data, now]);
  useEffect(() => {
    if (!follow || playingIdx < 0 || Date.now() - lastScroll.current < 4000) return;
    list.current?.children[playingIdx]?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [playingIdx, follow]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.ctrlKey || e.metaKey || e.altKey) return;
      const a = audio.current;
      if ([" ", "j", "l", "ArrowLeft", "ArrowRight", "/", "n", "N"].includes(e.key)) e.stopPropagation(); // not the app's Space/N
      if (e.key === " " && a) { e.preventDefault(); if (a.paused) void a.play(); else a.pause(); }
      else if ((e.key === "j" || e.key === "ArrowLeft") && a) a.currentTime = Math.max(0, a.currentTime - 5);
      else if ((e.key === "l" || e.key === "ArrowRight") && a) a.currentTime += 5;
      else if (e.key === "/") { e.preventDefault(); search.current?.focus(); }
      else if ((e.key === "n" || e.key === "N") && matches.length) {
        const next = (matchAt + (e.shiftKey ? matches.length - 1 : 1)) % matches.length;
        setMatchAt(next);
        scrollTo(matches[next]);
      }
    };
    window.addEventListener("keydown", key, true); // capture: runs before the app-wide shortcuts
    return () => window.removeEventListener("keydown", key, true);
  }, [matches, matchAt, scrollTo]);

  if (!data) return <div className="p-6"><Empty>Loading…</Empty></div>;
  const m: MeetingDetail = liveProgress ? { ...data, status: "TRANSCRIBING", progress: meetingEvt.progress ?? data.progress } : data;
  const act = async (k: string, fn: () => Promise<unknown>) => { setBusy(k); await run(fn); setBusy(null); reload(); };
  const ready = m.status === "READY" && !m.trimming;
  const aside = (m.trimmed?.start_s ?? 0) + (m.trimmed?.end_s ?? 0);
  const summarizing = m.summary_status === "QUEUED" || m.summary_status === "SUMMARIZING";
  const part = meetingEvt.id === id && meetingEvt.summary_parts ? { part: meetingEvt.summary_part ?? 0, parts: meetingEvt.summary_parts } : null;
  const copy = async (what: string, text: string) => { if (await copyText(text)) { setCopied(what); window.setTimeout(() => setCopied(""), 1800); } };
  const tpl = m.summary?.template ?? m.summary_template ?? "pip";
  const generate = () => {
    if (engine === "other") { setDlg("handoff"); return; }
    void act(engine, () => api.summarizeMeeting(m.id, engine));
  };
  const drag = (e: React.PointerEvent) => {
    const el = split.current;
    if (!el) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const move = (ev: PointerEvent) => { const r = el.getBoundingClientRect(); setRatio(Math.min(0.62, Math.max(0.3, (ev.clientX - r.left) / r.width))); };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      setRatio((x) => { localStorage.setItem(RATIO_KEY, String(x)); return x; });
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };
  const paneH = "h-[calc(100vh-210px)] min-h-[420px]";

  const transcriptPane = (
    <section aria-label="Transcript" className={cn("@container flex min-w-0 flex-col", paneH)}>
      <div className="flex flex-nowrap items-center gap-1.5 border-b border-line pb-2">
        <Menu label={<><ClipboardCopy size={15} aria-hidden /><span className="sr-only whitespace-nowrap @min-[34rem]:not-sr-only @min-[34rem]:whitespace-nowrap">{copied === "transcript" ? "Copied" : "Copy"}</span></>} items={[
          { label: "Transcript", hint: "With times and speaker names", disabled: !ready, onSelect: () => void copy("transcript", transcriptText(m)) }]} />
        <Menu label={<><FolderOpen size={15} aria-hidden /><span className="sr-only whitespace-nowrap @min-[34rem]:not-sr-only @min-[34rem]:whitespace-nowrap">Recording</span></>} items={[
          { label: "Show in folder", hint: "Open the folder with the audio file", onSelect: () => void run(() => api.openFolder(m.id)) },
          { label: "Download audio (WAV)", href: api.meetingAudioUrl(m.id, true), download: true },
          { label: "Transcribe again…", hint: "Another speech model or language", disabled: !["READY", "FAILED"].includes(m.status), onSelect: () => setDlg("redo") },
          { label: <span className="flex items-center gap-1.5"><Scissors size={15} /> Trim the recording…</span>, hint: "Set where the meeting started and ended",
            disabled: !["READY", "FAILED"].includes(m.status) || m.trimming, onSelect: () => setDlg("trim") },
          ...(aside > 0 ? [{ label: `Undo the trim (${clock(aside)} set aside)`, hint: "Puts it back and transcribes the whole recording again",
            disabled: !["READY", "FAILED"].includes(m.status) || m.trimming, onSelect: () => void act("untrim", () => api.untrimMeeting(m.id)) }] : []),
          { label: <span className="flex items-center gap-1.5"><Merge size={15} /> Merge with another recording…</span>,
            hint: "The recording stopped and was started again: join the parts into one meeting", disabled: !ready, onSelect: () => setDlg("merge") }]} />
        <ToolButton onClick={() => setDlg("speakers")} disabled={!ready}><Users size={15} aria-hidden /><span className="sr-only whitespace-nowrap @min-[34rem]:not-sr-only @min-[34rem]:whitespace-nowrap">Speakers</span><span className="tabular">{m.speakers.length}</span></ToolButton>
        <div className="relative ml-auto w-44 min-w-24 shrink">
          <Search size={15} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
          <Input ref={search} aria-label="Search the transcript" placeholder="Search  ( / )" value={query} className="h-8 pl-7 text-xs"
            onChange={(e) => { setQuery(e.target.value); setMatchAt(0); }}
            onKeyDown={(e) => { if (e.key === "Enter" && matches.length) { const n = (matchAt + (e.shiftKey ? matches.length - 1 : 1)) % matches.length; setMatchAt(n); scrollTo(matches[n]); } }} />
        </div>
        {query.trim() && <span className="tabular text-xs text-muted" role="status">{matches.length ? `${matchAt + 1}/${matches.length}` : "0"}</span>}
      </div>
      {m.status !== "RECORDING" && (
        <div className="flex items-center gap-2 border-b border-line py-2">
          <AudioPlayer audioRef={audio} className="min-w-0 flex-1" src={api.meetingAudioUrl(m.id, false, `${m.duration_s}:${aside}`)}
            onTime={setNow} label="Meeting recording" />
          <label className="flex items-center gap-1 text-xs text-muted" title="Scroll the transcript with the audio">
            <Checkbox label="Follow along" checked={follow} onChange={(checked: boolean) => setFollow(checked)} /> Follow</label>
        </div>)}
      {!ready ? <div className="flex-1 p-4 text-sm text-muted">{m.trimming ? "Trimming the recording… (a note being written steps aside first)"
        : m.status === "TRANSCRIBING" ? "Transcribing… the transcript appears here when it's done."
        : m.status === "RECORDING" ? "Recording… the transcript appears here after the meeting." : m.status === "FAILED" ? m.error : "Waiting to transcribe…"}</div>
        : m.segments.length === 0 ? <div className="flex-1 p-4"><Empty>No speech was found in this recording.</Empty></div> : (
          <ol ref={list} onWheel={() => { lastScroll.current = Date.now(); }} onTouchMove={() => { lastScroll.current = Date.now(); }}
            className="min-h-0 flex-1 space-y-0.5 overflow-y-auto py-2 pr-1">
            {m.segments.map((s, i) => <SegmentRow key={`${s.id}:${s.text}`} m={m} seg={s} speakers={m.speakers} reload={reload} onSeek={seek}
              playing={i === playingIdx} hit={matches[matchAt] === i} />)}
          </ol>)}
      <div className="border-t border-line pt-2">
        <Textarea aria-label="Context for the AI summary" value={notes} className="min-h-16 resize-none text-sm"
          placeholder="Add context for the AI summary: who was there, what the meeting was for… (also kept as your notes)"
          onChange={(e) => setNotes(e.target.value)}
          onBlur={() => { if (notes !== (m.notes ?? "")) void act("notes", () => api.patchMeeting(m.id, { notes })); }} />
      </div>
    </section>
  );

  const summaryPane = (
    <section aria-label="Summary" className={cn("@container flex min-w-0 flex-col", paneH)}>
      <div className="flex flex-nowrap items-center gap-1.5 border-b border-line pb-2">
        <Button size="sm" variant="secondary" disabled={!ready || busy !== null || summarizing} onClick={generate}>
          {busy === "local" || busy === "kimi" ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <Sparkles size={15} aria-hidden />}
          {m.summary ? "Generate again" : "Generate note"}</Button>
        <Menu label={<>{engine === "local" ? <Cpu size={15} aria-hidden /> : <Bot size={15} aria-hidden />}<span className="sr-only whitespace-nowrap @min-[30rem]:not-sr-only @min-[30rem]:whitespace-nowrap">{ENGINES[engine]}</span></>} items={[
          { label: <span className="flex items-center gap-1.5">{engine === "local" && <Check size={14} />}On this {PC}</span>, hint: "Free and private (default)", onSelect: () => setEngine("local") },
          { label: <span className="flex items-center gap-1.5">{engine === "kimi" && <Check size={14} />}Kimi</span>, hint: "Uses your AI budget", onSelect: () => setEngine("kimi") },
          { label: <span className="flex items-center gap-1.5">{engine === "other" && <Check size={14} />}Another AI</span>, hint: "Give it the transcript, paste its summary", onSelect: () => setEngine("other") }]} />
        <Menu label={<><LayoutTemplate size={15} aria-hidden /><span className="max-w-[9rem] truncate">{templates.find((t) => t.id === tpl)?.name ?? "Template"}</span></>} items={templates.map((t) => ({
          label: <span className="flex items-center gap-1.5">{t.id === tpl && <Check size={14} />}{t.name}</span>, hint: t.description,
          disabled: busy !== null || summarizing,
          onSelect: () => void act("format", () => m.summary ? api.setMeetingTemplate(m.id, t.id) : api.setMeetingTemplate(m.id, t.id)) }))} />
        <div className="ml-auto flex shrink-0 gap-1.5">
          <Menu align="right" label={<><ClipboardCopy size={15} aria-hidden /><span className="sr-only whitespace-nowrap @min-[40rem]:not-sr-only @min-[40rem]:whitespace-nowrap">{copied && copied !== "transcript" ? "Copied" : "Copy"}</span></>} items={[
            { label: "Summary", hint: "Everything on this page", disabled: !m.summary, onSelect: () => void copy("summary", summaryText(m)) },
            { label: "Action items", hint: "As a checklist", disabled: !m.summary?.action_items.length, onSelect: () => void copy("actions", actionsText(m)) }]} />
          <Menu align="right" label={<><Download size={15} aria-hidden /><span className="sr-only whitespace-nowrap @min-[40rem]:not-sr-only @min-[40rem]:whitespace-nowrap">Export</span></>} items={ready ? ([["md", "Markdown", "Obsidian-ready note"], ["txt", "Text", "Summary + transcript"],
            ["srt", "Subtitles (SRT)", "For a video"], ["json", "JSON", "Everything, for other programs"]] as const).map(([f, label, hint]) => ({ label, hint, href: api.meetingExportUrl(m.id, f), download: true })) : []} />
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-1 py-4">
        {summarizing && <p role="status" className="mb-3 flex items-center gap-2 text-sm text-muted"><Loader2 size={16} className="animate-spin" aria-hidden />
          {m.summary_status === "QUEUED" ? "Waiting its turn (transcriptions and voice commands go first)…"
            : part ? `Writing the note on this ${PC} — step ${Math.min(part.part + 1, part.parts)} of ${part.parts}…` : "Writing the note…"}</p>}
        {busy === "kimi" && <p role="status" className="mb-3 text-sm text-muted">Asking Kimi…</p>}
        {m.summary_status === "FAILED" && m.summary_error && <p className="mb-3 text-sm text-danger">The note couldn't be made: {m.summary_error}</p>}
        {m.summary ? <SummaryDoc m={m} seek={seek} reload={reload} /> : !summarizing && <Empty>{ready
          ? `No note yet. Press Generate note - it's written on this ${PC} (pick another AI in the menu next to it).`
          : "Once the transcript is ready, press Generate note to write the summary."}</Empty>}
      </div>
    </section>
  );

  return (
    <div className="min-w-0">
      <div className="mb-3 flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <Input aria-label="Meeting title" value={title} className="doc-title h-auto border-transparent bg-transparent px-1 py-0.5 hover:border-line"
            onChange={(e) => setTitle(e.target.value)}
            onBlur={() => { if (title.trim() && title !== m.title) void act("title", () => api.patchMeeting(m.id, { title: title.trim() })); }} />
          <p className="px-1 text-sm text-muted">{when(m)} · <span className="tabular">{clock(m.duration_s)}</span>{aside > 0 && <> (trimmed; {clock(aside)} set aside)</>} · {SOURCE[m.source] ?? m.source}
            {m.gaps_s > 0 && ` · ${Math.round(m.gaps_s)} s lost to link drops`}</p>
        </div>
        <div className="w-40 shrink-0" title="The folder this meeting is in">
          <FolderSelect id="mr-folder" label="Folder" value={m.folder_id ?? ""} folders={folders}
            onChange={(v) => void act("folder", async () => { await api.moveMeetings([m.id], v || null); loadFolders(); })} /></div>
        {m.archived ? <Badge>Archived</Badge> : null}
        <StatusBadge m={m} />
        <Menu align="right" label={<><MoreHorizontal size={16} aria-hidden /><span className="sr-only">More</span></>} items={[
          { label: <span className="flex items-center gap-1.5"><Waypoints size={15} /> Show in graph</span>, onSelect: onShowInGraph },
          { label: <span className="flex items-center gap-1.5">{m.archived ? <ArchiveRestore size={15} /> : <Archive size={15} />} {m.archived ? "Restore" : "Archive"}</span>,
            hint: m.archived ? "Back into search and the calendar" : "Keep it, but out of search and the calendar", disabled: m.status === "RECORDING",
            onSelect: () => void act("archive", () => api.archiveMeeting(m.id, !m.archived)) },
          { label: <span className="flex items-center gap-1.5 text-danger"><Trash2 size={15} /> Delete</span>, disabled: m.status === "RECORDING", onSelect: () => setDlg("delete") }]} />
      </div>
      {m.status === "TRANSCRIBING" && (
        <div className="mb-3 h-1.5 overflow-hidden rounded-full bg-paper-2" role="progressbar" aria-label="Transcription progress"
          aria-valuenow={Math.round(m.progress * 100)} aria-valuemin={0} aria-valuemax={100}>
          <div className="h-full rounded-full bg-accent transition-[width] duration-700" style={{ width: `${m.progress * 100}%` }} /></div>)}
      {m.status === "FAILED" && <p className="mb-3 flex items-center gap-3 text-sm text-danger">{m.error}
        <Button size="sm" onClick={() => void act("retry", () => api.retryMeeting(m.id))}>Try again</Button></p>}

      <div className="mb-2 flex gap-1 lg:hidden" role="tablist" aria-label="Review">
        {([["transcript", "Transcript"], ["summary", "Note"]] as const).map(([k, label]) => (
          <button key={k} role="tab" type="button" aria-selected={pane === k} onClick={() => setPane(k)}
            className={cn("rounded-row px-3 py-1 text-sm font-semibold", pane === k ? "bg-accent-soft text-accent-ink" : "text-ink-2 hover:bg-paper-2")}>{label}</button>))}
      </div>
      <div ref={split} className="flex min-h-0 rounded-panel bg-surface shadow-card p-3 lg:gap-0" style={{ "--tw": `${ratio * 100}%` } as CSSProperties}>
        <div className={cn("min-w-0 flex-1 lg:block lg:w-[var(--tw)] lg:flex-none", pane === "transcript" ? "block" : "hidden")}>{transcriptPane}</div>
        <div role="separator" aria-orientation="vertical" aria-label="Resize transcript and note" tabIndex={0}
          aria-valuenow={Math.round(ratio * 100)} aria-valuemin={30} aria-valuemax={62} onPointerDown={drag}
          onKeyDown={(e) => {
            const d = e.key === "ArrowLeft" ? -0.04 : e.key === "ArrowRight" ? 0.04 : 0;
            if (d) { e.preventDefault(); const v = Math.min(0.62, Math.max(0.3, ratio + d)); setRatio(v); localStorage.setItem(RATIO_KEY, String(v)); }
          }}
          className="group mx-1 hidden w-3 shrink-0 cursor-col-resize items-center justify-center border-x border-transparent lg:flex">
          <span className="h-full w-px bg-line group-hover:bg-accent group-focus:bg-accent" />
        </div>
        <div className={cn("min-w-0 flex-1 lg:block lg:pl-2", pane === "summary" ? "block" : "hidden")}>{summaryPane}</div>
      </div>

      <SummaryHandoff meetingId={m.id} open={dlg === "handoff"} onOpenChange={(o) => setDlg(o ? "handoff" : "")} onSaved={reload} />
      <RetranscribeDialog m={m} open={dlg === "redo"} onOpenChange={(o) => setDlg(o ? "redo" : "")} onDone={reload} />
      {dlg === "merge" && <MergeDialog m={m} onOpenChange={(o) => setDlg(o ? "merge" : "")}
        onDone={(kept) => { if (kept === m.id) reload(); else if (onOpenMeeting) onOpenMeeting(kept); else onDeleted(); }} />}
      {dlg === "trim" && <TrimDialog m={m} at={now} seek={seek} onOpenChange={(o) => setDlg(o ? "trim" : "")} onDone={reload} />}
      <SpeakersDialog m={m} open={dlg === "speakers"} onOpenChange={(o) => setDlg(o ? "speakers" : "")} reload={reload} />
      <Dialog open={dlg === "delete"} onOpenChange={(o) => setDlg(o ? "delete" : "")} title="Delete this meeting?"
        description={`The recording and its transcript are removed from this ${PC}. This can't be undone.`}>
        <div className="flex justify-end gap-2">
          <Button onClick={() => setDlg("")}>Keep it</Button>
          <Button variant="danger" onClick={async () => { setDlg(""); await run(() => api.deleteMeeting(m.id)); onDeleted(); }}>
            <Trash2 size={16} aria-hidden /> Delete</Button>
        </div>
      </Dialog>
    </div>
  );
}
