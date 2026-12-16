import { AlarmClock, ArrowRight, Bell, CalendarArrowDown, CalendarArrowUp, CalendarDays, ChevronDown, CircleParking, Crosshair,
  GripVertical, ListPlus, Loader2, Play, Repeat, Sparkles, Trash2, Users, X } from "lucide-react";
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
import { IconButton, KindCheck } from "./ui/controls";
import { ListRow, RowAction } from "./ui/listrow";
import { MeetingPill, Pill, type PillKind } from "./ui/pill";
import { deleteWithUndo, usePendingDeletes } from "../lib/toast";
import { Card, Empty } from "./ui/primitives";
import { PanelHeader } from "./ui/shell";
import { formatTime } from "../lib/format";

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
  return formatTime(new Date(2000, 0, 1, Number(m[1]), Number(m[2])));
}

/** Items that can be dragged to another day or parked (an alarm that repeats is edited in Alarms). */
function movable(r: Row): r is Row & { kind: "task" | "reminder" | "alarm" } {
  return r.kind === "task" || r.kind === "reminder" || (r.kind === "alarm" && !r.recurring);
}

const ICON: Partial<Record<KindName, { icon: typeof AlarmClock; cls: string }>> = {
  alarm: { icon: AlarmClock, cls: "text-tint-alarm-sub" },
  meeting: { icon: Users, cls: "text-muted" },
  event: { icon: CalendarDays, cls: "text-tint-event-sub" },
};

function meetingName(cue: string | null | undefined): string | undefined {
  const m = cue && /^From meeting '(.+?)'/.exec(cue);
  return m ? m[1] : undefined;
}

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

/** A panel that folds to its header; the choice is remembered per panel (DESIGN v3 §5.4). A drop opens it. */
function useFold(key: string, start = false): [boolean, (v: boolean) => void] {
  const [open, setOpen] = useState(() => { const v = localStorage.getItem(`pip-fold-${key}`); return v === null ? start : v === "1"; });
  return [open, (v: boolean) => { localStorage.setItem(`pip-fold-${key}`, v ? "1" : "0"); setOpen(v); }];
}

export function DayPanel({ title, offset = 0, day: dayProp, items, moveTo, moveLabel, flush = false, hideTitle = false, fold,
  litFirst = false }: {
  title: string; offset?: number; day?: string; items?: CalItem[]; moveTo?: string; moveLabel?: string; flush?: boolean;
  hideTitle?: boolean; fold?: string; litFirst?: boolean;
}) {
  const { state, run } = useLive();
  const nav = useNavigate();
  const pending = usePendingDeletes();
  const day = dayProp ?? todayIso(offset);
  const [open, setOpen] = useFold(fold ?? "", false);
  const shown = !fold || open;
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
      if (fold) setOpen(true);
      if (kind === "parked") void promoteParked(run, state?.parked.find((x) => x.id === d.id), d.id);
      else void run(() => api.agendaMove(kind, d.id, day));
    });
  if (!state) return null;
  const rows = (items ?? own.byDay[day] ?? []).filter((i) => !pending.has(`${KIND_NAME[i.kind]}:${i.id}`)).map((i) => rowOf(i, state));
  const remove = (r: Row) => {
    const del = r.kind === "task" ? () => api.deleteTask(r.id) : r.kind === "reminder" ? () => api.deleteReminder(r.id) : () => api.deleteAlarm(r.id);
    deleteWithUndo(`${r.kind}:${r.id}`, `“${r.title}”`, () => run(del));
  };
  const decide = (r: Row, as: "task" | "reminder") => run(() => api.convertActions(r.meetingId ?? "",
    [{ index: r.index ?? 0, as, date: day }]));
  const firstOpen = litFirst && !state.active_task ? rows.find((r) => !r.done && (r.kind === "task" || r.kind === "reminder")) : undefined;
  const Shell = flush ? "section" : Card;
  return (
    <Shell aria-label={title} {...drop.props} className={cn(!flush && "rounded-panel p-2", drop.over && "rounded-row ring-1 ring-accent")}>
      {!hideTitle && <PanelHeader title={title} count={rows.filter((r) => !r.done).length} open={shown}
        onToggle={fold ? () => setOpen(!open) : undefined} />}
      {!shown ? null : rows.length === 0 ? <Empty>{drop.over ? "Drop it here." : "Nothing here. That's okay."}</Empty> : (
        <ul>
          {rows.map((r) => {
            const inFocus = state.active_task?.id === r.id;
            const drag = movable(r) && !r.done;
            const icon = ICON[r.kind];
            const Icon = icon?.icon;
            const check = Icon
              ? <span className={cn("grid h-4 w-4 shrink-0 place-items-center", icon.cls)} title={r.kind === "meeting" ? "Meeting item to decide" : r.kind === "event" ? "Event" : "Alarm"}><Icon size={18} aria-hidden /></span>
              : <KindCheck kind={r.kind === "reminder" ? "reminder" : "task"} checked={r.done} important={r.important}
                  disabled={inFocus && !r.done} label={r.done ? `Mark ${r.title} not done` : `Mark ${r.title} done`}
                  onChange={() => void run(() => (r.done ? reopenRow(r, day) : finishRow(r, day)))} />;
            return (
              <ListRow key={`${r.kind}:${r.id}`} draggable={drag}
                onDragStart={drag ? (e) => startDrag(e, { kind: r.kind as Dragged["kind"], id: r.id, from: day }) : undefined}
                data-testid="agenda-row" lit={firstOpen === r || inFocus}
                className={cn(drag && "cursor-grab active:cursor-grabbing")}
                check={check} done={r.done} onOpen={() => edit(r)} titleText={`${r.title} · open in ${homeOf(r.kind)}`}
                title={<>{r.title}{r.owner && <span className="ml-1.5 text-xs font-normal text-muted">{r.owner}'s</span>}</>}
                icons={[
                  r.recurring && { icon: Repeat, label: "Repeats" },
                  inFocus && { icon: Crosshair, label: "In focus", tone: "today" as const },
                ]}
                pills={<>
                  <Pill kind={(r.kind === "meeting" ? "meeting" : r.kind) as PillKind}>{r.kind === "meeting" ? "To decide" : undefined}</Pill>
                  <MeetingPill id={r.id} meeting={r.kind === "meeting" && r.meetingId ? { id: r.meetingId, title: r.meeting ?? "Meeting" } : null} />
                  {r.important && <Pill kind="important" />}
                </>}
                time={r.when || (r.kind === "task" || r.kind === "reminder" ? "" : undefined)}
                actions={!r.done ? <>
                  {movable(r) && <>
                    <RowAction icon={other > day ? CalendarArrowDown : CalendarArrowUp} label={`Move ${r.title} to ${otherName}`} title={`Move to ${otherName}`}
                      onClick={() => void run(() => api.agendaMove(r.kind, r.id, other))} />
                    <RowAction icon={CircleParking} label={`Park ${r.title}`} title="Park for later" onClick={() => void run(() => api.agendaPark(r.kind, r.id))} />
                  </>}
                  {r.kind === "task" && !r.recurring && (
                    <RowAction icon={Sparkles} label={`Break ${r.title} into steps`} title="Break into small steps with AI" onClick={() => void breakDown(run, r.id, r.title)} />)}
                  {(r.kind === "task" || r.kind === "reminder" || (r.kind === "alarm" && !r.recurring)) && (
                    <RowAction icon={Trash2} tone="danger" label={`Delete ${r.title}`} title="Delete (Undo for a few seconds)" onClick={() => remove(r)} />)}
                  {r.kind === "meeting" && r.meetingId && <>
                    <RowAction icon={Bell} label={`Remind me: ${r.title}`} title="Make it a reminder on this day" onClick={() => void decide(r, "reminder")} />
                    <RowAction primary icon={ListPlus} text="Task" label={`Make ${r.title} a task`} title="Make it a task on this day" onClick={() => void decide(r, "task")} />
                  </>}
                  {(r.kind === "task" || r.kind === "reminder") && isRealToday && !inFocus && (
                    <RowAction primary icon={Play} label={`Focus on ${r.title}`}
                      title={r.kind === "task" ? "Start this now (it goes on the timer)" : "Make it a task and focus on it (the reminder is removed)"}
                      onClick={() => void focusItem(run, r)} />)}
                </> : undefined} />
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
          <Users size={13} aria-hidden /> from meeting · {m[1]}</Link>
        {m[2] && <span>{m[2].trim().replaceAll(") (", " · ").replace(/^\(|\)$/g, "")}</span>}</p>}
      {(!m || open) && <p id={`src-${id}`} className={cn("mt-1 text-xs leading-snug text-muted [overflow-wrap:anywhere]",
        !open && "line-clamp-2")}>“{body}”</p>}
      {(m || long) && (
        <button type="button" aria-expanded={open} aria-controls={`src-${id}`} onClick={onToggle}
          className="mt-2 inline-flex h-7 items-center gap-1 rounded-row border border-line-strong bg-surface px-2.5 text-xs font-semibold
            text-ink shadow-[0_1px_2px_rgb(0_0_0/0.06)] hover:border-ink hover:bg-paper-2">
          {open ? "Show less" : m ? "Show the full item" : "Show all"}
          <ChevronDown size={15} aria-hidden className={cn("transition-transform", open && "rotate-180")} /></button>
      )}
    </>
  );
}

export function ParkedPanel({ flush = false, fold }: { flush?: boolean; fold?: string } = {}) {
  const { state, run } = useLive();
  const nav = useNavigate();
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [shown, setShown] = useFold(fold ?? "", false);
  const visible = !fold || shown;
  const drop = useDropZone((d) => d.kind !== "parked", (d) => {
    const kind = d.kind;
    if (fold) setShown(true);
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
    <Shell aria-label="Parked tangents" {...drop.props} className={cn(!flush && "rounded-panel p-2", drop.over && "rounded-row ring-1 ring-accent")}>
      <PanelHeader title="Parked" count={state.parked.length} open={visible} onToggle={fold ? () => setShown(!shown) : undefined}
        note={visible ? "safe for later" : undefined} />
      {!visible ? null : state.parked.length === 0 ? <Empty>{drop.over ? "Drop it here. It waits safely."
        : "Nothing parked. Drag anything here to park it."}</Empty> : (
        <ul>
          {state.parked.map((p) => (
            <li key={p.id} draggable onDragStart={(e) => startDrag(e, { kind: "parked", id: p.id, from: "parked" })}
              title="Drag onto Today to start it" data-testid="parked-row"
              className="group/row relative flex min-h-8 cursor-grab items-center gap-2 rounded-row px-2 py-1 hover:bg-paper-2 active:cursor-grabbing">
              <GripVertical size={15} aria-hidden className="shrink-0 text-muted opacity-0 group-hover/row:opacity-100" />
              <div className="min-w-0 flex-1">
                {p.task_id
                  ? <button type="button" onClick={() => nav(hrefOf({ kind: "task", id: p.task_id ?? "" }))} title={`${p.title} · open in Tasks`}
                      className="block w-full cursor-pointer truncate text-left text-sm font-medium text-ink">{p.title}</button>
                  : <p className="truncate text-sm font-medium text-ink" title={p.title}>{p.title}</p>}
                {open === p.id && <ParkedSource id={p.id} text={p.source_text} open onToggle={() => setOpen(null)} />}
              </div>
              {p.source_text && FROM_MEETING.test(p.source_text) && <Users size={16} aria-label="From a meeting" role="img" className="shrink-0 text-muted" />}
              <span className={cn("row-actions absolute inset-y-0 right-0 flex items-center gap-0.5 rounded-control bg-paper-2 pl-1", busy === p.id && "!opacity-100")}>
                {p.source_text && <IconButton label={open === p.id ? "Hide where it came from" : "Show where it came from"}
                  onClick={() => setOpen(open === p.id ? null : p.id)}><ChevronDown size={16} aria-hidden className={cn(open === p.id && "rotate-180")} /></IconButton>}
                <IconButton label={p.task_id ? `Resume ${p.title} today` : `Move ${p.title} to today`} disabled={busy !== null}
                  title={p.task_id ? "Carries on where you left off" : "Kimi breaks it into concrete steps"} onClick={() => void promote(p.id)}>
                  {busy === p.id ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <ArrowRight size={16} aria-hidden />}</IconButton>
                <IconButton label={`Let go of ${p.title}`} onClick={() => run(() => api.dismissParked(p.id))}><X size={16} aria-hidden /></IconButton>
              </span>
            </li>
          ))}
        </ul>
      )}
    </Shell>
  );
}
