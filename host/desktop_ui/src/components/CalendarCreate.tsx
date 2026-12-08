import { AlarmClock, Bell, Flag, Plus, SquareCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Tag } from "../api/types";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { TagEditor } from "./TaskPanel";
import { Input, Select } from "./ui/primitives";

/* The calendar's own "new item" panel, apart from the grid and from the day's list: what it is (task, reminder,
   alarm), the name, the day and the time, and for a task how long it takes on the calendar and whether it is
   important. A task or a reminder can carry a note and tags (existing tags are offered as you type). Clicking an empty hour in the grid fills in the day and the time and puts the cursor in the name. */

type NewKind = "task" | "reminder" | "alarm";
const KINDS: { key: NewKind; label: string; icon: typeof SquareCheck; on: string }[] = [
  { key: "task", label: "Task", icon: SquareCheck, on: "bg-tint-task text-tint-task-ink" },
  { key: "reminder", label: "Reminder", icon: Bell, on: "bg-tint-reminder text-tint-reminder-ink" },
  { key: "alarm", label: "Alarm", icon: AlarmClock, on: "bg-tint-alarm text-tint-alarm-ink" },
];
const LENGTHS = [15, 30, 45, 60, 90, 120];

export function CalendarCreate({ date, time, onDate, onTime, onMade }: {
  date: string; time: string; onDate: (d: string) => void; onTime: (t: string) => void; onMade: () => void;
}) {
  const { run } = useLive();
  const [kind, setKind] = useState<NewKind>("task");
  const [title, setTitle] = useState("");
  const [minutes, setMinutes] = useState(0);  // 0 = the task's steps decide
  const [important, setImportant] = useState(false);
  const [note, setNote] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [allTags, setAllTags] = useState<Tag[]>([]);
  useEffect(() => { api.tags().then((r) => setAllTags(r.tags)).catch(() => undefined); }, []);
  const extras = kind !== "alarm";
  const needsTime = kind === "alarm" && !time;
  const can = !!title.trim() && !!date && !needsTime;
  const add = async () => {
    if (!can) return;
    const name = title.trim();
    const more = { ...(note.trim() ? { note: note.trim() } : {}), ...(tags.length ? { tags } : {}) };
    const r = await run(() => kind === "task"
      ? api.newTask({ title: name, target_date: date, start_hhmm: time || null, priority: important ? 1 : 0,
        ...(minutes ? { block_min: minutes } : {}), ...more })
      : kind === "reminder" ? api.addReminder(name, `${date}T${time || "09:00"}`, more)
        : api.createAlarm({ title: name, local_hhmm: time, fire_date: date }));
    if (r !== undefined) {
      setTitle("");
      setImportant(false);
      setNote("");
      if (tags.some((t) => !allTags.some((a) => a.name.toLowerCase() === t.toLowerCase())))
        api.tags().then((x) => setAllTags(x.tags)).catch(() => undefined);
      setTags([]);
      onMade();
    }
  };
  return (
    <section aria-label="New item" className="mb-4 rounded-[var(--radius-card)] bg-surface px-5 py-4 shadow-card">
      <form className="flex flex-wrap items-end gap-3" aria-label="Add to the calendar" onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <div>
          <p className="mb-1 text-[13px] font-semibold text-ink-2">New</p>
          <div role="radiogroup" aria-label="Item type" className="flex rounded-[10px] bg-paper-2 p-1">
            {KINDS.map((k) => (
              <button key={k.key} type="button" role="radio" aria-checked={kind === k.key} onClick={() => setKind(k.key)}
                className={cn("flex items-center gap-1.5 rounded-[8px] px-2.5 py-1 text-[13px] font-semibold",
                  kind === k.key ? k.on : "text-muted hover:text-ink")}>
                <k.icon size={14} aria-hidden /> {k.label}</button>))}
          </div>
        </div>
        <label className="min-w-44 flex-1">
          <span className="mb-1 block text-[13px] font-semibold text-ink-2">Name</span>
          <Input id="cal-title" aria-label="Title" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)}
            placeholder={kind === "alarm" ? "Wake up, leave for the bus…" : time ? `What at ${time}?` : "What? (no time = anytime)"} />
        </label>
        <label>
          <span className="mb-1 block text-[13px] font-semibold text-ink-2">Day</span>
          <Input type="date" aria-label="Day" value={date} onChange={(e) => e.target.value && onDate(e.target.value)} className="w-36" />
        </label>
        <label>
          <span className="mb-1 block text-[13px] font-semibold text-ink-2">Time</span>
          <Input type="time" aria-label="Time" value={time} onChange={(e) => onTime(e.target.value)} className="w-28" />
        </label>
        {kind === "task" && (
          <>
            <label>
              <span className="mb-1 block text-[13px] font-semibold text-ink-2">Length</span>
              <Select aria-label="Length" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} className="w-28">
                <option value={0}>Its steps</option>
                {LENGTHS.map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${m / 60} h`}</option>)}
              </Select>
            </label>
            <Button type="button" size="icon" variant={important ? "primary" : "outline"} aria-pressed={important}
              aria-label="Important" title={important ? "Important (click to unmark)" : "Mark important"}
              className={cn("h-10 w-10", important && "bg-today text-on-today hover:bg-today")} onClick={() => setImportant((v) => !v)}>
              <Flag size={16} aria-hidden /></Button>
          </>
        )}
        <Button type="submit" variant="primary" disabled={!can}><Plus size={16} aria-hidden /> Add</Button>
        {extras && (
          <div className="flex w-full flex-wrap items-start gap-3">
            <label className="min-w-56 flex-[2]">
              <span className="mb-1 block text-[13px] font-semibold text-ink-2">Note</span>
              <Input aria-label="Note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)}
                placeholder={kind === "reminder" ? "Details, what to bring… (optional)" : "Anything to remember about it (optional)"} />
            </label>
            <div className="min-w-56 flex-1">
              <label htmlFor="cal-tags" className="mb-1 block text-[13px] font-semibold text-ink-2">Tags</label>
              <TagEditor id="cal-tags" value={tags} onChange={setTags} all={allTags} typedOnly />
            </div>
          </div>)}
      </form>
      <p className="mt-2 text-xs text-muted">
        {needsTime ? "An alarm needs a time." : "Or click an empty hour in the calendar. A new task gets small steps from AI on its own."}</p>
    </section>
  );
}
