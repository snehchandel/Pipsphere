import { ArrowRight, CalendarArrowDown, CalendarClock, CalendarDays, CalendarPlus, CalendarRange, ChevronRight, Clock, Flag, Hourglass, Play, Plus, Repeat, Search, Sun, Sunrise, Trash2, TriangleAlert, X } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { DragEvent, KeyboardEvent as ReactKeyboardEvent, ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalItem } from "../api/types";
import { CalendarWizard } from "../components/CalendarWizard";
import { PipMark } from "../components/PipMark";
import { Button } from "../components/ui/button";
import { ListRow, RowAction } from "../components/ui/listrow";
import { KindIcon, MeetingPill, PILL_OF_KIND } from "../components/ui/pill";
import { focusItem } from "../components/SidePanels";
import { Empty, Select } from "../components/ui/primitives";
import { Panel, TopBar } from "../components/ui/shell";
import { homeOf, hrefOf } from "../lib/links";
import { deleteWithUndo, toast, usePendingDeletes } from "../lib/toast";
import { cn } from "../lib/utils";
import { formatTime } from "../lib/format";
import { IconButton, KindCheck, Segmented, Tabs, TimeInput } from "../components/ui/controls";

/* Upcoming = the next 30 days as one calm list (docs/BRAND.md, docs/design_audit.md "Upcoming").
   - The next thing due is the lit key: its time is the hero readout, a meter fills as it comes closer. Everything
     else stays quiet; the signal red only marks today and now.
   - Overdue first (no guilt: one click moves it on), then Today / Tomorrow / This week (to Sunday) / Later.
   - Rows read like Today's: kind mark you can tick, the name (opens it in its home tab), time + pills, the note.
   - Filter by kind and tag, search (/), add to any day inline, drag a row to another day, snooze it.
   - Keyboard: j/k or arrows move, Enter opens, x ticks, l / t / w snooze (later today, tomorrow, next week),
     a adds to that day. */

type Bucket = "overdue" | "today" | "tomorrow" | "week" | "later";
type Item = CalItem & { date?: string };
interface Group { date: string; label: string; bucket?: Bucket; items: Item[] }
/** One row: the item and the day it sits on (an overdue item's own date). */
interface Row { key: string; item: Item; day: string; bucket: Bucket }
type Snooze = "later" | "tomorrow" | "week";
type MoveKind = "task" | "reminder" | "alarm";

const DAYS = 30;
const KIND_LABEL = ["Tasks", "Reminders", "Alarms", "To decide", "Events"];
const MIME = "application/x-pip-upcoming";

const pad = (n: number) => String(n).padStart(2, "0");
function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
const toMin = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
const hhmmOf = (min: number) => `${pad(Math.floor(min / 60))}:${pad(min % 60)}`;
/** "17:00" -> the user's own clock ("5:00 p.m." or "17:00"). */
function clock(hhmm: string): string {
  if (!/^\d{2}:\d{2}$/.test(hhmm || "")) return "";
  return formatTime(hhmm);
}
const dayShort = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
const dayLong = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { weekday: "long" });
const monthDay = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { month: "short", day: "numeric" });

/** The same rule as the host (calendar/agenda.py `upcoming_bucket`), for an older host without `bucket`. */
function bucketOf(day: string, today: string): Bucket {
  if (!day || day < today) return "overdue";
  if (day === today) return "today";
  if (day === addDays(today, 1)) return "tomorrow";
  const dow = (new Date(`${today}T12:00:00`).getDay() + 6) % 7;  // Monday 0
  return day <= addDays(today, 6 - dow) ? "week" : "later";
}
/** Next Monday (a week from today when today is Monday). */
function nextWeek(today: string): string {
  const dow = (new Date(`${today}T12:00:00`).getDay() + 6) % 7;
  return addDays(today, 7 - dow);
}
const moveKind = (k: number): MoveKind | null => (k === 0 ? "task" : k === 1 ? "reminder" : k === 2 ? "alarm" : null);
/** Tasks (not repeating), reminders and one-off alarms can move to another day. */
const movable = (i: Item) => (i.kind === 0 && !i.recurring) || i.kind === 1 || (i.kind === 2 && !i.recurring);
const tickable = (i: Item) => i.kind === 0 || i.kind === 1;
/** The first line of a note, without Markdown marks, for the snippet under a row. */
function snippet(note?: string): string {
  const line = (note || "").split(/\r?\n/).map((l) => l.replace(/^[#>*\-\s[\]x]+/i, "").trim()).find(Boolean) ?? "";
  return line.replace(/[*_`]/g, "");
}

export default function UpcomingView() {
  const { run, state } = useLive();
  const nav = useNavigate();
  const [groups, setGroups] = useState<Group[]>([]);
  const [today, setToday] = useState("");
  const [loaded, setLoaded] = useState(false);
  // the host's clock at load time + how long ago that was: "in 25 min" in the user's time zone, not the browser's
  const [hostNow, setHostNow] = useState<{ min: number; at: number } | null>(null);
  const [tick, setTick] = useState(() => Date.now());
  const [wiz, setWiz] = useState(false);
  const [connected, setConnected] = useState(true);
  const [failing, setFailing] = useState<string[]>([]);
  const [kind, setKind] = useState<number | null>(null);
  const [tag, setTag] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [adding, setAdding] = useState<string | null>(null);
  const [overDay, setOverDay] = useState<string | null>(null);
  const [focusKey, setFocusKey] = useState<string | null>(null);
  // Later folds (owner): one per month this year, one per year after; the first is open, the rest closed
  const [folds, setFolds] = useState<Record<string, boolean>>({});
  const search = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const load = useCallback(() => api.upcoming(DAYS).then((r) => {
    setGroups(r.groups as Group[]);
    setToday(r.today);
    if (r.now && /^\d{2}:\d{2}$/.test(r.now)) setHostNow({ min: toMin(r.now), at: Date.now() });
    setLoaded(true);
  }).catch(() => setLoaded(true)), []);
  useEffect(() => { void load(); }, [load, state?.revision]);
  useEffect(() => {
    const id = window.setInterval(() => setTick(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, []);
  useEffect(() => {
    api.calendarSync().then((s) => {
      setConnected(s.accounts.length > 0);
      // a calendar that stopped syncing says why (sign-in refused, no connection...), instead of going quiet
      setFailing(s.accounts.filter((a) => a.last_error).map((a) =>
        `${a.provider === "icloud" ? "iCloud" : a.provider === "google" ? "Google" : a.label} calendar isn't syncing: ${a.last_error}`));
    }).catch(() => setConnected(true));
  }, [wiz, state?.revision]);
  useEffect(() => {  // "/" jumps to the search box
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return;
      e.preventDefault();
      search.current?.focus();
    };
    window.addEventListener("keydown", onKey, true);  // capture: runs before the Ask PIP dock's "/" (AskPipDock)
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  const nowMin = hostNow ? Math.floor(hostNow.min + (tick - hostNow.at) / 60_000) : new Date(tick).getHours() * 60 + new Date(tick).getMinutes();

  const pending = usePendingDeletes();
  /* every open item once, in order, with its bucket */
  const rows = useMemo<Row[]>(() => groups.flatMap((g) => g.items.filter((item) => !pending.has(`${moveKind(item.kind)}:${item.id}`)).map((item) => {
    const day = item.date || g.date;
    return { key: `${item.kind}:${item.id}:${day}`, item, day, bucket: g.bucket ?? bucketOf(g.date, today) };
  })), [groups, today, pending]);

  const q = query.trim().toLowerCase();
  const filtered = useMemo(() => rows.filter(({ item }) => {
    if (kind !== null && item.kind !== kind) return false;
    if (tag && !item.tags?.some((t) => t.name === tag)) return false;
    if (!q) return true;
    return [item.title, item.note, item.meeting, ...(item.tags ?? []).map((t) => t.name)]
      .some((s) => (s || "").toLowerCase().includes(q));
  }), [rows, kind, tag, q]);
  const filtering = kind !== null || tag !== null || q !== "";

  const kindCounts = useMemo(() => {
    const c = [0, 0, 0, 0, 0];
    for (const r of rows) c[r.item.kind] = (c[r.item.kind] ?? 0) + 1;
    return c;
  }, [rows]);
  const tags = useMemo(() => {
    const m = new Map<string, number>();
    for (const r of rows) for (const t of r.item.tags ?? []) m.set(t.name, (m.get(t.name) ?? 0) + 1);
    return [...m].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [rows]);

  /* the lit row: the next timed item from now (today after now, else the first timed one on a later day) */
  const next = useMemo(() => rows.find((r) => r.item.hhmm && (r.bucket === "today" ? toMin(r.item.hhmm) >= nowMin
    : r.bucket !== "overdue")) ?? null, [rows, nowMin]);

  /* ---- actions ---- */
  const say = (text: string, undo?: () => Promise<unknown>) => {
    toast(text, undo ? { action: { label: "Undo", run: () => void run(() => undo()) } } : {});
  };
  const finish = (r: Row) => run(async () => {
    const { item, day } = r;
    if (item.kind === 1) await api.patchReminder(item.id, { done: true });
    else if (item.recurring) await api.occurTask(item.id, day, true);
    else await api.patchTask(item.id, { status: "COMPLETED" });
    say(`Done: “${item.title}”`, () => item.kind === 1 ? api.patchReminder(item.id, { done: false })
      : item.recurring ? api.occurTask(item.id, day, false) : api.patchTask(item.id, { status: "SCHEDULED" }));
  });
  const moveTo = (r: Row, date: string, words: string) => {
    const mk = moveKind(r.item.kind);
    if (!mk || !movable(r.item) || date === r.day) return;
    const back = r.day;
    void run(async () => {
      await api.agendaMove(mk, r.item.id, date);
      say(`Moved “${r.item.title}” to ${words}`, () => api.agendaMove(mk, r.item.id, back));
    });
  };
  /** Later today = two hours from now, on the quarter hour (tasks and reminders). */
  const laterSlot = Math.ceil((nowMin + 120) / 15) * 15;
  const canLater = (i: Item) => (i.kind === 1 || (i.kind === 0 && !i.recurring)) && laterSlot <= 23 * 60 + 45;
  const snooze = (r: Row, how: Snooze) => {
    if (how === "tomorrow") return moveTo(r, addDays(today, 1), "tomorrow");
    if (how === "week") return moveTo(r, nextWeek(today), dayShort(nextWeek(today)));
    if (!canLater(r.item)) return;
    const at = hhmmOf(laterSlot);
    void run(async () => {
      if (r.item.kind === 1) await api.patchReminder(r.item.id, { due_local: `${today}T${at}:00` });
      else await api.patchTask(r.item.id, { target_date: today, start_hhmm: at });
      say(`“${r.item.title}” is now later today, at ${clock(at)}`);
    });
  };
  const remove = (r: Row) => {
    const mk = moveKind(r.item.kind);
    if (!mk || (r.item.kind === 2 && r.item.recurring)) return;
    const del = mk === "task" ? () => api.deleteTask(r.item.id) : mk === "reminder" ? () => api.deleteReminder(r.item.id) : () => api.deleteAlarm(r.item.id);
    deleteWithUndo(`${mk}:${r.item.id}`, `“${r.item.title}”`, () => run(del));
  };
  const focus = (r: Row) => void focusItem(run, { kind: r.item.kind === 1 ? "reminder" : "task", id: r.item.id });
  const open = (r: Row) => nav(hrefOf({ kind: r.item.kind, id: r.item.id, meeting_id: r.item.meeting_id }, r.day));
  const allToToday = () => {
    const late = rows.filter((r) => r.bucket === "overdue" && movable(r.item));
    void run(async () => {
      for (const r of late) await api.agendaMove(moveKind(r.item.kind) as MoveKind, r.item.id, today);
      say(`${late.length} moved to today. One at a time.`);
    });
  };

  /* ---- drag a row onto another day ---- */
  const dropZone = (day: string) => ({
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(MIME)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      if (overDay !== day) setOverDay(day);
    },
    onDragLeave: (e: DragEvent) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOverDay(null); },
    onDrop: (e: DragEvent) => {
      e.preventDefault();
      setOverDay(null);
      const key = e.dataTransfer.getData(MIME);
      const r = rows.find((x) => x.key === key);
      if (r) moveTo(r, day, day === today ? "today" : day === addDays(today, 1) ? "tomorrow" : dayShort(day));
    },
  });

  /* ---- keyboard: rows are one roving list across the panels ---- */
  const rowEls = () => [...(listRef.current?.querySelectorAll<HTMLElement>("[data-row]") ?? [])];
  const onRowKey = (e: ReactKeyboardEvent<HTMLLIElement>, r: Row) => {
    const own = e.target === e.currentTarget;
    const els = rowEls();
    const at = els.indexOf(e.currentTarget);
    const go = (i: number) => { const el = els[Math.max(0, Math.min(els.length - 1, i))]; el?.focus(); };
    let handled = true;
    switch (e.key) {
      case "ArrowDown": case "j": go(at + 1); break;
      case "ArrowUp": case "k": go(at - 1); break;
      case "Home": go(0); break;
      case "End": go(els.length - 1); break;
      case "Enter": if (own) open(r); else handled = false; break;
      case "x": case " ": if (own && tickable(r.item)) void finish(r); else handled = false; break;
      case "l": snooze(r, "later"); break;
      case "t": snooze(r, "tomorrow"); break;
      case "w": snooze(r, "week"); break;
      case "a": setAdding(r.bucket === "overdue" ? today : r.day); break;
      default: handled = false;
    }
    if (handled) { e.preventDefault(); e.stopPropagation(); }  // keep App's own keys (Space = timer) out of it
  };
  const firstKey = filtered[0]?.key;
  const rowProps = { focusKey: focusKey ?? firstKey ?? null, setFocusKey, onKey: onRowKey, finish, snooze, open,
    canLater, remove, focus, today };

  /* ---- layout ---- */
  const inBucket = (b: Bucket) => filtered.filter((r) => r.bucket === b);
  const daysOf = (b: Bucket) => groups.filter((g) => (g.bucket ?? bucketOf(g.date, today)) === b && g.date).map((g) => g.date);
  const overdue = inBucket("overdue");
  const nothingAtAll = loaded && rows.length === 0;
  const tomorrow = addDays(today, 1);

  const daySection = (day: string, opts: { title?: ReactNode; compact?: boolean; showEmpty?: boolean }) => {
    const list = filtered.filter((r) => r.day === day && r.bucket !== "overdue");
    if (!list.length && !opts.showEmpty && adding !== day) return null;
    return (
      <div key={day} {...dropZone(day)} data-testid="upcoming-day" data-day={day}
        className={cn("rounded-row transition-shadow", overDay === day && "ring-1 ring-accent")}>
        {opts.title && (
          <div className="group/day mt-1 flex h-8 items-center gap-2 border-t border-line px-2 pt-1 first:mt-0 first:border-t-0">
            {opts.title}
            {!list.length && adding !== day && <span className="text-xs text-muted">{overDay === day ? "Drop it here." : "Free"}</span>}
            <IconButton label={`Add something on ${dayLong(day)}`} title="Add something on this day"
              className="ml-auto opacity-0 focus-visible:opacity-100 group-hover/day:opacity-100"
              onClick={() => setAdding(day)}><Plus size={16} aria-hidden /></IconButton>
          </div>)}
        {list.length > 0 ? <ul>{list.map((r) => <UpRow key={r.key} r={r} lit={false} {...rowProps} />)}</ul>
          : opts.showEmpty && !opts.title && adding !== day && (
            <p className={cn("px-2 text-xs text-muted", opts.compact ? "pb-1" : "py-3")}>
              {overDay === day ? "Drop it here." : opts.compact ? "Free" : "Nothing left today. That's okay."}</p>)}
        {adding === day && <QuickAdd day={day} today={today} onClose={() => setAdding(null)}
          onAdded={(t) => say(`Added “${t}” to ${day === today ? "today" : day === tomorrow ? "tomorrow" : dayShort(day)}`)} />}
      </div>
    );
  };

  // each time span is its own panel with its own icon chip and title colour (no side band, owner) (ADR-071), so it is plain which span an
  // item sits under; Overdue is red, Today the signal red-orange, Tomorrow blue, This week violet, Later grey
  const panel = (b: Bucket, title: string, body: ReactNode, aside?: ReactNode, count = inBucket(b).length) => {
    const t = SPAN[b];
    return (
      <Panel list aria-label={title} data-testid={`upcoming-${b}`} className={t.panel}>
        <div className="flex h-11 items-center gap-2.5 px-2">
          <span className={cn("grid h-7 w-7 place-items-center rounded-control", t.chip)}><t.icon size={16} aria-hidden strokeWidth={2.3} /></span>
          <h2 className={cn("text-base font-bold tracking-tight", t.title)}>{title}</h2>
          <span className="tabular rounded-full bg-paper-2 px-2 py-0.5 text-xs font-semibold text-ink-2">{count}</span>
          {t.note && <span className="hidden text-xs text-muted sm:inline">{t.note}</span>}
          {aside && <div className="ml-auto flex shrink-0 items-center gap-1">{aside}</div>}
        </div>
        {body}
      </Panel>
    );
  };

  const weekDays = daysOf("week");
  const laterDays = daysOf("later").filter((d) => filtered.some((r) => r.day === d) || adding === d);
  const subTitle = (day: string) => (
    <h3 className="text-sm font-semibold text-ink">{dayLong(day)}
      <span className="tabular ml-2 font-mono font-normal text-muted">{monthDay(day)}</span></h3>);
  // the Later days grouped (owner): this year's months as folds; each later year one fold that opens to its months,
  // and a month opens to its days. The first fold is open, the rest closed; a filter, the focused row or a quick add opens
  // the folds around it.
  type Fold = { key: string; days: string[] };
  const groupBy = (days: string[], keyOf: (d: string) => string) => days.reduce<Fold[]>((acc, d) => {
    const k = keyOf(d);
    if (acc.at(-1)?.key === k) acc.at(-1)!.days.push(d); else acc.push({ key: k, days: [d] });
    return acc;
  }, []);
  const thisYear = today.slice(0, 4);
  const laterFolds = groupBy(laterDays, (d) => (d.slice(0, 4) > thisYear ? d.slice(0, 4) : d.slice(0, 7)));
  const focusDay = rows.find((x) => x.key === focusKey)?.day;
  const holds = (k: string, d: string | null | undefined) => d != null && d.startsWith(k);
  const foldOpen = (k: string, first: boolean) => folds[k] ?? (first || filtering || holds(k, focusDay) || holds(k, adding));
  const monthName = (k: string) => new Date(`${k}-01T12:00:00`).toLocaleDateString([], { month: "long" });
  const fold = (f: Fold, first: boolean, label: string, body: () => ReactNode, sub = false) => {
    const open = foldOpen(f.key, first);
    const items = filtered.filter((x) => x.bucket === "later" && f.days.includes(x.day));
    const kinds = [0, 1, 2, 3, 4].map((k) => ({ k, n: items.filter((x) => x.item.kind === k).length })).filter((x) => x.n > 0);
    return (
      <div key={f.key} data-testid="upcoming-fold" data-fold={f.key}>
        <button type="button" aria-expanded={open} onClick={() => setFolds((o) => ({ ...o, [f.key]: !open }))}
          className={cn("flex w-full cursor-pointer items-center gap-2 rounded-row px-2 text-left hover:bg-paper-2", sub ? "h-9" : "h-10")}>
          <ChevronRight size={16} aria-hidden className={cn("shrink-0 text-muted transition-transform", open && "rotate-90")} />
          <span className={cn("text-ink", sub ? "text-sm font-semibold" : "text-sm font-bold")}>{label}</span>
          <span className="tabular rounded-full bg-paper-2 px-2 py-0.5 text-xs font-semibold text-ink-2">{items.length}</span>
          {!open && <span className="ml-auto flex items-center gap-2.5">{kinds.map(({ k, n }) => (
            <span key={k} className="tabular flex items-center gap-1 text-xs font-semibold text-ink-2">
              <KindIcon kind={PILL_OF_KIND[k] ?? "task"} size={15} />{n}</span>))}</span>}
        </button>
        {open && <div className="pl-3">{body()}</div>}
      </div>);
  };
  const monthBody = (f: Fold) => () => f.days.map((d) => daySection(d, { title: subTitle(d), compact: true }));
  const laterBody = (
    <div className="space-y-1">{laterFolds.map((f, i) => f.key.length === 4
      ? fold(f, i === 0, f.key, () => <div className="space-y-0.5">{groupBy(f.days, (d) => d.slice(0, 7))
          .map((m, j) => fold(m, i === 0 && j === 0, monthName(m.key), monthBody(m), true))}</div>)
      : fold(f, i === 0, monthName(f.key), monthBody(f)))}</div>
  );
  const kindTabs = [{ value: "all", label: "All", count: rows.length },
    ...kindCounts.map((n, k) => ({ value: String(k), label: KIND_LABEL[k], count: n })).filter((t) => t.count > 0)];

  return (
    <>
      <TopBar title="Upcoming" meta={`${rows.length} open · ${DAYS} days`}
        tip="The next 30 days in one list. j/k move, Enter opens, x done, l later today, t tomorrow, w next week, a add, / search. Drag a row onto another day."
        tabs={<Tabs label="Show kind" hotkeys value={kind === null ? "all" : String(kind)} onChange={(v) => setKind(v === "all" ? null : Number(v))}
          tabs={kindTabs} />}
        primary={<Button variant="primary" onClick={() => setAdding(today)} aria-label="Add something today"><Plus size={16} aria-hidden /> Add</Button>}>
        <Button size="sm" variant="ghost" onClick={() => setWiz(true)} title={connected ? "Connect another calendar" : "Connect a calendar and events from your phone show up here too"}>
          <CalendarPlus size={16} aria-hidden /> Connect a calendar</Button>
      </TopBar>
      {failing.map((f) => <p key={f} role="status" className="mb-2 rounded-row border border-danger-line bg-surface px-3 py-2 text-sm text-danger">{f}</p>)}

      {nothingAtAll ? (
        <Panel data-testid="upcoming-empty" className="items-center gap-2 py-12 text-center">
          <PipMark size={40} />
          <h2 className="text-lg font-semibold text-ink">A clear road ahead</h2>
          <p className="max-w-md text-sm text-ink-2">Nothing is planned for the next {DAYS} days. Add one small thing, or empty
            your head into a brain dump and Pipsphere sorts it.</p>
          <Button size="sm" variant="ghost" onClick={() => nav("/voice")}>Brain dump</Button>
          {adding && <div className="mt-2 w-full max-w-xl text-left"><QuickAdd day={adding} today={today}
            onClose={() => setAdding(null)} onAdded={(t) => say(`Added “${t}” to today`)} /></div>}
        </Panel>
      ) : (
        <div className="flex flex-col gap-3">
          {next && <NextUp r={next} nowMin={nowMin} today={today} open={open} focus={focus} />}
          <div className="flex items-center gap-2">
            <label className="relative w-56">
              <Search size={16} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
              <input ref={search} type="search" value={query} placeholder="Search  ( / )" data-testid="upcoming-search"
                aria-label="Search upcoming" onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Escape") { setQuery(""); e.currentTarget.blur(); } }}
                className="h-9 w-full rounded-control border border-line bg-surface pl-8 pr-2 text-sm text-ink placeholder:text-muted focus:border-accent focus:outline-none" />
            </label>
            {tags.length > 0 && <div className="w-40"><Select aria-label="Show tag" size="sm" value={tag ?? ""} onValueChange={(v) => setTag(v || null)}>
              <option value="">All tags</option>
              {tags.map(([name, n]) => <option key={name} value={name}>{`#${name} (${n})`}</option>)}
            </Select></div>}
            <span className="flex-1" />
            {filtering && <Button size="sm" variant="ghost" onClick={() => { setKind(null); setTag(null); setQuery(""); }}>Clear</Button>}
          </div>

          {filtering && filtered.length === 0 && <Empty>Nothing matches{q ? <> “{query.trim()}”</> : " these filters"}.</Empty>}

          <div ref={listRef} className="flex flex-col gap-3">
            {overdue.length > 0 && panel("overdue", "Overdue", (
              <ul>{overdue.map((r) => <UpRow key={r.key} r={r} lit={false} {...rowProps} />)}</ul>),
              overdue.some((r) => movable(r.item)) && <Button size="sm" variant="ghost" onClick={allToToday} title="No rush. Pick one, or move them on.">All to today</Button>)}
            {today && (!filtering || inBucket("today").length > 0) && panel("today", "Today", daySection(today, { showEmpty: true }),
              <span className="tabular font-mono text-xs text-muted">{clock(hhmmOf(Math.min(nowMin, 1439)))}</span>)}
            {today && (!filtering || inBucket("tomorrow").length > 0) && panel("tomorrow", "Tomorrow",
              daySection(tomorrow, { showEmpty: true, compact: true }),
              <IconButton label="Add something tomorrow" onClick={() => setAdding(tomorrow)}><Plus size={16} aria-hidden /></IconButton>)}
            {weekDays.length > 0 && (!filtering || inBucket("week").length > 0) && panel("week", "This week", (
              <div>{weekDays.map((d) => daySection(d, { title: subTitle(d), compact: true, showEmpty: !filtering }))}</div>))}
            {(laterDays.length > 0 || !filtering) && panel("later", "Later", laterDays.length ? laterBody : <Empty>Nothing further out yet. Drag something here when it can wait.</Empty>)}
          </div>
        </div>
      )}
      <CalendarWizard open={wiz} onOpenChange={(o) => { setWiz(o); if (!o) void load(); }} />
    </>
  );
}

/* ---- one 32 px row (DESIGN v3 §4.4): kind is the checkbox, the note's first line after the name, time on the right ---- */
function UpRow({ r, lit, focusKey, setFocusKey, onKey, finish, snooze, open, canLater, remove, focus, today }: {
  r: Row; lit: boolean; focusKey: string | null; setFocusKey: (k: string) => void;
  onKey: (e: ReactKeyboardEvent<HTMLLIElement>, r: Row) => void; finish: (r: Row) => unknown;
  snooze: (r: Row, how: Snooze) => void; open: (r: Row) => void; canLater: (i: Item) => boolean;
  remove: (r: Row) => void; focus: (r: Row) => void; today: string;
}) {
  const { item } = r;
  const drag = movable(item);
  const note = snippet(item.note);
  const important = item.kind === 0 && (item.priority ?? 0) > 0;
  const when = [r.bucket === "overdue" && r.day ? monthDay(r.day) : "", clock(item.hhmm)].filter(Boolean).join(" ");
  const check = <KindIcon kind={PILL_OF_KIND[item.kind] ?? "task"} label={item.kind === 3 ? "Meeting item to decide" : undefined} />;
  const tick = tickable(item)
    ? <KindCheck kind={item.kind === 1 ? "reminder" : "task"} checked={!!item.done} important={important}
        label={item.done ? `Mark ${item.title} not done` : `Mark ${item.title} done`} onChange={() => void finish(r)} />
    : null;
  return (
    <ListRow data-row={r.key} data-testid="upcoming-row" tabIndex={focusKey === r.key ? 0 : -1}
      aria-label={`${item.title}${when ? `, ${when}` : ""}`} lit={lit}
      onFocus={(e) => { if (e.target === e.currentTarget) setFocusKey(r.key); }} onKeyDown={(e) => onKey(e, r)}
      draggable={drag} onDragStart={drag ? (e) => {
        e.dataTransfer.setData(MIME, r.key);
        e.dataTransfer.effectAllowed = "move";
      } : undefined}
      className={cn("outline-none focus-visible:bg-paper-2 focus-visible:ring-1 focus-visible:ring-accent", drag && "cursor-grab active:cursor-grabbing")}
      check={check} tick={tick} onOpen={() => open(r)} titleText={`${item.title}${item.note ? `\n${item.note}` : ""} · open in ${homeOf(item.kind)}`}
      title={<>{item.title}{note && <span className="ml-2 text-xs font-normal text-muted">{note}</span>}</>}
      pills={<MeetingPill id={item.id} meeting={item.kind === 3 && item.meeting_id ? { id: item.meeting_id, title: item.meeting ?? "Meeting" } : null} />}
      tags={item.tags?.map((t) => t.name)}
      icons={[important && { icon: Flag, label: "Important", tone: "today" as const }, item.recurring && { icon: Repeat, label: "Repeats" },
        item.kind === 4 && !!item.source && { icon: CalendarDays, label: `From ${item.source}` }]}
      time={when} timeTone={r.bucket === "overdue" ? "danger" : undefined}
      actions={<>
        {canLater(item) && <RowAction icon={Clock} label={`Snooze ${item.title} to later today`} title="Later today (l)" onClick={() => snooze(r, "later")} />}
        {drag && <>
          <RowAction icon={CalendarClock} label={`Snooze ${item.title} to tomorrow`} title="Tomorrow (t)" onClick={() => snooze(r, "tomorrow")} />
          <RowAction icon={CalendarArrowDown} label={`Snooze ${item.title} to next week`} title="Next week (w)" onClick={() => snooze(r, "week")} />
          <RowAction icon={Trash2} tone="danger" label={`Delete ${item.title}`} title="Delete (Undo for a few seconds)" onClick={() => remove(r)} />
        </>}
        {tickable(item) && (r.bucket === "today" || r.bucket === "overdue") && today
          ? <RowAction primary icon={Play} text="Focus" label={`Focus on ${item.title}`} title="Start this now (it goes on the timer)" onClick={() => focus(r)} />
          : <RowAction primary icon={ArrowRight} text="Open" label={`Open ${item.title} in ${homeOf(item.kind)}`} title={`Open in ${homeOf(item.kind)} (Enter)`} onClick={() => open(r)} />}
      </>} />
  );
}

const SPAN: Record<Bucket, { icon: LucideIcon; chip: string; title: string; panel?: string; note?: string }> = {
  overdue: { icon: TriangleAlert, chip: "bg-danger-soft text-danger", title: "text-danger", note: "no guilt: move it on or let it go" },
  today: { icon: Sun, chip: "bg-today-soft text-today", title: "text-today" },
  tomorrow: { icon: Sunrise, chip: "bg-tint-event text-tint-event-ink", title: "text-ink" },
  week: { icon: CalendarRange, chip: "bg-kind-meeting-soft text-kind-meeting-ink", title: "text-ink", note: "to Sunday" },
  later: { icon: Hourglass, chip: "bg-paper-2 text-ink-2", title: "text-ink" },
};

/* The next thing due (ADR-071): the page's focal point even when nothing is hovered. Its time is the hero readout, a
   countdown says how far off it is, and its one key (Focus for something you do today, else Open) is lit. */
function NextUp({ r, nowMin, today, open, focus }: { r: Row; nowMin: number; today: string; open: (r: Row) => void; focus: (r: Row) => void }) {
  const { item } = r;
  const dayDiff = Math.round((new Date(`${r.day}T12:00:00`).getTime() - new Date(`${today}T12:00:00`).getTime()) / 86_400_000);
  const mins = dayDiff * 1440 + toMin(item.hhmm) - nowMin;
  const away = mins < 1 ? "now" : mins < 60 ? `in ${mins} min` : mins < 1440 ? `in ${Math.floor(mins / 60)} h ${mins % 60 ? `${mins % 60} min` : ""}`.trim()
    : dayDiff === 1 ? "tomorrow" : `in ${dayDiff} days`;
  const doIt = tickable(item) && r.day === today;
  return (
    <section aria-label="Next up" className="lit flex flex-wrap items-center gap-5 rounded-panel bg-surface px-5 py-4 shadow-card">
      <div className="flex flex-col">
        <span className="text-xs font-semibold uppercase tracking-wide text-muted">Next up · {away}</span>
        <span className="tabular mt-1 text-[34px] font-bold leading-none tracking-tight text-ink">{clock(item.hhmm)}</span>
        {r.day !== today && <span className="mt-1 text-sm text-ink-2">{dayShort(r.day)}</span>}
      </div>
      <div className="min-w-0 flex-1">
        <p className="flex items-start gap-2 text-xl font-bold leading-snug tracking-tight text-ink">
          <KindIcon kind={PILL_OF_KIND[item.kind] ?? "task"} size={22} className="mt-0.5" /><span className="line-clamp-2">{item.title}</span></p>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <MeetingPill id={item.id} meeting={item.kind === 3 && item.meeting_id ? { id: item.meeting_id, title: item.meeting ?? "Meeting" } : null} />
          {item.location && <span className="text-xs text-muted">{item.location}</span>}
        </div>
      </div>
      <button type="button" onClick={() => (doIt ? focus(r) : open(r))}
        className="key-primary inline-flex h-10 shrink-0 cursor-pointer items-center gap-2 rounded-control px-4 text-[15px] font-semibold active:scale-[0.97]">
        {doIt ? <><Play size={18} aria-hidden strokeWidth={2.4} /> Focus</> : <>Open <ArrowRight size={18} aria-hidden strokeWidth={2.4} /></>}</button>
    </section>
  );
}

/* ---- the inline quick add for one day: a task or a reminder, an optional time; Enter adds, Esc closes ---- */
function QuickAdd({ day, today, onClose, onAdded }: { day: string; today: string; onClose: () => void; onAdded: (title: string) => void }) {
  const { run } = useLive();
  const [title, setTitle] = useState("");
  const [as, setAs] = useState<"task" | "reminder">("task");
  const [time, setTime] = useState("");
  const add = async () => {
    const t = title.trim();
    if (!t) return;
    const ok = await run(() => as === "task"
      ? api.newTask({ title: t, target_date: day, start_hhmm: time || null })
      : api.addReminder(t, `${day}T${time || (day === today ? hhmmOf(Math.min(23 * 60 + 45, (new Date().getHours() + 1) * 60)) : "09:00")}:00`));
    if (ok !== undefined) { setTitle(""); setTime(""); onAdded(t); }
  };
  return (
    <form data-testid="upcoming-quick-add" className="my-1 flex flex-wrap items-center gap-1.5 rounded-row border border-line bg-surface p-1.5"
      onSubmit={(e) => { e.preventDefault(); void add(); }}
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <input autoFocus value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120}
        aria-label={`New item on ${dayLong(day)}`} placeholder={`Add to ${day === today ? "today" : dayLong(day)}…`}
        className="h-7 min-w-40 flex-1 rounded-control bg-transparent px-2 text-sm text-ink placeholder:text-muted focus:outline-none" />
      <Segmented label="Kind" value={as} onChange={setAs} options={[{ value: "task", label: "Task" }, { value: "reminder", label: "Reminder" }]} />
      <TimeInput value={time} onChange={(e) => setTime(e.target.value)} aria-label="Time (optional)" placeholder="Time" className="h-7 w-24" />
      <Button size="sm" variant="secondary" type="submit" disabled={!title.trim()}>Add</Button>
      <IconButton label="Close" shortcut="Esc" onClick={onClose}><X size={16} aria-hidden /></IconButton>
    </form>
  );
}
