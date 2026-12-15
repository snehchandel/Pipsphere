import { ArrowRight, CalendarClock, CalendarPlus, Clock, Plus, Search, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { DragEvent, KeyboardEvent as ReactKeyboardEvent, ReactNode, RefObject } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalItem } from "../api/types";
import { CalendarWizard } from "../components/CalendarWizard";
import { PipMark } from "../components/PipMark";
import { KindMark } from "../components/TimeGrid";
import { Button } from "../components/ui/button";
import { Pill, PILL_OF_KIND } from "../components/ui/pill";
import { Empty, FocusReadout, PageHeader, Sheet } from "../components/ui/primitives";
import { homeOf, hrefOf, meetingHref, untilText } from "../lib/links";
import { cn } from "../lib/utils";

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
/** The meter fills over the last three hours before the next item. */
const METER_WINDOW_MIN = 180;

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
  return new Date(2000, 0, 1, Number(hhmm.slice(0, 2)), Number(hhmm.slice(3, 5)))
    .toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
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
  const [notice, setNotice] = useState<{ text: string; undo?: () => Promise<unknown> } | null>(null);
  const [focusKey, setFocusKey] = useState<string | null>(null);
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
  useEffect(() => {
    if (!notice) return;
    const id = window.setTimeout(() => setNotice(null), 8000);
    return () => window.clearTimeout(id);
  }, [notice]);

  const nowMin = hostNow ? Math.floor(hostNow.min + (tick - hostNow.at) / 60_000) : new Date(tick).getHours() * 60 + new Date(tick).getMinutes();

  /* every open item once, in order, with its bucket */
  const rows = useMemo<Row[]>(() => groups.flatMap((g) => g.items.map((item) => {
    const day = item.date || g.date;
    return { key: `${item.kind}:${item.id}:${day}`, item, day, bucket: g.bucket ?? bucketOf(g.date, today) };
  })), [groups, today]);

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

  /* the lit key: the next timed item from now (today after now, else the first timed one on a later day) */
  const next = useMemo(() => rows.find((r) => r.item.hhmm && (r.bucket === "today" ? toMin(r.item.hhmm) >= nowMin
    : r.bucket !== "overdue")) ?? null, [rows, nowMin]);
  const openToday = rows.filter((r) => r.bucket === "today").length;

  /* ---- actions ---- */
  const say = (text: string, undo?: () => Promise<unknown>) => setNotice({ text, undo });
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
    canLater };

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
        className={cn("rounded-[14px] transition-shadow", overDay === day && "ring-2 ring-today")}>
        {opts.title && (
          <div className="group/day flex items-center gap-2 px-2 pb-1 pt-2">
            {opts.title}
            {!list.length && adding !== day && <span className="text-xs text-muted">{overDay === day ? "Drop it here." : "Free"}</span>}
            <Button size="sm" variant="ghost" aria-label={`Add something on ${dayLong(day)}`} title="Add something on this day"
              className="ml-auto h-7 px-2 text-muted opacity-0 hover:text-ink focus-visible:opacity-100 group-hover/day:opacity-100"
              onClick={() => setAdding(day)}><Plus size={14} aria-hidden /></Button>
          </div>)}
        {list.length > 0 ? <ul className="space-y-0.5">{list.map((r) => <UpRow key={r.key} r={r} {...rowProps} />)}</ul>
          : opts.showEmpty && !opts.title && adding !== day && (
            <p className={cn("px-2 text-xs text-muted", opts.compact ? "pb-1" : "py-3")}>
              {overDay === day ? "Drop it here." : opts.compact ? "Free" : "Nothing left today. That's okay."}</p>)}
        {adding === day && <QuickAdd day={day} today={today} onClose={() => setAdding(null)}
          onAdded={(t) => say(`Added “${t}” to ${day === today ? "today" : day === tomorrow ? "tomorrow" : dayShort(day)}`)} />}
      </div>
    );
  };

  const panel = (b: Bucket, title: string, body: ReactNode, aside?: ReactNode, count = inBucket(b).length) => (
    <Sheet aria-label={title} data-testid={`upcoming-${b}`} className="gap-1 !p-5 sm:!p-6">
      <div className="mb-1 flex flex-wrap items-center gap-2 px-2">
        <h2 className={cn("text-lg font-bold", b === "today" ? "text-today" : "text-ink")}>{title}</h2>
        <span className="tabular rounded-[var(--radius-tag)] bg-paper-2 px-2 py-px text-xs font-semibold text-muted">{count}</span>
        {aside && <span className="ml-auto flex items-center gap-2">{aside}</span>}
      </div>
      {body}
    </Sheet>
  );

  const weekDays = daysOf("week");
  const laterDays = daysOf("later").filter((d) => filtered.some((r) => r.day === d) || adding === d);
  const subTitle = (day: string) => (
    <h3 className="text-sm font-semibold text-ink-2">{dayLong(day)}
      <span className="tabular ml-2 text-xs font-medium text-muted">{monthDay(day)}</span></h3>);

  return (
    <>
      <PageHeader title="Upcoming" subtitle={`${rows.length} open in the next ${DAYS} days${connected ? ""
        : " · connect a calendar and events from your phone show up here too"}`} actions={
        <Button size="sm" onClick={() => setWiz(true)}><CalendarPlus size={14} aria-hidden /> Connect a calendar</Button>} />
      {failing.map((f) => <p key={f} role="status" className="mb-3 rounded-[10px] bg-today-soft px-4 py-2.5 text-sm text-today">{f}</p>)}

      {nothingAtAll ? (
        <Sheet data-testid="upcoming-empty" className="items-center gap-3 py-14 text-center">
          <PipMark size={56} />
          <h2 className="text-lg font-bold text-ink">A clear road ahead</h2>
          <p className="max-w-md text-sm text-ink-2">Nothing is planned for the next {DAYS} days. That's a fine place to
            start from: add one small thing, or empty your head into a brain dump and PIP sorts it.</p>
          <div className="mt-2 flex flex-wrap justify-center gap-2">
            <Button variant="primary" onClick={() => setAdding(today)}><Plus size={15} aria-hidden /> Add something for today</Button>
            <Button onClick={() => nav("/voice")}>Brain dump</Button>
          </div>
          {adding && <div className="mt-2 w-full max-w-xl text-left"><QuickAdd day={adding} today={today}
            onClose={() => setAdding(null)} onAdded={(t) => say(`Added “${t}” to today`)} /></div>}
        </Sheet>
      ) : (
        <div className="space-y-5">
          <Sheet className="gap-4">
            {next ? (
              <FocusReadout testId="upcoming-next" label="Next up"
                hero={clock(next.item.hhmm)} title={next.item.title} onOpen={() => open(next)}
                caption={<>{next.bucket === "today" ? untilText((toMin(next.item.hhmm) - nowMin) * 60_000)
                  : next.day === tomorrow ? "Tomorrow" : dayShort(next.day)} · {homeOf(next.item.kind).replace(/s$/, "").toLowerCase()}
                  {snippet(next.item.note) && <> · {snippet(next.item.note)}</>}</>}
                meter={next.bucket === "today" ? 1 - Math.min(METER_WINDOW_MIN, Math.max(0, toMin(next.item.hhmm) - nowMin)) / METER_WINDOW_MIN : undefined}
                meterLabel={`Time until ${next.item.title}`}
                actions={<>
                  {tickable(next.item) && <Button size="sm" variant="primary" onClick={() => void finish(next)}>Done</Button>}
                  <Button size="sm" onClick={() => open(next)}>Open <ArrowRight size={14} aria-hidden /></Button>
                </>} />
            ) : (
              <FocusReadout testId="upcoming-next" label="Next up" hero={openToday} unit="open today"
                title={openToday ? "Nothing at a set time. Pick any one; small is fine." : "Nothing at a set time coming up."} />
            )}
            <Toolbar kind={kind} setKind={setKind} counts={kindCounts} tags={tags} tag={tag} setTag={setTag}
              query={query} setQuery={setQuery} search={search} total={rows.length} />
          </Sheet>

          {notice && (
            <p role="status" data-testid="upcoming-notice" className="flex items-center gap-3 rounded-[10px] bg-surface px-4 py-2.5 text-sm text-ink-2">
              {notice.text}
              {notice.undo && <Button size="sm" variant="ghost" className="h-7 px-2" onClick={() => {
                const u = notice.undo; setNotice(null); if (u) void run(() => u());
              }}>Undo</Button>}
              <button type="button" aria-label="Close" className="ml-auto text-muted hover:text-ink" onClick={() => setNotice(null)}>
                <X size={15} aria-hidden /></button>
            </p>)}

          {filtering && filtered.length === 0 && (
            <Sheet className="items-center gap-3 py-10 text-center">
              <p className="text-sm text-ink-2">Nothing matches{q ? <> “{query.trim()}”</> : " these filters"}.</p>
              <Button size="sm" onClick={() => { setKind(null); setTag(null); setQuery(""); }}>Show everything</Button>
            </Sheet>)}

          <div ref={listRef} className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
            <div className="min-w-0 space-y-5">
              {overdue.length > 0 && panel("overdue", "Overdue", (
                <ul className="space-y-0.5">{overdue.map((r) => <UpRow key={r.key} r={r} {...rowProps} />)}</ul>),
                <>
                  <span className="hidden text-xs text-muted sm:inline">No rush. Pick one, or move them on.</span>
                  {overdue.some((r) => movable(r.item)) && <Button size="sm" variant="ghost" className="h-7 px-2"
                    onClick={allToToday}>All to today</Button>}
                </>)}
              {today && (!filtering || inBucket("today").length > 0) && panel("today", "Today", daySection(today, { showEmpty: true }),
                <>
                  <span className="tabular text-xs font-semibold text-today">{dayShort(today)} · {clock(hhmmOf(Math.min(nowMin, 1439)))}</span>
                  <Button size="sm" variant="ghost" aria-label="Add something today" className="h-7 px-2 text-muted hover:text-ink"
                    onClick={() => setAdding(today)}><Plus size={14} aria-hidden /> Add</Button>
                </>)}
              {today && (!filtering || inBucket("tomorrow").length > 0) && panel("tomorrow", "Tomorrow",
                daySection(tomorrow, { showEmpty: true, compact: true }),
                <>
                  <span className="tabular text-xs text-muted">{dayShort(tomorrow)}</span>
                  <Button size="sm" variant="ghost" aria-label="Add something tomorrow" className="h-7 px-2 text-muted hover:text-ink"
                    onClick={() => setAdding(tomorrow)}><Plus size={14} aria-hidden /> Add</Button>
                </>)}
            </div>
            <div className="min-w-0 space-y-5">
              {weekDays.length > 0 && (!filtering || inBucket("week").length > 0) && panel("week", "This week", (
                <div className="space-y-1">{weekDays.map((d) => daySection(d, { title: subTitle(d), compact: true, showEmpty: !filtering }))}</div>))}
              {(laterDays.length > 0 || !filtering) && panel("later", "Later", laterDays.length ? (
                <div className="space-y-1">{laterDays.map((d) => daySection(d, { title: subTitle(d), compact: true }))}</div>
              ) : <Empty>Nothing further out yet. Drag something here when it can wait.</Empty>)}
            </div>
          </div>

          <p className="meta px-1" aria-hidden>
            <Kbd>j</Kbd> <Kbd>k</Kbd> move · <Kbd>Enter</Kbd> open · <Kbd>x</Kbd> done · <Kbd>l</Kbd> later today ·{" "}
            <Kbd>t</Kbd> tomorrow · <Kbd>w</Kbd> next week · <Kbd>a</Kbd> add · <Kbd>/</Kbd> search · drag a row onto another day</p>
        </div>
      )}
      <CalendarWizard open={wiz} onOpenChange={(o) => { setWiz(o); if (!o) void load(); }} />
    </>
  );
}

function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="tabular rounded-[5px] bg-surface px-1.5 py-px font-mono text-xs font-semibold text-ink-2">{children}</kbd>;
}

/* ---- the filter bar: kinds as a segmented control, tags, search ---- */
function Toolbar({ kind, setKind, counts, tags, tag, setTag, query, setQuery, search, total }: {
  kind: number | null; setKind: (k: number | null) => void; counts: number[]; tags: [string, number][];
  tag: string | null; setTag: (t: string | null) => void; query: string; setQuery: (q: string) => void;
  search: RefObject<HTMLInputElement | null>; total: number;
}) {
  const seg = (active: boolean) => cn("tabular inline-flex h-8 items-center gap-1.5 rounded-[10px] px-3 text-xs font-semibold transition-colors",
    active ? "bg-surface text-ink shadow-[0_1px_2px_rgb(0_0_0/0.08)]" : "text-muted hover:text-ink");
  return (
    <div className="flex flex-wrap items-center gap-3">
      <div role="group" aria-label="Show kind" className="flex flex-wrap gap-0.5 rounded-[12px] bg-paper-2 p-1">
        <button type="button" aria-pressed={kind === null} className={seg(kind === null)} onClick={() => setKind(null)}>
          All <span className="text-muted">{total}</span></button>
        {counts.map((n, k) => n > 0 && (
          <button key={k} type="button" aria-pressed={kind === k} className={seg(kind === k)}
            onClick={() => setKind(kind === k ? null : k)}>{KIND_LABEL[k]} <span className="text-muted">{n}</span></button>))}
      </div>
      {tags.length > 0 && (
        <div role="group" aria-label="Show tag" className="flex flex-wrap items-center gap-1">
          {tags.slice(0, 8).map(([name, n]) => (
            <button key={name} type="button" aria-pressed={tag === name} onClick={() => setTag(tag === name ? null : name)}
              className={cn("tabular inline-flex h-8 items-center gap-1 rounded-[10px] px-2.5 text-xs font-semibold transition-colors",
                tag === name ? "bg-accent-soft text-accent-ink ring-1 ring-accent-line" : "text-ink-2 hover:bg-paper-2")}>
              #{name} <span className="text-muted">{n}</span></button>))}
        </div>)}
      <label className="relative ml-auto min-w-52 flex-1 sm:max-w-72">
        <Search size={15} aria-hidden className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
        <input ref={search} type="search" value={query} placeholder="Search  ( / )" data-testid="upcoming-search"
          aria-label="Search upcoming"
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Escape") { setQuery(""); e.currentTarget.blur(); } }}
          className="h-9 w-full rounded-[10px] bg-paper-2 pl-9 pr-3 text-sm text-ink placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-today" />
      </label>
    </div>
  );
}

/* ---- one row, like Today's ---- */
function UpRow({ r, focusKey, setFocusKey, onKey, finish, snooze, open, canLater }: {
  r: Row; focusKey: string | null; setFocusKey: (k: string) => void;
  onKey: (e: ReactKeyboardEvent<HTMLLIElement>, r: Row) => void; finish: (r: Row) => unknown;
  snooze: (r: Row, how: Snooze) => void; open: (r: Row) => void; canLater: (i: Item) => boolean;
}) {
  const { item } = r;
  const drag = movable(item);
  const note = snippet(item.note);
  const important = item.kind === 0 && (item.priority ?? 0) > 0;
  const when = [r.bucket === "overdue" && r.day ? dayShort(r.day) : "", clock(item.hhmm)].filter(Boolean).join(" · ");
  const act = "h-7 px-2 text-xs text-muted hover:bg-surface hover:text-ink";
  return (
    <li data-row={r.key} data-testid="upcoming-row" tabIndex={focusKey === r.key ? 0 : -1}
      aria-label={`${item.title}${when ? `, ${when}` : ""}`}
      onFocus={(e) => { if (e.target === e.currentTarget) setFocusKey(r.key); }} onKeyDown={(e) => onKey(e, r)}
      draggable={drag} onDragStart={drag ? (e) => {
        e.dataTransfer.setData(MIME, r.key);
        e.dataTransfer.effectAllowed = "move";
      } : undefined}
      title={drag ? "Drag onto another day" : undefined}
      className={cn("group flex items-start gap-3 rounded-[10px] px-2 py-2 outline-none hover:bg-paper-2",
        "focus-visible:bg-paper-2 focus-visible:ring-2 focus-visible:ring-today", drag && "cursor-grab active:cursor-grabbing")}>
      <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center">
        <KindMark item={item} size={18} onToggle={tickable(item) ? () => void finish(r) : undefined} /></span>
      <div className="min-w-0 flex-1">
        <button type="button" tabIndex={-1} onClick={() => open(r)} title={`Open in ${homeOf(item.kind)}`}
          className="block text-left text-sm font-medium leading-snug text-ink [overflow-wrap:anywhere] hover:underline">
          {item.title}</button>
        <div className="mt-1 flex min-w-0 flex-wrap items-center gap-1.5 text-xs text-muted">
          {when && <span className={cn("tabular mr-0.5", r.bucket === "today" && item.hhmm && "font-semibold text-ink-2")}>{when}</span>}
          <Pill kind={PILL_OF_KIND[item.kind] ?? "neutral"} to={hrefOf(item, item.date)} title={`Open in ${homeOf(item.kind)}`}>
            {item.kind === 3 ? "To decide" : undefined}</Pill>
          {item.recurring && <Pill kind="repeat" />}
          {important && <Pill kind="important" />}
          {item.kind === 3 && item.meeting && <Pill kind="meeting" icon={false} title={`Open the meeting ${item.meeting}`}
            to={meetingHref(item.meeting_id, item.meeting)}
            className="max-w-[14rem]">{item.meeting}</Pill>}
          {item.tags?.map((t) => <Pill key={t.id} kind="neutral">{t.name}</Pill>)}
          {item.kind === 4 && item.source && <span className="capitalize">{item.source}</span>}
        </div>
        {note && <p className="mt-1 truncate text-xs text-muted" title={item.note}>{note}</p>}
      </div>
      <span className="flex shrink-0 items-center opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100 group-focus-visible:opacity-100">
        {canLater(item) && (
          <Button size="sm" variant="ghost" tabIndex={-1} className={act} aria-label={`Snooze ${item.title} to later today`}
            title="Later today (l)" onClick={() => snooze(r, "later")}><Clock size={13} aria-hidden /> Later</Button>)}
        {drag && <>
          <Button size="sm" variant="ghost" tabIndex={-1} className={act} aria-label={`Snooze ${item.title} to tomorrow`}
            title="Tomorrow (t)" onClick={() => snooze(r, "tomorrow")}><CalendarClock size={13} aria-hidden /> Tomorrow</Button>
          <Button size="sm" variant="ghost" tabIndex={-1} className={act} aria-label={`Snooze ${item.title} to next week`}
            title="Next week (w)" onClick={() => snooze(r, "week")}>Next week</Button>
        </>}
        <Button size="sm" variant="ghost" tabIndex={-1} className={act} aria-label={`Open ${item.title} in ${homeOf(item.kind)}`}
          title={`Open in ${homeOf(item.kind)} (Enter)`} onClick={() => open(r)}><ArrowRight size={14} aria-hidden /></Button>
      </span>
    </li>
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
    <form data-testid="upcoming-quick-add" className="mt-1 flex flex-wrap items-center gap-2 rounded-[12px] bg-paper-2 p-2"
      onSubmit={(e) => { e.preventDefault(); void add(); }}
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <input autoFocus value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120}
        aria-label={`New item on ${dayLong(day)}`} placeholder={`Add to ${day === today ? "today" : dayLong(day)}…`}
        className="h-9 min-w-40 flex-1 rounded-[10px] bg-surface px-3 text-sm text-ink placeholder:text-muted focus:outline-none focus:ring-2 focus:ring-today" />
      <div role="group" aria-label="Kind" className="flex gap-0.5 rounded-[10px] bg-surface p-0.5">
        {(["task", "reminder"] as const).map((k) => (
          <button key={k} type="button" aria-pressed={as === k} onClick={() => setAs(k)}
            className={cn("h-8 rounded-[8px] px-2.5 text-xs font-semibold",
              as === k ? (k === "task" ? "bg-tint-task text-tint-task-ink" : "bg-tint-reminder text-tint-reminder-ink") : "text-muted hover:text-ink")}>
            {k === "task" ? "Task" : "Reminder"}</button>))}
      </div>
      <input type="time" value={time} onChange={(e) => setTime(e.target.value)} aria-label="Time (optional)"
        className="tabular h-9 rounded-[10px] bg-surface px-2 text-sm text-ink focus:outline-none focus:ring-2 focus:ring-today" />
      <Button size="sm" type="submit" disabled={!title.trim()}>Add</Button>
      <Button size="sm" variant="ghost" type="button" aria-label="Close" className="h-8 px-2" onClick={onClose}><X size={14} aria-hidden /></Button>
    </form>
  );
}
