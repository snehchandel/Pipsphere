import { ArrowUpRight, Check, ChevronDown, ChevronLeft, ChevronRight, Filter, MapPin, Minus, PanelRightClose,
  PanelRightOpen, Plus, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalItem, DayItems, MadeItem, Tag } from "../api/types";
import { MadeNotice } from "../components/MadeNotice";
import { CreateBar, lastKind, NewItemPanel, type NewKind } from "../components/CalendarCreate";
import { TagEditor } from "../components/TaskPanel";
import { HOUR_MAX, HOUR_MIN, HOUR_PX, KindMark, TimeGrid } from "../components/TimeGrid";
import type { CalChange } from "../components/TimeGrid";
import { Button } from "../components/ui/button";
import { Pill, PILL_OF_KIND } from "../components/ui/pill";
import { Badge, Card, Input, Label, Select, Textarea } from "../components/ui/primitives";
import { homeOf, hrefOf, meetingHref } from "../lib/links";
import { cn, todayIso } from "../lib/utils";
import { TagChips } from "./TasksView";

/* The view: one day, 2-6 days, a week, 2-6 weeks (as a month-style grid) or a month. Kept as "day", "days-3",
   "week", "weeks-2", "month". */
type Mode = string;
const DAYS_N = [2, 3, 4, 5, 6];
const WEEKS_N = [2, 3, 4, 6];
const KIND = ["Task", "Reminder", "Alarm", "From meeting", "Event"];
const nOf = (m: Mode) => Number(m.split("-")[1] ?? 1);
const isGrid = (m: Mode) => m === "month" || m.startsWith("weeks-");  // day cells, not hours
function validMode(m: string | null): Mode | null {
  if (!m) return null;
  if (m === "3day") return "days-3";
  if (m === "day" || m === "week" || m === "month") return m;
  if (m.startsWith("days-") && DAYS_N.includes(nOf(m))) return m;
  if (m.startsWith("weeks-") && WEEKS_N.includes(nOf(m))) return m;
  return null;
}
function modeLabel(m: Mode): string {
  if (m.startsWith("days-")) return `${nOf(m)} days`;
  if (m.startsWith("weeks-")) return `${nOf(m)} weeks`;
  return m[0].toUpperCase() + m.slice(1);
}

function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
const monday = (iso: string) => addDays(iso, -((new Date(`${iso}T12:00:00`).getDay() + 6) % 7));

/** ISO week number (weeks start on Monday, week 1 holds the year's first Thursday). */
function weekNo(iso: string): number {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + 3 - ((d.getDay() + 6) % 7));
  const jan4 = new Date(d.getFullYear(), 0, 4, 12);
  return 1 + Math.round(((d.getTime() - jan4.getTime()) / 86400000 - 3 + ((jan4.getDay() + 6) % 7)) / 7);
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
  if (mode === "day") return [anchor, 1];
  if (mode.startsWith("days-")) return [anchor, nOf(mode)];
  if (mode === "week") return [monday(anchor), 7];
  if (mode.startsWith("weeks-")) return [monday(anchor), 7 * nOf(mode)];
  const first = `${anchor.slice(0, 8)}01`;
  return [monday(first), 42];
}

function stepFrom(mode: Mode, anchor: string, dir: number): string {
  if (mode === "month") {
    const d = new Date(`${anchor.slice(0, 8)}01T12:00:00`);
    d.setMonth(d.getMonth() + dir);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`;
  }
  const n = mode === "day" ? 1 : mode === "week" ? 7 : mode.startsWith("weeks-") ? 7 * nOf(mode) : nOf(mode);
  return addDays(anchor, dir * n);
}

/** The view picker: Day, Days ▸ 2–6, Week, Weeks ▸ 2–6, Month. */
function ViewMenu({ mode, onMode }: { mode: Mode; onMode: (m: Mode) => void }) {
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState<"days" | "weeks" | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const out = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) { setOpen(false); setSub(null); } };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); setSub(null); } };
    window.addEventListener("pointerdown", out);
    window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("pointerdown", out); window.removeEventListener("keydown", esc); };
  }, [open]);
  const choose = (m: Mode) => { onMode(m); setOpen(false); setSub(null); };
  const item = "flex w-full items-center gap-2 rounded-[8px] px-3 py-2 text-left text-sm font-semibold";
  const row = (m: Mode, label: string) => (
    <button key={m} type="button" role="menuitemradio" aria-checked={mode === m} onClick={() => choose(m)}
      onPointerEnter={() => setSub(null)}
      className={cn(item, mode === m ? "bg-today-soft text-today" : "text-ink hover:bg-paper-2")}>
      <span className="flex-1">{label}</span>{mode === m && <Check size={14} aria-hidden />}</button>);
  const group = (key: "days" | "weeks", label: string, ns: number[]) => (
    <div key={key} className="relative" onPointerEnter={() => setSub(key)}>
      <button type="button" role="menuitem" aria-haspopup="menu" aria-expanded={sub === key} onClick={() => setSub(sub === key ? null : key)}
        className={cn(item, mode.startsWith(`${key}-`) ? "bg-today-soft text-today" : "text-ink hover:bg-paper-2", sub === key && "bg-paper-2")}>
        <span className="flex-1">{label}</span><ChevronRight size={14} aria-hidden /></button>
      {sub === key && (
        <div role="menu" aria-label={label} className="absolute left-full top-0 ml-1 w-36 rounded-[12px] bg-surface p-1 shadow-raised ring-1 ring-line">
          {ns.map((n) => row(`${key}-${n}`, `${n} ${key}`))}
        </div>)}
    </div>);
  return (
    <div ref={box} className="relative">
      <button type="button" aria-haspopup="menu" aria-expanded={open} aria-label={`View: ${modeLabel(mode)}`} onClick={() => setOpen((v) => !v)}
        className="flex h-9 items-center gap-2 rounded-[10px] border border-line-strong bg-surface px-3 text-sm font-semibold text-ink hover:bg-paper-2">
        {modeLabel(mode)}<ChevronDown size={15} aria-hidden className={cn("text-muted transition-transform", open && "rotate-180")} /></button>
      {open && (
        <div role="menu" aria-label="View" className="absolute right-0 top-11 z-50 w-44 rounded-[12px] bg-surface p-1 shadow-raised ring-1 ring-line">
          {row("day", "Day")}
          {group("days", "Days", DAYS_N)}
          {row("week", "Week")}
          {group("weeks", "Weeks", WEEKS_N)}
          {row("month", "Month")}
        </div>)}
    </div>
  );
}

/** Filters: what else the calendar shows. */
function FilterMenu({ others, onOthers }: { others: boolean; onOthers: (v: boolean) => void }) {
  return (
    <details className="relative">
      <summary aria-label="Filters" title="Filters"
        className={cn("grid h-9 w-9 cursor-pointer list-none place-items-center rounded-[10px] border border-line-strong bg-surface hover:bg-paper-2 [&::-webkit-details-marker]:hidden",
          others ? "text-today" : "text-ink-2")}><Filter size={15} aria-hidden /></summary>
      <div className="absolute right-0 top-11 z-50 w-64 rounded-[12px] bg-surface p-3 shadow-raised ring-1 ring-line">
        <p className="mb-2 text-xs font-semibold text-muted">Show on the calendar</p>
        <label className="flex items-start gap-2 text-sm text-ink" title="Action items from meetings that belong to other people">
          <input type="checkbox" className="mt-1" aria-label="Show other people's action items from meetings" checked={others}
            onChange={(e) => onOthers(e.target.checked)} />
          <span>Others' meeting items<span className="block text-xs text-muted">Action items from meetings that belong to other people</span></span>
        </label>
      </div>
    </details>
  );
}

/** An event made in the app: everything can change here, and it goes to the phone with the export. */
function EventEditor({ item, date, onDone }: { item: CalItem; date: string; onDone: () => void }) {
  const { run } = useLive();
  const [title, setTitle] = useState(item.title);
  const [d, setD] = useState(date);
  const [t, setT] = useState(item.hhmm);
  const [mins, setMins] = useState(item.duration_min || 60);
  const [place, setPlace] = useState(item.location ?? "");
  const [note, setNote] = useState(item.note ?? "");
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onDone(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onDone]);
  const save = async () => {
    await run(() => api.patchEvent(item.id, { title: title.trim() || item.title, date: d, time: t, minutes: mins,
      location: place.trim(), note: note.trim() }));
    onDone();
  };
  const lengths = Array.from(new Set([15, 30, 45, 60, 90, 120, 180, 240, mins])).sort((a, b) => a - b);
  return (
    <section aria-label={`Edit ${item.title}`} className="rounded-[14px] bg-paper-2 p-4
      max-xl:fixed max-xl:inset-x-4 max-xl:bottom-4 max-xl:z-40 max-xl:mx-auto max-xl:max-w-lg max-xl:bg-surface max-xl:shadow-xl">
      <div className="mb-2 flex items-center gap-2">
        <p className="text-xs font-semibold text-muted">Editing</p>
        <Pill kind="event">Event</Pill>
        <Button size="icon" variant="ghost" className="ml-auto -mr-2 -mt-1 h-7 w-7" aria-label="Close editor" title="Close (Esc)"
          onClick={onDone}><X size={15} aria-hidden /></Button>
      </div>
      <Label htmlFor="ev-title">Name</Label>
      <Input id="ev-title" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
      <div className="mt-2 grid grid-cols-2 gap-2">
        <div><Label htmlFor="ev-date">Date</Label><Input id="ev-date" type="date" value={d} onChange={(e) => setD(e.target.value)} /></div>
        <div><Label htmlFor="ev-time" title="Blank = all day">Time</Label>
          <Input id="ev-time" type="time" value={t} onChange={(e) => setT(e.target.value)} /></div>
      </div>
      {t && (
        <div className="mt-2"><Label htmlFor="ev-len">Length</Label>
          <Select id="ev-len" value={mins} onChange={(e) => setMins(Number(e.target.value))}>
            {lengths.map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : `${Math.round((m / 60) * 10) / 10} h`}</option>)}
          </Select></div>)}
      <Label htmlFor="ev-place" className="mt-2 block">Where</Label>
      <span className="relative block">
        <MapPin size={14} aria-hidden className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
        <Input id="ev-place" value={place} maxLength={200} onChange={(e) => setPlace(e.target.value)} className="pl-8" placeholder="Optional" /></span>
      <Label htmlFor="ev-note" className="mt-2 block">Note</Label>
      <Textarea id="ev-note" rows={3} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" variant="primary" onClick={() => void save()}>Save</Button>
        {t && <Button size="sm" onClick={() => setT("")}>Make all day</Button>}
        <Button size="sm" variant="danger" className="ml-auto" aria-label={`Delete ${item.title}`}
          onClick={async () => { await run(() => api.deleteEvent(item.id)); onDone(); }}><Trash2 size={14} aria-hidden /> Delete</Button>
      </div>
      <p className="mt-2 text-xs text-muted">Made in PIP. It goes to your phone with the calendar export.</p>
    </section>
  );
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
        <p className="text-sm text-muted">{item.location ? `${item.location}. ` : ""}From your phone calendar. Edit it there. PIP reads it back on the next sync.</p>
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
          <TagEditor id="ed-tags" value={tags} onChange={setTags} all={allTags} />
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
  const [mode, setModeState] = useState<Mode>(() => validMode(localStorage.getItem("pip.calendar.mode")) ?? "days-3");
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
  // the New panel: which kind (the last one used), open or not (?new=event from Tasks/Reminders opens it)
  const [creating, setCreating] = useState<NewKind | null>(() => {
    const n = params.get("new");
    return n === "event" || n === "task" || n === "reminder" || n === "alarm" ? n : null;
  });
  // the size of the calendar: the hours' height (zoom) and the side panel's width, both kept
  const stored = (k: string, d: number, lo: number, hi: number) => {
    const v = Number(localStorage.getItem(k));
    return Number.isFinite(v) && v >= lo && v <= hi ? v : d;
  };
  const [hourPx, setHourPxState] = useState(() => stored("pip.calendar.hour", HOUR_PX, HOUR_MIN, HOUR_MAX));
  const setHourPx = useCallback((v: number) => {
    const px = Math.min(HOUR_MAX, Math.max(HOUR_MIN, Math.round(v)));
    setHourPxState(px);
    try { localStorage.setItem("pip.calendar.hour", String(px)); } catch { /* not kept */ }
  }, []);
  const [panelW, setPanelW] = useState(() => stored("pip.calendar.panel", 360, 280, 560));
  // the side panel opens only when asked: the bar's New, an item clicked, or the day list button
  const [panelOn, setPanelOn] = useState(false);
  // side by side only on a wide window (xl); narrower, the panel goes under the calendar
  const [wide, setWide] = useState(() => window.matchMedia("(min-width: 1280px)").matches);
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1280px)");
    const on = () => setWide(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  const resize = (e: ReactPointerEvent<HTMLDivElement>) => {
    const x0 = e.clientX, w0 = panelW;
    const el = e.currentTarget;
    el.setPointerCapture(e.pointerId);
    const width = (ev: PointerEvent) => Math.min(560, Math.max(280, w0 + (x0 - ev.clientX)));
    const mv = (ev: PointerEvent) => setPanelW(width(ev));
    const up = (ev: PointerEvent) => {
      el.removeEventListener("pointermove", mv); el.removeEventListener("pointerup", up);
      try { localStorage.setItem("pip.calendar.panel", String(width(ev))); } catch { /* not kept */ }
    };
    el.addEventListener("pointermove", mv);
    el.addEventListener("pointerup", up);
  };
  const [start, count] = rangeFor(mode, anchor);

  const load = useCallback(() => api.calendar(start, count, others).then(setDays).catch(() => undefined), [start, count, others]);
  useEffect(() => { void load(); }, [load, state?.revision]);
  if (wantItem && days.length) {
    const d = days.find((x) => x.items.some((i) => i.id === wantItem));
    setWantItem(null);
    if (d) setPicked({ item: d.items.find((i) => i.id === wantItem) as CalItem, date: d.date });
  }
  useEffect(() => {
    if (params.has("date") || params.has("item") || params.has("new")) setParams({}, { replace: true });  // read once, at the start
  }, [params, setParams]);

  const change = async ({ item, date, hhmm, minutes, resized }: CalChange) => {
    // optimistic: move the block right away, then save (Outlook-style drag)
    setDays((ds) => ds.map((d) => ({ ...d, items: d.date === date
      ? [...d.items.filter((i) => i.id !== item.id), { ...item, hhmm, duration_min: item.kind === 0 || item.kind === 4 ? minutes : item.duration_min }]
      : d.items.filter((i) => i.id !== item.id) })));
    if (item.kind === 0) {
      await run(() => api.patchTask(item.id, { target_date: date, start_hhmm: hhmm, ...(resized ? { block_min: minutes } : {}) }));
    } else if (item.kind === 1) {
      await run(() => api.patchReminder(item.id, { due_local: `${date}T${hhmm}` }));
    } else if (item.kind === 3 && item.meeting_id) {
      await run(() => api.patchAction(item.meeting_id ?? "", item.index ?? 0, { due_date: date, due_time: hhmm }));
    } else if (item.kind === 4 && item.external === false) {
      await run(() => api.patchEvent(item.id, { date, time: hhmm, ...(resized ? { minutes } : {}) }));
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
  const closeNew = useCallback(() => setCreating(null), []);
  const startNew = (k: NewKind, date?: string, hhmm?: string) => {
    setPicked(null);
    if (date) pickDay(date);
    if (hhmm !== undefined) setTime(hhmm);
    setCreating(k);
  };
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
  const side = panelOn || !!creating || !!editing;
  const row = (i: CalItem) => (
    <li key={i.id} className={cn("group flex items-start gap-3 rounded-[10px] px-2 py-2 hover:bg-paper-2",
      picked?.item.id === i.id && "bg-paper-2 ring-2 ring-ink")}>
      <span className="mt-0.5"><KindMark item={i} size={18}
        onToggle={i.kind === 0 || i.kind === 1 ? () => void setDone(i, selected, !i.done) : undefined} /></span>
      <button type="button" onClick={() => { setCreating(null); setPicked({ item: i, date: selected }); }} className="min-w-0 flex-1 text-left">
        <span className={cn("block text-sm font-medium leading-snug text-ink [overflow-wrap:anywhere]",
          i.done && "text-done line-through")}>{i.title}</span>
        <span className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
          <span className="tabular">{i.hhmm || "Anytime"}</span>
          <Pill kind={PILL_OF_KIND[i.kind] ?? "neutral"} to={i.kind !== 4 ? hrefOf(i, selected) : undefined}>{KIND[i.kind]}</Pill>
          {i.recurring && <Pill kind="repeat" />}
          {i.kind === 3 && i.meeting && <Pill kind="meeting" icon={false} to={meetingHref(i.meeting_id, i.meeting)}
            title={`Open the meeting ${i.meeting}`} className="max-w-[12rem]">{i.meeting}</Pill>}
          <TagChips tags={i.tags} />
        </span>
        {i.note && <span className="mt-1 line-clamp-2 block text-xs leading-snug text-muted">{i.note}</span>}
      </button>
      {i.kind !== 4 && <button type="button" onClick={() => nav(hrefOf(i, selected))} aria-label={`Open ${i.title} in ${homeOf(i.kind)}`}
        title={`Open in ${homeOf(i.kind)}`} className="grid h-7 w-7 shrink-0 place-items-center rounded-[8px] text-muted opacity-0
          transition-opacity hover:bg-surface hover:text-ink group-hover:opacity-100 focus-visible:opacity-100">
        <ArrowUpRight size={15} aria-hidden /></button>}
    </li>);
  return (
    <>
      <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h1 className="page-title">{rangeTitle(mode, anchor, start, count)}</h1>
          <p className="mt-1 text-base text-muted">
            {mode !== "month" && `${new Date(`${start}T12:00:00`).getFullYear()}, Week ${weekNo(start)}${count > 7 ? `–${weekNo(addDays(start, count - 1))}` : ""} · `}
            {state?.timezone ?? "Local time"} (UTC{offset >= 0 ? "+" : ""}{offset})</p>
        </div>
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Calendar range">
          {!isGrid(mode) && (
            <div role="group" aria-label="Calendar size" className="flex h-9 items-center rounded-[10px] border border-line-strong bg-surface"
              title="Hour height (Ctrl + mouse wheel over the calendar works too)">
              <button type="button" aria-label="Smaller hours" disabled={hourPx <= HOUR_MIN} onClick={() => setHourPx(hourPx / 1.2)}
                className="grid h-full w-8 place-items-center rounded-l-[10px] text-ink-2 hover:bg-paper-2 disabled:opacity-40"><Minus size={14} aria-hidden /></button>
              <button type="button" aria-label="Reset the size" onClick={() => setHourPx(HOUR_PX)}
                className="tabular h-full min-w-12 px-1 text-xs font-semibold text-ink-2 hover:bg-paper-2">{Math.round((hourPx / HOUR_PX) * 100)}%</button>
              <button type="button" aria-label="Bigger hours" disabled={hourPx >= HOUR_MAX} onClick={() => setHourPx(hourPx * 1.2)}
                className="grid h-full w-8 place-items-center rounded-r-[10px] text-ink-2 hover:bg-paper-2 disabled:opacity-40"><Plus size={14} aria-hidden /></button>
            </div>)}
          <div className="flex items-center gap-1">
            <Button size="icon" variant="ghost" aria-label="Previous" onClick={() => setAnchor(stepFrom(mode, anchor, -1))}><ChevronLeft size={18} /></Button>
            <Button size="sm" onClick={() => { setAnchor(todayIso()); pickDay(todayIso()); }}>Today</Button>
            <Button size="icon" variant="ghost" aria-label="Next" onClick={() => setAnchor(stepFrom(mode, anchor, 1))}><ChevronRight size={18} /></Button>
          </div>
          <ViewMenu mode={mode} onMode={setMode} />
          <FilterMenu others={others} onOthers={setOthers} />
          {<button type="button" aria-pressed={side} aria-label={side ? "Close the side panel" : "Show the day's list"}
            title={side ? "Close the side panel (more room for the calendar)" : "Show the chosen day's items beside the calendar"}
            onClick={() => { if (side) { setPanelOn(false); setCreating(null); setPicked(null); } else setPanelOn(true); }}
            className="grid h-9 w-9 place-items-center rounded-[10px] border border-line-strong bg-surface text-ink-2 hover:bg-paper-2">
            {side ? <PanelRightClose size={16} aria-hidden /> : <PanelRightOpen size={16} aria-hidden />}</button>}
        </div>
      </header>
      {/* two panels: the calendar (the widest) and, beside it, the chosen day, the item being edited or the new one;
          drag the line between them to make either wider, or hide the side panel */}
      <div className="grid gap-0 xl:items-start" style={{ gridTemplateColumns: side && wide ? `minmax(0,1fr) 12px ${panelW}px` : "minmax(0,1fr)" }}>
        <div className="min-w-0">
        <Card aria-label="Calendar grid" className="min-w-0 p-4">
          {isGrid(mode) ? (
            <div>
              <div className="mb-1 grid grid-cols-7 gap-1.5">
                {days.slice(0, 7).map((d) => (
                  <p key={d.date} className="px-2 text-xs font-semibold text-muted">
                    {new Date(`${d.date}T12:00:00`).toLocaleDateString([], { weekday: "short" })}</p>))}
              </div>
              <div className="grid grid-cols-7 gap-1.5">
                {days.map((d) => {
                  const dt = new Date(`${d.date}T12:00:00`);
                  const out = mode === "month" && d.date.slice(0, 7) !== anchor.slice(0, 7);
                  const per = mode === "month" ? 3 : Math.max(2, Math.round(12 / nOf(mode)));
                  const today = d.date === todayIso();
                  return (
                    <button key={d.date} onClick={() => pickDay(d.date)} onDoubleClick={() => startNew(creating ?? lastKind(), d.date, "")}
                      aria-pressed={selected === d.date} aria-label={`${dt.toDateString()}, ${d.items.length} items`}
                      className={cn(mode === "month" ? "min-h-28" : nOf(mode) <= 2 ? "min-h-64" : nOf(mode) <= 3 ? "min-h-44" : "min-h-32", "rounded-[12px] p-2 text-left align-top transition-colors",
                        selected === d.date ? "bg-paper-2 ring-2 ring-ink" : "hover:bg-paper-2", out && "opacity-40")}>
                      <span className={cn("tabular inline-grid h-7 min-w-7 place-items-center rounded-full px-1 text-sm font-bold",
                        today ? "bg-today text-on-today" : "text-ink")}>{dt.getDate()}</span>
                      <span className="mt-1 block space-y-1">
                        {d.items.slice(0, per).map((i) => (
                          <span key={i.id} title={i.title} className="flex min-w-0 items-center gap-1.5 text-xs leading-5">
                            <KindMark item={i} size={12} />
                            <span className={cn("min-w-0 flex-1 truncate font-medium", i.done && "text-done line-through")}>{i.title}</span>
                          </span>))}
                        {d.items.length > per && <span className="block text-xs font-semibold text-muted">+{d.items.length - per} more</span>}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : (
            <TimeGrid days={days} selectedId={picked?.item.id ?? null}
              onSelect={(item, date) => { setCreating(null); setPicked({ item, date }); pickDay(date); }}
              hourPx={hourPx} onZoom={setHourPx} onChange={(c) => void change(c)}
              onToggle={(item, date) => void setDone(item, date, !item.done)}
              onSlot={(date, hhmm) => { startNew(creating ?? lastKind(), date, hhmm);
                window.setTimeout(() => document.getElementById("cal-title")?.focus(), 20); }} />
          )}
        </Card>
        <CreateBar active={creating} onPick={(k) => startNew(k, selected)} />
        </div>
        {side && wide && <div role="separator" aria-orientation="vertical" aria-label="Resize the side panel" tabIndex={0} onPointerDown={resize}
          onKeyDown={(e) => {
            if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
            const w = Math.min(560, Math.max(280, panelW + (e.key === "ArrowLeft" ? 20 : -20)));
            setPanelW(w);
            try { localStorage.setItem("pip.calendar.panel", String(w)); } catch { /* not kept */ }
          }}
          className="group flex cursor-col-resize justify-center self-stretch">
          <span className="my-6 w-1 rounded-full bg-transparent transition-colors group-hover:bg-line-strong group-focus-visible:bg-today" /></div>}
        <aside aria-label="Day details" className={cn("scroll-soft min-w-0 max-xl:mt-5 xl:sticky xl:top-4 xl:max-h-[calc(100vh-2rem)] xl:overflow-y-auto",
          !side && "hidden")}>
          <Card aria-label="Selected day" className="p-4">
            {creating && (
              <div className="mb-4">
                <NewItemPanel kind={creating} onKind={setCreating} date={newDate} time={time} onClose={closeNew}
                  onDate={(d) => { setNewDate(d); setSelected(d); if (d < start || d >= addDays(start, count)) setAnchor(d); }}
                  onTime={setTime} onMade={() => { setTime(""); void load(); }} />
              </div>)}
            <div className="mb-1 flex items-center gap-1">
              <Button size="icon" variant="ghost" aria-label="Previous day" onClick={() => pickDay(addDays(selected, -1))}>
                <ChevronLeft size={18} aria-hidden /></Button>
              <h2 className="min-w-0 flex-1 text-center text-lg font-bold leading-tight">
                {selected === todayIso() ? "Today" : new Date(`${selected}T12:00:00`).toLocaleDateString([], { weekday: "long" })}
                <span className="block text-xs font-semibold text-muted">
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
              {open.length === 0 && <span className="text-xs text-muted">{done.length ? "All done." : "Nothing planned."}</span>}
            </div>
            {editing && !creating && (editing.item.kind === 4 && editing.item.external === false
              ? <EventEditor key={`${editing.item.id}|${editing.date}|${editing.item.hhmm}`} item={editing.item} date={editing.date} onDone={closeEditor} />
              : editing.item.kind === 3
              ? <MeetingItemEditor key={`${editing.item.id}|${editing.date}|${editing.item.hhmm}`} item={editing.item}
                  date={editing.date} onDone={closeEditor} onMade={(m) => { setMade(m); setPanelOn(true); }} />
              : <ItemEditor key={`${editing.item.id}|${editing.date}|${editing.item.hhmm}`} item={editing.item}
                  date={editing.date} onDone={closeEditor} />)}
            {!editing && !creating && <MadeNotice made={made} onClose={closeMade} link={made.some((m) => m.as === "park")} />}
            <ul className={cn("-mx-1 space-y-0.5 px-1", editing && "mt-3")} aria-label="Items on this day">
              {open.map((i) => row(i))}
            </ul>
            {done.length > 0 && (
              <div className="mt-2">
                <button type="button" aria-expanded={showDone} onClick={() => setShowDone((v) => !v)}
                  className="px-2 text-xs font-semibold text-muted hover:text-ink">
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
