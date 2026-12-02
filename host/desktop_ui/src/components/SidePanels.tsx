import { AlarmClock, ArrowRight, Bell, CalendarArrowDown, CalendarArrowUp, Check, CircleParking, Clock, GripVertical, Loader2,
  Play, Users, X } from "lucide-react";
import { useState } from "react";
import type { DragEvent } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { FullState } from "../api/types";
import { shortTitle, trackPlanning } from "../lib/planning";
import { cn, localTime, todayIso } from "../lib/utils";
import { Button } from "./ui/button";
import { Badge, Card, Empty, SectionTitle } from "./ui/primitives";

interface Row { id: string; title: string; when: string; kind: "task" | "reminder" | "alarm"; done: boolean }

function rowsFor(s: FullState, dayIso: string): Row[] {
  const rows: Row[] = [];
  for (const t of s.tasks) {
    if (t.target_date === dayIso) rows.push({ id: t.id, title: t.title, when: "", kind: "task", done: t.status === "COMPLETED" });
  }
  for (const r of s.reminders) {
    const d = new Date(r.due_utc);
    if (todayIsoOf(d) === dayIso) rows.push({ id: r.id, title: r.title, when: localTime(r.due_utc), kind: "reminder", done: !!r.done });
  }
  for (const a of s.alarms) {
    if (a.schedule_kind === "ONCE" && a.fire_utc && a.enabled && todayIsoOf(new Date(a.fire_utc)) === dayIso) {
      rows.push({ id: a.id, title: a.title, when: a.local_hhmm, kind: "alarm", done: false });
    }
  }
  return rows.sort((x, y) => Number(x.done) - Number(y.done) || (x.when || "99").localeCompare(y.when || "99"));
}

/* Pastel cards by kind (BRAND.md §3): fill, title and secondary text; done items turn soft grey. */
const TINT: Record<Row["kind"], { card: string; sub: string; label: string }> = {
  task: { card: "bg-tint-task text-tint-task-ink", sub: "text-tint-task-sub", label: "Task" },
  reminder: { card: "bg-tint-reminder text-tint-reminder-ink", sub: "text-tint-reminder-sub", label: "Reminder" },
  alarm: { card: "bg-tint-alarm text-tint-alarm-ink", sub: "text-tint-alarm-sub", label: "Alarm" },
};
const KIND_ICON = { task: Clock, reminder: Bell, alarm: AlarmClock };
// row actions sit on the pastel fill: a light wash on hover instead of the grey button hover
const onTint = "h-7 px-2 text-current hover:bg-surface/70";

function todayIsoOf(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/* Drag and drop between Today, Tomorrow and Parked tangents (the row buttons do the same from the keyboard). */
const MIME = "application/x-pip-item";
type Dragged = { kind: Row["kind"] | "parked"; id: string; from: string };

function startDrag(e: DragEvent, item: Dragged) {
  e.dataTransfer.setData(MIME, JSON.stringify(item));
  e.dataTransfer.effectAllowed = "move";
}

function useDropZone(accept: (d: Dragged) => boolean, onDrop: (d: Dragged) => void) {
  const [over, setOver] = useState(false);
  const read = (e: DragEvent): Dragged | null => {
    try { return JSON.parse(e.dataTransfer.getData(MIME)) as Dragged; } catch { return null; }
  };
  return {
    over,
    props: {
      onDragOver: (e: DragEvent) => {
        if (!e.dataTransfer.types.includes(MIME)) return;
        e.preventDefault(); // the payload is only readable on drop: accept here, filter there
        e.dataTransfer.dropEffect = "move";
        setOver(true);
      },
      onDragLeave: () => setOver(false),
      onDrop: (e: DragEvent) => {
        e.preventDefault();
        setOver(false);
        const d = read(e);
        if (d && accept(d)) onDrop(d);
      },
    },
  };
}

type Run = ReturnType<typeof useLive>["run"];

/** Parked -> Today (button or drag): a thought is broken into steps by Kimi (~20-40 s), so the banner at the top
 *  says so at once and then what was added; a parked task just resumes with its steps. */
function promoteParked(run: Run, p: FullState["parked"][number] | undefined, id: string) {
  const name = p?.title ?? "your task";
  return trackPlanning(p?.task_id ? `Moving “${shortTitle(name)}” to today…` : `Breaking “${shortTitle(name)}” into steps…`,
    () => run(() => api.promoteParked(id)),
    (r) => r.resumed ? { result: `Back in today: “${r.title ?? name}”`, detail: "Carry on where you left off." }
      : { result: `Added to today: “${r.title ?? name}”${r.steps ? ` · ${r.steps} step${r.steps === 1 ? "" : "s"}` : ""}`,
        detail: "Kimi broke it into small steps.", link: { to: "/focus", label: "Open Focus" } });
}

export function DayPanel({ title, offset }: { title: string; offset: number }) {
  const { state, run } = useLive();
  const day = todayIso(offset);
  const drop = useDropZone((d) => d.from !== day && (d.kind !== "parked" || offset === 0),
    (d) => {
      const kind = d.kind;
      if (kind === "parked") void promoteParked(run, state?.parked.find((x) => x.id === d.id), d.id);
      else void run(() => api.agendaMove(kind, d.id, day));
    });
  if (!state) return null;
  const rows = rowsFor(state, day);
  const other = offset === 0 ? todayIso(1) : todayIso(0);
  return (
    <Card aria-label={title} {...drop.props} className={cn(drop.over && "ring-2 ring-accent")}>
      <SectionTitle title={title} count={rows.length} />
      {rows.length === 0 ? <Empty>{drop.over ? "Drop it here." : "Nothing here. That's okay."}</Empty> : (
        <ul className="space-y-2">
          {rows.map((r) => {
            const tint = TINT[r.kind];
            const Icon = r.done ? Check : KIND_ICON[r.kind];
            return (
              <li key={r.id} draggable={!r.done} onDragStart={(e) => startDrag(e, { kind: r.kind, id: r.id, from: day })}
                data-testid="agenda-row" title={r.done ? undefined : "Drag to Tomorrow, Today or Parked tangents"}
                className={cn("group flex items-start gap-3 rounded-lg px-3.5 py-2.5 transition-shadow",
                  r.done ? "bg-paper-2 text-done" : cn(tint.card, "cursor-grab hover:shadow-card active:cursor-grabbing"))}>
                <div className="min-w-0 flex-1">
                  <p className={cn("text-sm font-semibold leading-snug [overflow-wrap:anywhere]", r.done && "font-medium line-through")}>
                    {r.title}</p>
                  <p className={cn("mt-0.5 flex items-center gap-1.5 text-xs", r.done ? "text-done" : tint.sub)}>
                    <Icon size={12} aria-hidden />
                    {r.when && <span className="tabular">{r.when}</span>}
                    {r.when && <span aria-hidden>·</span>}
                    <span>{r.done ? `${tint.label}, done` : tint.label}</span></p>
                </div>
                {state.active_task?.id === r.id && <Badge tone="accent" className="mt-0.5 bg-surface">in focus</Badge>}
                <span className="flex shrink-0 items-center opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                {r.kind === "reminder" && !r.done && (
                  <Button size="sm" variant="ghost" aria-label={`Mark ${r.title} done`} className={onTint}
                    onClick={() => run(() => api.patchReminder(r.id, { done: true }))}><Check size={14} aria-hidden /></Button>
                )}
                {r.kind === "task" && !r.done && state.active_task?.id !== r.id && offset === 0 && (
                  <Button size="sm" variant="ghost" aria-label={`Focus on ${r.title}`} title="Start focus"
                    className="h-7 bg-surface px-2 text-accent-ink hover:bg-surface"
                    onClick={() => run(() => api.activateTask(r.id))}><Play size={14} aria-hidden /></Button>
                )}
                {!r.done && (
                  <Button size="sm" variant="ghost" aria-label={`Move ${r.title} to ${offset === 0 ? "tomorrow" : "today"}`}
                    title={offset === 0 ? "Move to tomorrow" : "Move to today"} className={onTint}
                    onClick={() => run(() => api.agendaMove(r.kind, r.id, other))}>
                    {offset === 0 ? <CalendarArrowDown size={14} aria-hidden /> : <CalendarArrowUp size={14} aria-hidden />}</Button>
                )}
                {!r.done && (
                  <Button size="sm" variant="ghost" aria-label={`Park ${r.title}`} title="Park for later" className={onTint}
                    onClick={() => run(() => api.agendaPark(r.kind, r.id))}><CircleParking size={14} aria-hidden /></Button>
                )}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

/* "From meeting 'Weekly sync' (owner: Ana): <the action item>" (meetings/service.py) -> a small meeting tag; the
   full item text only when it says more than the title. */
const FROM_MEETING = /^From meeting '(.+?)'((?: \([^)]*\))*): ([\s\S]*)$/;

function ParkedSource({ id, text, open, onToggle }: { id: string; text: string | null; open: boolean; onToggle: () => void }) {
  if (!text) return null;
  const m = FROM_MEETING.exec(text);
  const body = m ? m[3] : text;
  const long = body.length > 90;
  return (
    <>
      {m && <p className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
        <span className="inline-flex max-w-full items-center gap-1 truncate rounded-full bg-surface px-2.5 py-0.5 text-[11px] font-medium text-ink-2">
          <Users size={11} aria-hidden /> from meeting · {m[1]}</span>
        {m[2] && <span>{m[2].trim().replaceAll(") (", " · ").replace(/^\(|\)$/g, "")}</span>}</p>}
      {(!m || open) && <p id={`src-${id}`} className={cn("mt-1 text-xs leading-snug text-muted [overflow-wrap:anywhere]",
        !open && "line-clamp-2")}>“{body}”</p>}
      {(m || long) && (
        <button type="button" className="mt-0.5 text-xs font-semibold text-accent-ink hover:underline"
          aria-expanded={open} aria-controls={`src-${id}`} onClick={onToggle}>
          {open ? "Show less" : m ? "Show the full item" : "Show all"}</button>
      )}
    </>
  );
}

export function ParkedPanel() {
  const { state, run } = useLive();
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const drop = useDropZone((d) => d.kind !== "parked", (d) => {
    const kind = d.kind;
    if (kind !== "parked") void run(() => api.agendaPark(kind, d.id));
  });
  if (!state) return null;
  const promote = async (id: string) => {
    setBusy(id);
    await promoteParked(run, state.parked.find((x) => x.id === id), id);
    setBusy(null);
  };
  return (
    <Card aria-label="Parked tangents" {...drop.props} className={cn(drop.over && "ring-2 ring-accent")}>
      <SectionTitle title="Parked" count={state.parked.length} aside={<span className="text-xs text-muted">safe for later</span>} />
      {state.parked.length === 0 ? <Empty>{drop.over ? "Drop it here - it waits safely."
        : "No tangents parked. Your lane is clear. Drag anything here to park it."}</Empty> : (
        <ul className="space-y-2">
          {state.parked.map((p) => (
            <li key={p.id} draggable onDragStart={(e) => startDrag(e, { kind: "parked", id: p.id, from: "parked" })}
              title="Drag onto Today to start it" data-testid="parked-row"
              className="group flex cursor-grab items-start gap-2 rounded-lg bg-paper-2 px-3 py-2.5 transition-shadow
                hover:bg-surface hover:shadow-card active:cursor-grabbing">
              <GripVertical size={14} aria-hidden className="-ml-1.5 mt-1 shrink-0 text-muted opacity-50 group-hover:opacity-100" />
              <div className="min-w-0 flex-1">
                {/* The whole title wraps (meeting action items are long sentences); the source note folds open. */}
                <p className="text-sm font-semibold leading-snug text-ink [overflow-wrap:anywhere]">{p.title}</p>
                <ParkedSource id={p.id} text={p.source_text} open={open === p.id} onToggle={() => setOpen(open === p.id ? null : p.id)} />
                {/* hover action: into Today (a parked task resumes with its steps; a thought is planned by Kimi first) */}
                <div className={cn("mt-1.5 flex items-center gap-1 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100",
                  busy === p.id ? "opacity-100" : "opacity-0")}>
                  <button type="button" disabled={busy !== null} onClick={() => void promote(p.id)}
                    title={p.task_id ? "Carries on where you left off" : "Kimi breaks it into concrete steps"}
                    aria-label={p.task_id ? `Resume ${p.title} today` : `Move ${p.title} to today`}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-accent-ink hover:underline disabled:opacity-50">
                    {busy === p.id ? <><Loader2 size={13} className="animate-spin" aria-hidden /> Planning…</>
                      : <>Move to today <ArrowRight size={13} aria-hidden /></>}</button>
                </div>
              </div>
              <Button size="sm" variant="ghost" className="-mr-1.5 h-7 px-2 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
                onClick={() => run(() => api.dismissParked(p.id))} aria-label={`Let go of ${p.title}`}><X size={14} aria-hidden /></Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
