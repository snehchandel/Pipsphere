import { ArrowUpRight, ChevronLeft, ChevronRight, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalItem, DayItems, MadeItem, Tag } from "../api/types";
import { MadeNotice } from "../components/MadeNotice";
import { CalendarCreate } from "../components/CalendarCreate";
import { TagEditor } from "../components/TaskPanel";
import { KindMark, TimeGrid } from "../components/TimeGrid";
import type { CalChange } from "../components/TimeGrid";
import { Button } from "../components/ui/button";
import { Pill, PILL_OF_KIND } from "../components/ui/pill";
import { Badge, Card, Input, Label, Textarea } from "../components/ui/primitives";
import { homeOf, hrefOf } from "../lib/links";
import { cn, todayIso } from "../lib/utils";
import { TagChips } from "./TasksView";

type Mode = "month" | "week" | "3day" | "day";
const KIND = ["Task", "Reminder", "Alarm", "From meeting", "Event"];

function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** The page title: "December 2026", "Dec 7 – 13", "Dec 30 – Jan 1", or "Monday, Dec 7". */
function rangeTitle(mode: Mode, anchor: string, start: string, count: number): string {
  const d = (iso: string) => new Date(`${iso}T12:00:00`);
  if (mode === "month") return d(anchor).toLocaleDateString([], { month: "long", year: "numeric" });
  if (mode === "day") return d(anchor).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
  const a = d(start), b = d(addDays(start, count - 1));
  const left = a.toLocaleDateString([], { month: "short", day: "numeric" });
  const right = a.getMonth() === b.getMonth() ? String(b.getDate()) : b.toLocaleDateString([], { month: "short", day: "numeric" });
  return `${left} – ${right}`;
}

function rangeFor(mode: Mode, anchor: string): [string, number] {
  const d = new Date(`${anchor}T12:00:00`);
  if (mode === "day") return [anchor, 1];
  if (mode === "3day") return [anchor, 3];
  if (mode === "week") return [addDays(anchor, -((d.getDay() + 6) % 7)), 7];
  const first = `${anchor.slice(0, 8)}01`;
  const lead = (new Date(`${first}T12:00:00`).getDay() + 6) % 7;
  return [addDays(first, -lead), 42];
}

/* The editor sits at the top of the sticky side panel, right next to the grid (on narrow windows it floats over the
   bottom of the screen), so the block being edited stays in view: no scrolling away from the calendar. */
/* An action item from a meeting that has a date but no decision yet: move its date, or make it a task, a reminder
   or a parked tangent, or dismiss it - right here on the calendar. */
function MeetingItemEditor({ item, date, onDone, onMade }: { item: CalItem; date: string; onDone: () => void;
  onMade: (made: MadeItem[]) => void }) {
  const { run } = useLive();
  const nav = useNavigate();
  const [d, setD] = useState(date);
  const [t, setT] = useState(item.hhmm);
  const mid = item.meeting_id ?? "";
  const idx = item.index ?? 0;
  const make = async (as: "task" | "reminder" | "park") => {
    const r = await run(() => api.convertActions(mid, [{ index: idx, as, date: d, ...(t ? { time: t } : {}) }]));
    onMade(r?.made ?? []);
    onDone();
  };
  return (
    <section aria-label={`Decide ${item.title}`} className="rounded-[14px] border border-dashed border-line-strong bg-paper-2 p-4
      max-xl:fixed max-xl:inset-x-4 max-xl:bottom-4 max-xl:z-40 max-xl:mx-auto max-xl:max-w-lg max-xl:shadow-xl">
      <div className="mb-1 flex items-center gap-2">
        <p className="text-xs font-semibold text-muted">From a meeting</p>
        {item.mine ? <Badge tone="ok">yours</Badge> : item.owner ? <Badge>{item.owner}</Badge> : <Badge>no owner</Badge>}
        <Button size="icon" variant="ghost" className="ml-auto -mr-2 -mt-1 h-7 w-7" aria-label="Close" onClick={onDone}>
          <X size={15} aria-hidden /></Button>
      </div>
      <p className="mb-1 break-words font-semibold leading-snug">{item.title}</p>
      <p className="mb-3 text-xs text-muted">{item.meeting}{item.exact === false ? " · approximate date" : ""}</p>
      <div className="grid grid-cols-2 gap-2">
        <div><Label htmlFor="mi-date">Date</Label><Input id="mi-date" type="date" value={d} onChange={(e) => setD(e.target.value)} /></div>
        <div><Label htmlFor="mi-time">Time (optional)</Label><Input id="mi-time" type="time" value={t} onChange={(e) => setT(e.target.value)} /></div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" variant="primary" onClick={() => void make("task")}>Make task</Button>
        <Button size="sm" onClick={() => void make("reminder")}>Make reminder</Button>
        <Button size="sm" onClick={() => void make("park")}>Park</Button>
        {(d !== date || t !== item.hhmm) && <Button size="sm" variant="ghost" onClick={async () => {
          await run(() => api.patchAction(mid, idx, { due_date: d, due_time: t })); onDone(); }}>Just move it</Button>}
      </div>
      <div className="mt-2 flex gap-2 border-t border-line pt-2">
        <Button size="sm" variant="ghost" onClick={async () => { await run(() => api.patchAction(mid, idx, { status: "dismissed" })); onDone(); }}>
          Not for me</Button>
        <Button size="sm" variant="ghost" className="ml-auto" onClick={() => nav(hrefOf(item))}>Open the meeting</Button>
      </div>
    </section>
  );
}

function ItemEditor({ item, date, onDone }: { item: CalItem; date: string; onDone: () => void }) {
  const { run } = useLive();
  const nav = useNavigate();
  const [d, setD] = useState(date);
  const [t, setT] = useState(item.hhmm);
  const [note, setNote] = useState(item.note ?? "");
  const startTags = (item.tags ?? []).map((x) => x.name);
  const [tags, setTags] = useState<string[]>(startTags);
  const [allTags, setAllTags] = useState<Tag[]>([]);
  useEffect(() => { api.tags().then((r) => setAllTags(r.tags)).catch(() => undefined); }, []);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onDone(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onDone]);
  const save = async () => {
    const n = note.trim() !== (item.note ?? "").trim() ? { note: note.trim() } : {};
    if (item.kind === 0) await run(() => api.patchTask(item.id, { target_date: d, start_hhmm: t, ...n }));
    else if (item.kind === 1) await run(() => api.patchReminder(item.id, { due_local: `${d}T${t || "09:00"}`, ...n }));
    if (tags.join("\u0001") !== startTags.join("\u0001"))
      await run(() => api.setItemTags(item.kind === 0 ? "task" : "reminder", item.id, tags));
    onDone();
  };
  const remove = async () => {
    await run(() => (item.kind === 0 ? api.deleteTask(item.id) : api.deleteReminder(item.id)));
    onDone();
  };
  const mark = async (done: boolean) => {
    if (item.kind === 0 && item.recurring) await run(() => api.occurTask(item.id, date, done));
    else if (item.kind === 0) await run(() => api.patchTask(item.id, { status: done ? "COMPLETED" : "SCHEDULED" }));
    else await run(() => api.patchReminder(item.id, { done }));
    onDone();
  };
  return (
    <section aria-label={`Edit ${item.title}`} className="rounded-[14px] bg-paper-2 p-4
      max-xl:fixed max-xl:inset-x-4 max-xl:bottom-4 max-xl:z-40 max-xl:mx-auto max-xl:max-w-lg max-xl:bg-surface max-xl:shadow-xl">
      <div className="mb-1 flex items-center gap-2">
        <p className="text-xs font-semibold text-muted">Editing</p>
        <Pill kind={PILL_OF_KIND[item.kind] ?? "neutral"}>{KIND[item.kind]}</Pill>
        {(item.kind === 0 || item.kind === 1) && <button type="button" onClick={() => nav(hrefOf(item, date))}
          className="inline-flex items-center gap-0.5 text-xs font-semibold text-ink-2 hover:underline">
          Open in {homeOf(item.kind)} <ArrowUpRight size={12} aria-hidden /></button>}
        <Button size="icon" variant="ghost" className="ml-auto -mr-2 -mt-1 h-7 w-7" aria-label="Close editor" title="Close (Esc)"
          onClick={onDone}><X size={15} aria-hidden /></Button>
      </div>
      <p className="mb-1 break-words font-semibold leading-snug">{item.title}</p>
      <p className="tabular mb-3 text-xs text-muted">
        {new Date(`${date}T12:00:00`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}
        {item.hhmm ? ` · ${item.hhmm}` : " · anytime"}{item.kind !== 2 ? ` · ${item.duration_min} min` : ""}</p>
      {item.kind === 4 ? (
        <p className="text-sm text-muted">From your phone calendar. Edit it there. PIP reads it back on the next sync.</p>
      ) : item.kind === 2 ? (
        <div className="flex items-center justify-between gap-2 text-sm text-muted">
          <span>{item.recurring ? "Weekly alarm" : "Alarm"} at <span className="tabular">{item.hhmm}</span></span>
          <Button size="sm" onClick={() => nav(hrefOf(item))}>Edit in Alarms</Button></div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2">
            <div><Label htmlFor="ed-date">Date</Label><Input id="ed-date" type="date" value={d} onChange={(e) => setD(e.target.value)} /></div>
            <div><Label htmlFor="ed-time" title={item.kind === 0 ? "Blank = anytime" : undefined}>Time</Label>
              <Input id="ed-time" type="time" value={t} onChange={(e) => setT(e.target.value)} /></div>
          </div>
          <Label htmlFor="ed-note" className="mt-3 block">Note</Label>
          <Textarea id="ed-note" rows={3} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)}
            placeholder={item.kind === 1 ? "Details, what to bring…" : "Anything to remember about it"} />
          <Label htmlFor="ed-tags" className="mt-3 block">Tags</Label>
          <TagEditor id="ed-tags" value={tags} onChange={setTags} all={allTags} typedOnly />
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" variant="primary" onClick={() => void save()}>Save</Button>
            {item.kind === 0 && t && <Button size="sm" onClick={() => setT("")}>Make anytime</Button>}
            <Button size="sm" aria-label={item.done ? `Mark ${item.title} not done` : `Mark ${item.title} done`}
              onClick={() => void mark(!item.done)}>{item.done ? "Mark not done" : "Mark done"}</Button>
            <Button size="sm" variant="danger" className="ml-auto" aria-label={`Delete ${item.title}`} onClick={() => void remove()}>
              <Trash2 size={14} aria-hidden /> Delete</Button>
          </div>
        </>
      )}
    </section>
  );
}

export default function CalendarView() {
  const { state, run } = useLive();
  const nav = useNavigate();
  // ?date=YYYY-MM-DD&item=<id> (Today, a folder): show that day and open the item's editor
  const [params, setParams] = useSearchParams();
  const [wantItem, setWantItem] = useState(() => params.get("item"));
  // the view the user picked last (3 days at first: room for every name)
  const [mode, setModeState] = useState<Mode>(() => {
    const m = localStorage.getItem("pip.calendar.mode");
    return m === "month" || m === "week" || m === "3day" || m === "day" ? m : "3day";
  });
  const setMode = (m: Mode) => { setModeState(m); try { localStorage.setItem("pip.calendar.mode", m); } catch { /* not kept */ } };
  const [anchor, setAnchor] = useState(() => params.get("date") || todayIso());
  const [days, setDays] = useState<DayItems[]>([]);
  const [selected, setSelected] = useState(() => params.get("date") || todayIso());
  const [picked, setPicked] = useState<{ item: CalItem; date: string } | null>(null);
  const [made, setMade] = useState<MadeItem[]>([]);  // what a meeting item just became: confirmed in the side panel
  const closeMade = useCallback(() => setMade([]), []);
  // the New panel's day and time (a click on a day or an empty hour fills them in)
  const [newDate, setNewDate] = useState(() => params.get("date") || todayIso());
  const [time, setTime] = useState("");
  const [showDone, setShowDone] = useState(false);
  const [others, setOthers] = useState(false);
  const [start, count] = rangeFor(mode, anchor);

  const load = useCallback(() => api.calendar(start, count, others).then(setDays).catch(() => undefined), [start, count, others]);
  useEffect(() => { void load(); }, [load, state?.revision]);
  if (wantItem && days.length) {
    const d = days.find((x) => x.items.some((i) => i.id === wantItem));
    setWantItem(null);
    if (d) setPicked({ item: d.items.find((i) => i.id === wantItem) as CalItem, date: d.date });
  }
  useEffect(() => {
    if (params.has("date") || params.has("item")) setParams({}, { replace: true });  // read once, at the start
  }, [params, setParams]);

  const step = mode === "month" ? 30 : mode === "week" ? 7 : mode === "3day" ? 3 : 1;
  const change = async ({ item, date, hhmm, minutes, resized }: CalChange) => {
    // optimistic: move the block right away, then save (Outlook-style drag)
    setDays((ds) => ds.map((d) => ({ ...d, items: d.date === date
      ? [...d.items.filter((i) => i.id !== item.id), { ...item, hhmm, duration_min: item.kind === 0 ? minutes : item.duration_min }]
      : d.items.filter((i) => i.id !== item.id) })));
    if (item.kind === 0) {
      await run(() => api.patchTask(item.id, { target_date: date, start_hhmm: hhmm, ...(resized ? { block_min: minutes } : {}) }));
    } else if (item.kind === 1) {
      await run(() => api.patchReminder(item.id, { due_local: `${date}T${hhmm}` }));
    } else if (item.kind === 3 && item.meeting_id) {
      await run(() => api.patchAction(item.meeting_id ?? "", item.index ?? 0, { due_date: date, due_time: hhmm }));
    }
    pickDay(date);
    void load();
  };
  const pickDay = (d: string) => {
    setSelected(d);
    setNewDate(d);
    if (d < start || d >= addDays(start, count)) setAnchor(d);  // the day panel's arrows can leave the range shown
  };
  const closeEditor = useCallback(() => { setPicked(null); void load(); }, [load]);
  const setDone = async (item: CalItem, date: string, done: boolean) => {
    if (item.kind === 0 && item.recurring) await run(() => api.occurTask(item.id, date, done));
    else if (item.kind === 0) await run(() => api.patchTask(item.id, { status: done ? "COMPLETED" : "SCHEDULED" }));
    else if (item.kind === 1) await run(() => api.patchReminder(item.id, { done }));
    void load();
  };
  // follow the picked item through drags and reloads so the editor always shows where it is now
  const pickedDay = picked && days.find((d) => d.items.some((i) => i.id === picked.item.id));
  const editing = picked && (pickedDay
    ? { item: pickedDay.items.find((i) => i.id === picked.item.id) ?? picked.item, date: pickedDay.date } : picked);
  const sel = days.find((d) => d.date === selected);
  const offset = -new Date().getTimezoneOffset() / 60;
  const open = (sel?.items ?? []).filter((i) => !i.done);
  const done = (sel?.items ?? []).filter((i) => i.done);
  const row = (i: CalItem) => (
    <li key={i.id} className={cn("group flex items-start gap-3 rounded-[10px] px-2 py-2 hover:bg-paper-2",
      picked?.item.id === i.id && "bg-paper-2 ring-2 ring-ink")}>
      <span className="mt-0.5"><KindMark item={i} size={18}
        onToggle={i.kind === 0 || i.kind === 1 ? () => void setDone(i, selected, !i.done) : undefined} /></span>
      <button type="button" onClick={() => setPicked({ item: i, date: selected })} className="min-w-0 flex-1 text-left">
        <span className={cn("block text-[15px] font-medium leading-snug text-ink [overflow-wrap:anywhere]",
          i.done && "text-done line-through")}>{i.title}</span>
        <span className="mt-1 flex flex-wrap items-center gap-1.5 text-[13px] text-muted">
          <span className="tabular">{i.hhmm || "Anytime"}</span>
          <Pill kind={PILL_OF_KIND[i.kind] ?? "neutral"}>{KIND[i.kind]}</Pill>
          {i.recurring && <Pill kind="repeat" />}
          <TagChips tags={i.tags} />
        </span>
        {i.note && <span className="mt-1 line-clamp-2 block text-[13px] leading-snug text-muted">{i.note}</span>}
      </button>
      {i.kind !== 4 && <button type="button" onClick={() => nav(hrefOf(i, selected))} aria-label={`Open ${i.title} in ${homeOf(i.kind)}`}
        title={`Open in ${homeOf(i.kind)}`} className="grid h-7 w-7 shrink-0 place-items-center rounded-[8px] text-muted opacity-0
          transition-opacity hover:bg-surface hover:text-ink group-hover:opacity-100 focus-visible:opacity-100">
        <ArrowUpRight size={15} aria-hidden /></button>}
    </li>);
  return (
    <>
      <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[28px] font-bold leading-tight text-ink">{rangeTitle(mode, anchor, start, count)}</h1>
          <p className="mt-1 text-sm text-muted">
            {mode !== "month" && `${new Date(`${start}T12:00:00`).getFullYear()} · `}{state?.timezone ?? "Local time"} (UTC{offset >= 0 ? "+" : ""}{offset})</p>
        </div>
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Calendar range">
          <div role="radiogroup" aria-label="View" className="flex rounded-[10px] bg-paper-2 p-1">
            {(["month", "week", "3day", "day"] as Mode[]).map((m) => (
              <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => setMode(m)}
                className={cn("rounded-[8px] px-3 py-1 text-[13px] font-semibold",
                  mode === m ? "bg-surface text-ink shadow-card" : "text-muted hover:text-ink")}>
                {m === "3day" ? "3 days" : m[0].toUpperCase() + m.slice(1)}</button>))}
          </div>
          <div className="flex items-center gap-1">
            <Button size="icon" variant="ghost" aria-label="Previous" onClick={() => setAnchor(addDays(anchor, -step))}><ChevronLeft size={18} /></Button>
            <Button size="sm" onClick={() => { setAnchor(todayIso()); pickDay(todayIso()); }}>Today</Button>
            <Button size="icon" variant="ghost" aria-label="Next" onClick={() => setAnchor(addDays(anchor, step))}><ChevronRight size={18} /></Button>
          </div>
          <label className="flex items-center gap-1.5 text-xs text-muted" title="Action items from meetings that belong to other people">
            <input type="checkbox" aria-label="Show other people's action items from meetings" checked={others}
              onChange={(e) => setOthers(e.target.checked)} /> Others' meeting items</label>
        </div>
      </header>
      {/* Three parts, each with its own job: making something new (across the top, first), the calendar itself (the
          widest), and the chosen day's items to review and edit (beside the calendar, so an item being edited stays
          in view next to its card). */}
      <CalendarCreate date={newDate} time={time} onDate={(d) => { setNewDate(d); setSelected(d); if (d < start || d >= addDays(start, count)) setAnchor(d); }}
        onTime={setTime} onMade={() => { setTime(""); void load(); }} />
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_340px] xl:items-start">
        <Card aria-label="Calendar grid" className="min-w-0 p-4">
          {mode === "month" ? (
            <div>
              <div className="mb-1 grid grid-cols-7 gap-1.5">
                {days.slice(0, 7).map((d) => (
                  <p key={d.date} className="px-2 text-[13px] font-semibold text-muted">
                    {new Date(`${d.date}T12:00:00`).toLocaleDateString([], { weekday: "short" })}</p>))}
              </div>
              <div className="grid grid-cols-7 gap-1.5">
                {days.map((d) => {
                  const dt = new Date(`${d.date}T12:00:00`);
                  const out = d.date.slice(0, 7) !== anchor.slice(0, 7);
                  const today = d.date === todayIso();
                  return (
                    <button key={d.date} onClick={() => pickDay(d.date)} onDoubleClick={() => { setAnchor(d.date); setMode("day"); }}
                      aria-pressed={selected === d.date} aria-label={`${dt.toDateString()}, ${d.items.length} items`}
                      className={cn("min-h-28 rounded-[12px] p-2 text-left align-top transition-colors",
                        selected === d.date ? "bg-paper-2 ring-2 ring-ink" : "hover:bg-paper-2", out && "opacity-40")}>
                      <span className={cn("tabular inline-grid h-7 min-w-7 place-items-center rounded-full px-1 text-[14px] font-bold",
                        today ? "bg-today text-on-today" : "text-ink")}>{dt.getDate()}</span>
                      <span className="mt-1 block space-y-1">
                        {d.items.slice(0, 3).map((i) => (
                          <span key={i.id} title={i.title} className="flex min-w-0 items-center gap-1.5 text-[12px] leading-5">
                            <KindMark item={i} size={12} />
                            <span className={cn("min-w-0 flex-1 truncate font-medium", i.done && "text-done line-through")}>{i.title}</span>
                          </span>))}
                        {d.items.length > 3 && <span className="block text-xs font-semibold text-muted">+{d.items.length - 3} more</span>}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : (
            <TimeGrid days={days} selectedId={picked?.item.id ?? null}
              onSelect={(item, date) => { setPicked({ item, date }); pickDay(date); }} onChange={(c) => void change(c)}
              onToggle={(item, date) => void setDone(item, date, !item.done)}
              onSlot={(date, hhmm) => { pickDay(date); setTime(hhmm); setPicked(null);
                window.setTimeout(() => document.getElementById("cal-title")?.focus(), 20); }} />
          )}
        </Card>
        <aside aria-label="Day details" className="min-w-0 xl:sticky xl:top-20 xl:max-h-[calc(100vh-6rem)] xl:overflow-y-auto">
          <Card aria-label="Selected day" className="p-4">
            <div className="mb-1 flex items-center gap-1">
              <Button size="icon" variant="ghost" aria-label="Previous day" onClick={() => pickDay(addDays(selected, -1))}>
                <ChevronLeft size={18} aria-hidden /></Button>
              <h2 className="min-w-0 flex-1 text-center text-lg font-bold leading-tight">
                {selected === todayIso() ? "Today" : new Date(`${selected}T12:00:00`).toLocaleDateString([], { weekday: "long" })}
                <span className="block text-[13px] font-semibold text-muted">
                  {new Date(`${selected}T12:00:00`).toLocaleDateString([], { month: "long", day: "numeric" })}</span></h2>
              <Button size="icon" variant="ghost" aria-label="Next day" onClick={() => pickDay(addDays(selected, 1))}>
                <ChevronRight size={18} aria-hidden /></Button>
            </div>
            {/* what is on the day, at a glance: one pill per kind with what is still open */}
            <div className="mb-3 flex flex-wrap justify-center gap-1.5">
              {[0, 1, 2, 3, 4].map((k) => {
                const n = open.filter((i) => i.kind === k).length;
                return n ? <Pill key={k} kind={PILL_OF_KIND[k] ?? "neutral"}>{n} {["task", "reminder", "alarm", "to decide", "event"][k]}{n === 1 || k === 3 ? "" : "s"}</Pill> : null;
              })}
              {open.length === 0 && <span className="text-[13px] text-muted">{done.length ? "All done." : "Nothing planned."}</span>}
            </div>
            {editing && (editing.item.kind === 3
              ? <MeetingItemEditor key={`${editing.item.id}|${editing.date}|${editing.item.hhmm}`} item={editing.item}
                  date={editing.date} onDone={closeEditor} onMade={setMade} />
              : <ItemEditor key={`${editing.item.id}|${editing.date}|${editing.item.hhmm}`} item={editing.item}
                  date={editing.date} onDone={closeEditor} />)}
            {!editing && <MadeNotice made={made} onClose={closeMade} link={made.some((m) => m.as === "park")} />}
            <ul className={cn("-mx-1 space-y-0.5 px-1", editing && "mt-3")} aria-label="Items on this day">
              {open.map((i) => row(i))}
            </ul>
            {done.length > 0 && (
              <div className="mt-2">
                <button type="button" aria-expanded={showDone} onClick={() => setShowDone((v) => !v)}
                  className="px-2 text-[13px] font-semibold text-muted hover:text-ink">
                  {showDone ? "Hide" : "Show"} done ({done.length})</button>
                {showDone && <ul className="-mx-1 mt-1 space-y-0.5 px-1" aria-label="Done on this day">{done.map((i) => row(i))}</ul>}
              </div>)}
            <p className="mt-4 text-xs leading-relaxed text-muted">Click a card or a name to edit it here. Drag a card to move it;
              drag a task's top or bottom edge to change its length. Dashed cards are meeting items not decided yet.</p>
          </Card>
        </aside>
      </div>
    </>
  );
}
