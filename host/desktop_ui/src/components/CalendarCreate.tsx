import { AlarmClock, Bell, CalendarDays, Flag, MapPin, Plus, SquareCheck, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Tag } from "../api/types";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { TagEditor } from "./TaskPanel";
import { Input, Select, Textarea } from "./ui/primitives";

/* Making something new, the same way on the Calendar, Tasks and Reminders: a bar floating at the bottom of the page
   (Event, Task, Reminder, Alarm) and a "New" panel on the right with the name, the day, the time and what the
   kind needs. Clicking an empty hour in the calendar fills in the day and time. */

export type NewKind = "event" | "task" | "reminder" | "alarm";
export const NEW_KINDS: { key: NewKind; label: string; icon: typeof SquareCheck; on: string }[] = [
  { key: "event", label: "Event", icon: CalendarDays, on: "bg-tint-event text-tint-event-ink" },
  { key: "task", label: "Task", icon: SquareCheck, on: "bg-tint-task text-tint-task-ink" },
  { key: "reminder", label: "Reminder", icon: Bell, on: "bg-tint-reminder text-tint-reminder-ink" },
  { key: "alarm", label: "Alarm", icon: AlarmClock, on: "bg-tint-alarm text-tint-alarm-ink" },
];
const LENGTHS = [15, 30, 45, 60, 90, 120, 180];
const LAST_KIND = "pip.new.kind";

export function lastKind(fallback: NewKind = "task"): NewKind {
  try {
    const k = localStorage.getItem(LAST_KIND);
    return NEW_KINDS.some((x) => x.key === k) ? (k as NewKind) : fallback;
  } catch { return fallback; }
}

/** The bar at the bottom of a page: one button per kind, the page's own kinds first. */
export function CreateBar({ onPick, kinds = ["event", "task", "reminder", "alarm"], active }: {
  onPick: (k: NewKind) => void; kinds?: NewKind[]; active?: NewKind | null;
}) {
  const btn = "flex h-10 items-center gap-1.5 rounded-full px-3.5 text-sm font-semibold transition-colors";
  return (
    <div className="pointer-events-none sticky bottom-4 z-30 mt-4 flex justify-center px-2">
      <div role="toolbar" aria-label="Make something new"
        className="pointer-events-auto flex max-w-full items-center gap-0.5 overflow-x-auto rounded-full bg-surface p-1 shadow-raised ring-1 ring-line">
        <span className="flex items-center gap-1 pl-3 pr-1.5 text-sm font-bold text-ink"><Plus size={16} aria-hidden />New</span>
        {kinds.map((key) => {
          const k = NEW_KINDS.find((x) => x.key === key);
          if (!k) return null;
          return (
            <button key={k.key} type="button" aria-pressed={active === k.key} aria-label={`New ${k.label.toLowerCase()}`}
              onClick={() => onPick(k.key)}
              className={cn(btn, active === k.key ? k.on : "text-ink-2 hover:bg-paper-2 hover:text-ink")}>
              <k.icon size={16} aria-hidden />{k.label}</button>);
        })}
      </div>
    </div>
  );
}

/** The "New" panel: what it is, the name, day and time, and what that kind needs. */
export function NewItemPanel({ kind, onKind, date, time, onDate, onTime, onMade, onClose, kinds }: {
  kind: NewKind; onKind: (k: NewKind) => void; date: string; time: string; onDate: (d: string) => void;
  onTime: (t: string) => void; onMade: () => void; onClose: () => void; kinds?: NewKind[];
}) {
  const { run } = useLive();
  const [title, setTitle] = useState("");
  const [minutes, setMinutes] = useState(0);  // 0 = a task's steps decide; an event is an hour
  const [important, setImportant] = useState(false);
  const [note, setNote] = useState("");
  const [place, setPlace] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [allTags, setAllTags] = useState<Tag[]>([]);
  useEffect(() => { api.tags().then((r) => setAllTags(r.tags)).catch(() => undefined); }, []);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  const pick = (k: NewKind) => { try { localStorage.setItem(LAST_KIND, k); } catch { /* not kept */ } onKind(k); };
  const needsTime = kind === "alarm" && !time;
  const can = !!title.trim() && !!date && !needsTime;
  const add = async () => {
    if (!can) return;
    const name = title.trim();
    const more = { ...(note.trim() ? { note: note.trim() } : {}), ...(tags.length ? { tags } : {}) };
    const r = await run(() => kind === "task"
      ? api.newTask({ title: name, target_date: date, start_hhmm: time || null, priority: important ? 1 : 0,
        ...(minutes ? { block_min: minutes } : {}), ...more })
      : kind === "event" ? api.createEvent({ title: name, date, time, minutes: minutes || 60,
        ...(place.trim() ? { location: place.trim() } : {}), ...more })
        : kind === "reminder" ? api.addReminder(name, `${date}T${time || "09:00"}`, more)
          : api.createAlarm({ title: name, local_hhmm: time, fire_date: date }));
    if (r !== undefined) {
      setTitle(""); setImportant(false); setNote(""); setPlace("");
      if (tags.some((t) => !allTags.some((a) => a.name.toLowerCase() === t.toLowerCase())))
        api.tags().then((x) => setAllTags(x.tags)).catch(() => undefined);
      setTags([]);
      onMade();
    }
  };
  const field = "mb-1 block text-xs font-semibold text-ink-2";
  const shown = NEW_KINDS.filter((k) => !kinds || kinds.includes(k.key));
  return (
    <section aria-label="New item" className="rounded-[14px] bg-paper-2 p-4">
      <div className="mb-3 flex items-center gap-2">
        <h2 className="text-lg font-bold text-ink">New {NEW_KINDS.find((k) => k.key === kind)?.label.toLowerCase()}</h2>
        <Button size="icon" variant="ghost" className="ml-auto -mr-2 h-8 w-8" aria-label="Close the new item" title="Close (Esc)"
          onClick={onClose}><X size={16} aria-hidden /></Button>
      </div>
      <form aria-label="Add to the calendar" className="space-y-3" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <div role="radiogroup" aria-label="Item type" className="grid grid-cols-4 gap-1 rounded-[12px] bg-surface p-1">
          {shown.map((k) => (
            <button key={k.key} type="button" role="radio" aria-checked={kind === k.key} onClick={() => pick(k.key)}
              className={cn("flex flex-col items-center gap-0.5 rounded-[9px] px-1 py-1.5 text-xs font-semibold",
                kind === k.key ? k.on : "text-muted hover:bg-paper-2 hover:text-ink")}>
              <k.icon size={15} aria-hidden />{k.label}</button>))}
        </div>
        <label className="block">
          <span className={field}>Name</span>
          <Input id="cal-title" aria-label="Title" autoFocus value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)}
            placeholder={kind === "alarm" ? "Wake up, leave for the bus…" : kind === "event" ? "Dinner with Sam, dentist…"
              : time ? `What at ${time}?` : "What? (no time = anytime)"} />
        </label>
        <div className="grid grid-cols-2 gap-2">
          <label><span className={field}>Day</span>
            <Input type="date" aria-label="Day" value={date} onChange={(e) => e.target.value && onDate(e.target.value)} /></label>
          <label><span className={field}>{kind === "event" ? "Starts (blank = all day)" : "Time"}</span>
            <Input type="time" aria-label="Time" value={time} onChange={(e) => onTime(e.target.value)} /></label>
        </div>
        {(kind === "task" || (kind === "event" && time)) && (
          <div className="flex items-end gap-2">
            <label className="flex-1"><span className={field}>Length</span>
              <Select aria-label="Length" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
                <option value={0}>{kind === "task" ? "Its steps" : "1 h"}</option>
                {LENGTHS.map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} h`}</option>)}
              </Select></label>
            {kind === "task" && (
              <Button type="button" size="icon" variant={important ? "primary" : "outline"} aria-pressed={important}
                aria-label="Important" title={important ? "Important (click to unmark)" : "Mark important"}
                className={cn("h-10 w-10", important && "bg-today text-on-today hover:bg-today")} onClick={() => setImportant((v) => !v)}>
                <Flag size={16} aria-hidden /></Button>)}
          </div>)}
        {kind === "event" && (
          <label className="block"><span className={field}>Where</span>
            <span className="relative block">
              <MapPin size={14} aria-hidden className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
              <Input aria-label="Where" value={place} maxLength={200} onChange={(e) => setPlace(e.target.value)} className="pl-8"
                placeholder="Optional" /></span></label>)}
        {kind !== "alarm" && (
          <>
            <label className="block"><span className={field}>Note</span>
              <Textarea aria-label="Note" rows={3} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)}
                placeholder={kind === "reminder" ? "Details, what to bring… (optional)" : "Anything to remember about it (optional)"} /></label>
            <div>
              <label htmlFor="cal-tags" className={field}>Tags</label>
              <TagEditor id="cal-tags" value={tags} onChange={setTags} all={allTags} />
            </div>
          </>)}
        <Button type="submit" variant="primary" className="w-full" disabled={!can}><Plus size={16} aria-hidden />
          Add {NEW_KINDS.find((k) => k.key === kind)?.label.toLowerCase()}</Button>
        <p className="text-xs text-muted">
          {needsTime ? "An alarm needs a time." : kind === "event" ? "Events made here go to your phone with the calendar export."
            : kind === "task" ? "A new task gets small steps from AI on its own." : "Or click an empty hour in the calendar."}</p>
      </form>
    </section>
  );
}
