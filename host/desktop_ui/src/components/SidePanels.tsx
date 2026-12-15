import { AlarmClock, ArrowRight, Bell, CalendarArrowDown, CalendarArrowUp, CalendarDays, Check, ChevronDown, CircleParking,
  GripVertical, ListPlus, Loader2, Play, Sparkles, Users, X } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import type { DragEvent } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalItem, FullState } from "../api/types";
import { KIND_NAME, type KindName, useAgenda } from "../lib/agenda";
import { homeOf, hrefOf, meetingHref } from "../lib/links";
import { shortTitle, trackPlanning } from "../lib/planning";
import { cn, todayIso } from "../lib/utils";
import { Button } from "./ui/button";
import { Pill } from "./ui/pill";
import { Card, Empty, SectionTitle } from "./ui/primitives";

/* A row of the day list. The items come from the host (lib/agenda.ts: the same list as the Calendar, Upcoming and
   PIP's board); a row only adds what the state knows about them (the meeting a reminder came from). */
interface Row {
  id: string; title: string; when: string; kind: KindName; done: boolean; meeting?: string; meetingId?: string;
  index?: number; owner?: string | null; recurring?: boolean; important?: boolean; source?: string;
}

function rowOf(i: CalItem, s: FullState): Row {
  const kind = KIND_NAME[i.kind] ?? "task";
  const cue = kind === "reminder" ? s.reminders.find((r) => r.id === i.id)?.if_then_cue : undefined;
  return {
    id: i.id, title: i.title, when: clock(i.hhmm), kind, done: i.done, recurring: !!i.recurring,
    important: kind === "task" && (i.priority ?? 0) > 0, source: i.source,
    meeting: kind === "meeting" ? i.meeting : meetingName(cue), meetingId: i.meeting_id, index: i.index,
    owner: kind === "meeting" && !i.mine ? i.owner : null,
  };
}

/** "17:00" -> the user's own clock ("5:00 p.m." or "17:00"). */
function clock(hhmm: string): string {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm || "");
  if (!m) return "";
  return new Date(2000, 0, 1, Number(m[1]), Number(m[2])).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Items that can be dragged to another day or parked (an alarm that repeats is edited in Alarms). */
function movable(r: Row): r is Row & { kind: "task" | "reminder" | "alarm" } {
  return r.kind === "task" || r.kind === "reminder" || (r.kind === "alarm" && !r.recurring);
}

/* The checkbox at the start of a row, in the kind's colour (BRAND.md §5): square for a task, round for a reminder;
   an alarm has its clock instead (it rings, it isn't ticked off). Important tasks get a red box. */
const BOX: Partial<Record<KindName, string>> = {
  task: "rounded-[5px] border-tint-task-sub",
  reminder: "rounded-full border-tint-reminder-sub",
};
const ICON: Partial<Record<KindName, { icon: typeof AlarmClock; cls: string }>> = {
  alarm: { icon: AlarmClock, cls: "text-tint-alarm-sub" },
  meeting: { icon: Users, cls: "text-muted" },
  event: { icon: CalendarDays, cls: "text-tint-event-sub" },
};

function meetingName(cue: string | null | undefined): string | undefined {
  const m = cue && /^From meeting '(.+?)'/.exec(cue);
  return m ? m[1] : undefined;
}
const rowAction = "h-7 px-2 text-muted hover:bg-surface hover:text-ink";

/* Drag and drop between Today, Tomorrow and Parked tangents (the row buttons do the same from the keyboard). */
const MIME = "application/x-pip-item";
export type Dragged = { kind: "task" | "reminder" | "alarm" | "parked"; id: string; from: string };

function startDrag(e: DragEvent, item: Dragged) {
  e.dataTransfer.setData(MIME, JSON.stringify(item));
  e.dataTransfer.effectAllowed = "move";
}

export function useDropZone(accept: (d: Dragged) => boolean, onDrop: (d: Dragged) => void) {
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

/** Put a today item on the timer. A task starts as it is. A reminder becomes a task of one 25-minute step and is
 *  removed (the host does both, so it is listed once); Break into steps asks Kimi for smaller ones. */
export function focusItem(run: Run, item: { kind: string; id: string }) {
  if (item.kind === "task") return run(() => api.activateTask(item.id));
  if (item.kind !== "reminder") return;
  return run(() => api.reminderToTask(item.id, true));
}

/** Break into steps (a button, never automatic): Kimi takes ~20-40 s, so the banner at the top says so. */
export function breakDown(run: Run, id: string, title: string, minutes?: number) {
  return trackPlanning(`Breaking “${shortTitle(title)}” into steps…`, () => run(() => api.breakDown(id, minutes)),
    (r) => ({ result: `“${shortTitle(r.title)}” · ${r.steps} step${r.steps === 1 ? "" : "s"} · ${r.minutes} min`,
      detail: "Kimi broke it into small steps that fit your time.", link: { to: "/focus", label: "Open Focus" } }));
}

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

function finishRow(r: Row, day: string) {
  if (r.kind === "reminder") return api.patchReminder(r.id, { done: true });
  if (r.recurring) return api.occurTask(r.id, day, true);
  return api.patchTask(r.id, { status: "COMPLETED" });
}

function reopenRow(r: Row, day: string) {
  if (r.kind === "reminder") return api.patchReminder(r.id, { done: false });
  if (r.recurring) return api.occurTask(r.id, day, false);
  return api.patchTask(r.id, { status: "SCHEDULED" });
}

export function DayPanel({ title, offset = 0, day: dayProp, items, moveTo, moveLabel, flush = false, hideTitle = false }: {
  title: string; offset?: number; day?: string; items?: CalItem[]; moveTo?: string; moveLabel?: string; flush?: boolean;
  hideTitle?: boolean;
}) {
  const { state, run } = useLive();
  const nav = useNavigate();
  const day = dayProp ?? todayIso(offset);
  // click a name to open it in its home tab (lib/links.ts): Tasks, Reminders, Alarms, its meeting; an outside event
  // on its day in the Calendar
  const edit = (r: Row) => nav(hrefOf({ kind: r.kind, id: r.id, meeting_id: r.meetingId }, day));
  const own = useAgenda(day, 1, items === undefined);  // only when the page did not pass the day's items
  const other = moveTo ?? (offset === 0 ? todayIso(1) : todayIso(0));
  const otherName = moveLabel ?? (offset === 0 ? "tomorrow" : "today");
  const isRealToday = day === todayIso();
  const drop = useDropZone((d) => d.from !== day && (d.kind !== "parked" || isRealToday),
    (d) => {
      const kind = d.kind;
      if (kind === "parked") void promoteParked(run, state?.parked.find((x) => x.id === d.id), d.id);
      else void run(() => api.agendaMove(kind, d.id, day));
    });
  if (!state) return null;
  const rows = (items ?? own.byDay[day] ?? []).map((i) => rowOf(i, state));
  const decide = (r: Row, as: "task" | "reminder") => run(() => api.convertActions(r.meetingId ?? "",
    [{ index: r.index ?? 0, as, date: day }]));
  const Shell = flush ? "section" : Card;
  return (
    <Shell aria-label={title} {...drop.props} className={cn(!flush && "rounded-[var(--radius-card)]", drop.over && "rounded-[14px] ring-2 ring-today")}>
      {!hideTitle && <SectionTitle title={title} count={rows.length} />}
      {rows.length === 0 ? <Empty>{drop.over ? "Drop it here." : "Nothing here. That's okay."}</Empty> : (
        <ul className="space-y-0.5">
          {rows.map((r) => {
            const inFocus = state.active_task?.id === r.id;
            const drag = movable(r) && !r.done;
            const icon = ICON[r.kind];
            const Icon = icon?.icon;
            return (
              <li key={`${r.kind}:${r.id}`} draggable={drag}
                onDragStart={drag ? (e) => startDrag(e, { kind: r.kind as Dragged["kind"], id: r.id, from: day }) : undefined}
                data-testid="agenda-row" title={drag ? "Drag onto Now focusing, another day, or Parked" : undefined}
                className={cn("group flex items-start gap-3 rounded-[10px] px-2 py-2 hover:bg-paper-2",
                  drag && "cursor-grab active:cursor-grabbing")}>
                {Icon ? (
                  <span className={cn("mt-0.5 grid h-5 w-5 shrink-0 place-items-center", icon.cls)} aria-hidden><Icon size={16} /></span>
                ) : (
                  <button type="button" disabled={inFocus && !r.done}
                    aria-label={r.done ? `Mark ${r.title} not done` : `Mark ${r.title} done`}
                    title={inFocus && !r.done ? "In focus: finish it in Now focusing" : r.done ? "Mark not done" : "Mark done"}
                    onClick={() => void run(() => (r.done ? reopenRow(r, day) : finishRow(r, day)))}
                    className={cn("mt-0.5 grid h-5 w-5 shrink-0 place-items-center border-2 disabled:cursor-not-allowed",
                      BOX[r.kind], r.important && !r.done && "border-today",
                      r.done ? "border-ink bg-ink text-paper" : "text-transparent hover:text-muted")}>
                    <Check size={12} strokeWidth={3} aria-hidden /></button>
                )}
                <div className="min-w-0 flex-1">
                  <button type="button" onClick={() => edit(r)} title={`Open in ${homeOf(r.kind)}`}
                    className={cn("block text-left text-sm font-medium leading-snug text-ink [overflow-wrap:anywhere] hover:underline",
                      r.done && "text-done line-through")}>{r.title}</button>
                  {/* what it is, at a glance: time, then one coloured pill per fact (kind, repeats, important, focus, meeting) */}
                  <div className={cn("mt-1 flex min-w-0 flex-wrap items-center gap-1.5 text-xs text-muted", r.done && "opacity-60")}>
                    {r.when && <span className="tabular mr-0.5">{r.when}</span>}
                    <Pill kind={r.kind} to={hrefOf({ kind: r.kind, id: r.id, meeting_id: r.meetingId }, day)}
                      title={`Open in ${homeOf(r.kind)}`}>{r.kind === "meeting" ? "To decide" : undefined}</Pill>
                    {r.recurring && <Pill kind="repeat" />}
                    {r.important && !r.done && <Pill kind="important" />}
                    {inFocus && <Pill kind="focus" />}
                    {r.meeting && <Pill kind="meeting" icon={r.kind !== "meeting"} title={`Open the meeting ${r.meeting}`}
                      to={meetingHref(r.meetingId, r.meeting)}
                      className="max-w-[16rem]">{r.meeting}</Pill>}
                    {r.owner && <span>{r.owner}'s</span>}
                    {r.kind === "event" && r.source && <span className="capitalize">{r.source}</span>}
                  </div>
                </div>
                {!r.done && <span className="flex shrink-0 items-center opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                  {r.kind === "task" && isRealToday && !inFocus && (
                    <Button size="sm" variant="ghost" aria-label={`Focus on ${r.title}`} title="Start this in Now focusing"
                      className={rowAction} onClick={() => void focusItem(run, r)}><Play size={14} aria-hidden /> Focus</Button>
                  )}
                  {r.kind === "task" && !r.recurring && (
                    <Button size="sm" variant="ghost" aria-label={`Break ${r.title} into steps`}
                      title="Break into small steps with AI" className={rowAction}
                      onClick={() => void breakDown(run, r.id, r.title)}><Sparkles size={14} aria-hidden /> Steps</Button>
                  )}
                  {r.kind === "reminder" && isRealToday && (
                    <Button size="sm" variant="ghost" aria-label={`Make ${r.title} a focus task`}
                      title="Make it a task and focus on it (the reminder is removed)"
                      className={rowAction} onClick={() => void focusItem(run, r)}><Play size={14} aria-hidden /></Button>
                  )}
                  {r.kind === "meeting" && r.meetingId && <>
                    <Button size="sm" variant="ghost" aria-label={`Remind me: ${r.title}`} title="Make it a reminder on this day"
                      className={rowAction} onClick={() => void decide(r, "reminder")}><Bell size={14} aria-hidden /></Button>
                    <Button size="sm" variant="ghost" aria-label={`Make ${r.title} a task`} title="Make it a task on this day"
                      className={rowAction} onClick={() => void decide(r, "task")}><ListPlus size={14} aria-hidden /></Button>
                  </>}
                  {movable(r) && <>
                    <Button size="sm" variant="ghost" aria-label={`Move ${r.title} to ${otherName}`}
                      title={`Move to ${otherName}`} className={rowAction}
                      onClick={() => run(() => api.agendaMove(r.kind, r.id, other))}>
                      {other > day ? <CalendarArrowDown size={14} aria-hidden /> : <CalendarArrowUp size={14} aria-hidden />}</Button>
                    <Button size="sm" variant="ghost" aria-label={`Park ${r.title}`} title="Park for later" className={rowAction}
                      onClick={() => run(() => api.agendaPark(r.kind, r.id))}><CircleParking size={14} aria-hidden /></Button>
                  </>}
                </span>}
              </li>
            );
          })}
        </ul>
      )}
    </Shell>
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
        <Link to={meetingHref(null, m[1])} title={`Open the meeting ${m[1]}`}
          className="inline-flex max-w-full items-center gap-1 truncate rounded-full bg-surface px-2.5 py-0.5 text-xs font-medium text-ink-2
            ring-line-strong hover:underline hover:ring-1">
          <Users size={11} aria-hidden /> from meeting · {m[1]}</Link>
        {m[2] && <span>{m[2].trim().replaceAll(") (", " · ").replace(/^\(|\)$/g, "")}</span>}</p>}
      {(!m || open) && <p id={`src-${id}`} className={cn("mt-1 text-xs leading-snug text-muted [overflow-wrap:anywhere]",
        !open && "line-clamp-2")}>“{body}”</p>}
      {(m || long) && (
        <button type="button" aria-expanded={open} aria-controls={`src-${id}`} onClick={onToggle}
          className="mt-2 inline-flex h-7 items-center gap-1 rounded-[8px] border border-line-strong bg-surface px-2.5 text-xs font-semibold
            text-ink shadow-[0_1px_2px_rgb(0_0_0/0.06)] hover:border-ink hover:bg-paper-2">
          {open ? "Show less" : m ? "Show the full item" : "Show all"}
          <ChevronDown size={13} aria-hidden className={cn("transition-transform", open && "rotate-180")} /></button>
      )}
    </>
  );
}

export function ParkedPanel({ flush = false }: { flush?: boolean } = {}) {
  const { state, run } = useLive();
  const nav = useNavigate();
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
  const Shell = flush ? "section" : Card;
  return (
    <Shell aria-label="Parked tangents" {...drop.props} className={cn(!flush && "rounded-[var(--radius-card)]", drop.over && "rounded-[14px] ring-2 ring-today")}>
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
                {p.task_id
                  ? <button type="button" onClick={() => nav(hrefOf({ kind: "task", id: p.task_id ?? "" }))} title="Open in Tasks"
                      className="block text-left text-sm font-semibold leading-snug text-ink [overflow-wrap:anywhere] hover:underline">{p.title}</button>
                  : <p className="text-sm font-semibold leading-snug text-ink [overflow-wrap:anywhere]">{p.title}</p>}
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
    </Shell>
  );
}
