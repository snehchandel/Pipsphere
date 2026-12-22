import { ArrowUpRight, Bell, CalendarDays, Check, Clock, Flag, Folder, ListChecks, MapPin, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { NoteItem } from "../../api/types";
import { cn, todayIso } from "../../lib/utils";
import type { Block, ItemKind } from "./blocks";
import { formatTime } from "../../lib/format";
import { DateInput, Select, TimeInput } from "../ui/controls";

/* An item block in a note (notes/items.py on the host): a real task, a subtask (a step of the task above), a reminder
   or an event. The name is typed like any other line; under it sit chips with the day, the time, how long is left
   and the folder, and a click on the day opens a small editor. The item itself lives in PIP: Today, the calendar,
   PIP's screen and the phone calendar show the same thing. */

export type ItemPatch = { title?: string; date?: string; time?: string; minutes?: number; done?: boolean };

const fmtTime = (hhmm: string) => {
  const [h, m] = hhmm.split(":").map(Number);
  return formatTime(new Date(2000, 0, 1, h, m));
};
const addMin = (hhmm: string, min: number) => {
  const [h, m] = hhmm.split(":").map(Number);
  const t = (h * 60 + m + min) % (24 * 60);
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};
export function dayLabel(iso: string): string {
  if (iso === todayIso()) return "Today";
  if (iso === todayIso(1)) return "Tomorrow";
  if (iso === todayIso(-1)) return "Yesterday";
  return new Date(`${iso}T12:00:00`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
}
function daysLeft(iso: string): { text: string; late: boolean } | null {
  const n = Math.round((new Date(`${iso}T12:00:00`).getTime() - new Date(`${todayIso()}T12:00:00`).getTime()) / 86_400_000);
  if (n === 0) return { text: "today", late: false };
  if (n < 0) return { text: `${-n}d late`, late: true };
  return n <= 14 ? { text: `${n}d left`, late: false } : null;
}

const chip = "inline-flex h-6 items-center gap-1 rounded-control px-1.5 text-xs font-semibold";
const LENGTHS = [15, 30, 45, 60, 90, 120, 180];

/** The mark in front of an item: a square box for a task or subtask, a round one for a reminder, a dot for an event. */
export function ItemMark({ kind, done, important, onToggle, label }: {
  kind: ItemKind; done: boolean; important?: boolean; onToggle?: () => void; label: string;
}) {
  if (kind === "event") return <span aria-hidden className="mt-[0.62em] h-2.5 w-2.5 shrink-0 rounded-full bg-event" />;
  const round = kind === "reminder";
  return (
    <button type="button" role="checkbox" aria-checked={done} aria-label={`Done: ${label}`} onClick={onToggle}
      onMouseDown={(e) => e.preventDefault()}
      className={cn("mt-[0.32em] grid shrink-0 place-items-center border transition-colors",
        kind === "subtask" ? "h-[18px] w-[18px]" : "h-[22px] w-[22px]",
        round ? "rounded-full" : "rounded-control",
        done ? "border-ink bg-ink text-paper"
          : cn(round ? "border-tint-reminder-sub" : important ? "border-today" : "border-line-strong", "text-transparent hover:text-muted"))}>
      <Check size={kind === "subtask" ? 11 : 13} strokeWidth={3} aria-hidden /></button>
  );
}

function When({ block, item, onSave, onClose }: {
  block: Block; item: NoteItem; onSave: (p: ItemPatch) => void; onClose: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const off = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) onClose(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("pointerdown", off);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", off); document.removeEventListener("keydown", esc); };
  }, [onClose]);
  const kind = block.kind as ItemKind;
  const field = "h-9 w-full rounded-control border border-line-strong bg-surface px-2 text-sm text-ink outline-none focus:border-ink";
  return (
    <div ref={box} role="dialog" aria-label={`When: ${item.title ?? block.body}`}
      className="absolute left-0 top-full z-40 mt-1 w-72 rounded-row bg-surface p-3 shadow-raised">
      {kind !== "subtask" && (
        <div className="grid grid-cols-2 gap-2">
          <label className="text-xs font-semibold text-muted">Day
            <DateInput className="" value={item.date ?? ""} onChange={(e) => e.target.value && onSave({ date: e.target.value })} /></label>
          <label className="text-xs font-semibold text-muted">{kind === "event" ? "Starts" : "Time"}
            <TimeInput className="" value={item.hhmm ?? ""} onChange={(e) => onSave({ time: e.target.value })} /></label>
        </div>)}
      {(kind === "event" || kind === "task" || kind === "subtask") && (
        <label className="mt-2 block text-xs font-semibold text-muted">{kind === "event" ? "Length" : kind === "task" ? "On the calendar" : "Takes"}
          <Select className={field} value={item.minutes || 0} onChange={(e) => Number(e.target.value) && onSave({ minutes: Number(e.target.value) })}>
            {kind === "task" && <option value={0}>Its steps' time</option>}
            {(kind === "subtask" ? [5, 10, 15, 20, 25, 30, 45, 60] : LENGTHS).map((m) => (
              <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} h`}</option>))}
          </Select></label>)}
      <div className="mt-3 flex flex-wrap gap-1.5">
        {kind !== "subtask" && [["Today", todayIso()], ["Tomorrow", todayIso(1)], ["Next week", todayIso(7)]].map(([l, d]) => (
          <button key={l} type="button" onClick={() => onSave({ date: d })}
            className={cn(chip, item.date === d ? "bg-ink text-paper" : "bg-paper-2 text-ink-2 hover:bg-line")}>{l}</button>))}
        {kind !== "subtask" && item.hhmm && kind !== "reminder" && (
          <button type="button" onClick={() => onSave({ time: "" })} className={cn(chip, "bg-paper-2 text-ink-2 hover:bg-line")}>
            {kind === "event" ? "All day" : "Anytime"}</button>)}
        <button type="button" aria-label="Close" onClick={onClose} className={cn(chip, "ml-auto text-muted hover:bg-paper-2")}><X size={15} aria-hidden /></button>
      </div>
    </div>
  );
}

/** One item block: the mark, the name (`text`, the editor's own line) and the chips under it. */
export function ItemBlock({ block, item, text, subtasks, onToggle, onSave, onOpen, onUnlink, saving }: {
  block: Block; item?: NoteItem; text: ReactNode; subtasks?: { done: number; total: number };
  onToggle: () => void; onSave: (p: ItemPatch) => void; onOpen?: () => void; onUnlink: () => void; saving: boolean;
}) {
  const [when, setWhen] = useState(false);
  const kind = block.kind as ItemKind;
  const done = item ? !!item.done : !!block.checked;
  const gone = !!item?.gone;
  const small = kind === "subtask";
  const left = item?.date && kind === "task" && !done ? daysLeft(item.date) : null;
  return (
    <div className="flex gap-2.5">
      <ItemMark kind={kind} done={done} important={(item?.priority ?? 0) > 0} onToggle={gone ? undefined : onToggle}
        label={block.body || kind} />
      <div className={cn("relative min-w-0 flex-1", done && "[&_[data-item-text]]:text-done [&_[data-item-text]]:line-through")}>
        <div data-item-text className={cn(small ? "text-base" : "text-lg font-medium text-ink")}>{text}</div>
        <div className="mt-0.5 flex min-h-6 flex-wrap items-center gap-1 text-muted">
          {gone ? (
            <>
              <span className={cn(chip, "bg-paper-2")}>This {kind === "subtask" ? "step" : kind} was deleted</span>
              <button type="button" onClick={onUnlink} className={cn(chip, "hover:bg-paper-2 hover:text-ink")}>Keep as a line</button>
            </>
          ) : !block.ref ? (
            <span className={cn(chip, "bg-paper-2 font-medium")}>
              {saving ? "Saving…" : block.body.trim() ? "Press Enter to add it" : kind === "subtask" ? "A step of the task above"
                : kind === "event" ? "An event on your calendar" : kind === "reminder" ? "Pipsphere reminds you" : "A task for Today and Pipsphere"}</span>
          ) : item && (
            <>
              {kind !== "subtask" && (
                <button type="button" aria-haspopup="dialog" aria-expanded={when} onClick={() => setWhen((w) => !w)}
                  onMouseDown={(e) => e.preventDefault()} title="Change the day and time"
                  className={cn(chip, "bg-paper-2 text-ink-2 hover:bg-line")}>
                  {kind === "reminder" ? <Bell size={14} aria-hidden /> : <CalendarDays size={14} aria-hidden />}
                  {item.date ? dayLabel(item.date) : "No day"}
                  {item.hhmm ? <span className="tabular">{kind === "event" && item.minutes
                    ? `${fmtTime(item.hhmm)} – ${fmtTime(addMin(item.hhmm, item.minutes))}` : fmtTime(item.hhmm)}</span>
                    : kind === "event" ? <span>· all day</span> : null}
                </button>)}
              {kind === "subtask" && (
                <button type="button" onClick={() => setWhen((w) => !w)} onMouseDown={(e) => e.preventDefault()} title="How long it takes"
                  className={cn(chip, "bg-paper-2 text-ink-2 hover:bg-line")}><Clock size={14} aria-hidden />{item.minutes ?? 10} min</button>)}
              {left && <span className={cn(chip, left.late ? "bg-today-soft text-today" : "bg-paper-2 text-ink-2")}>{left.text}</span>}
              {(item.priority ?? 0) > 0 && <span className={cn(chip, "bg-today-soft text-today")}><Flag size={14} aria-hidden />Important</span>}
              {subtasks && subtasks.total > 0 && (
                <span className={cn(chip, "bg-paper-2 text-ink-2")} title="Subtasks done">
                  <ListChecks size={14} aria-hidden /><span className="tabular">{subtasks.done}/{subtasks.total}</span></span>)}
              {item.location && <span className={cn(chip, "bg-paper-2 text-ink-2")}><MapPin size={14} aria-hidden />{item.location}</span>}
              {item.folder && <span className={cn(chip, "bg-tint-event text-tint-event-ink")}><Folder size={14} aria-hidden />{item.folder}</span>}
              {onOpen && (
                <button type="button" onClick={onOpen} title={`Open in ${kind === "event" ? "Calendar" : kind === "reminder" ? "Reminders" : "Tasks"}`}
                  aria-label={`Open ${item.title ?? block.body}`}
                  className={cn(chip, "opacity-0 transition-opacity hover:bg-paper-2 hover:text-ink group-hover:opacity-100 focus-visible:opacity-100")}>
                  <ArrowUpRight size={15} aria-hidden /></button>)}
            </>
          )}
        </div>
        {when && item && <When block={block} item={item} onClose={() => setWhen(false)} onSave={onSave} />}
      </div>
    </div>
  );
}
