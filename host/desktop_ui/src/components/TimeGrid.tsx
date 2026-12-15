import { AlarmClock, CalendarDays, Check, Repeat, Users } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, ReactNode } from "react";
import type { CalItem, DayItems } from "../api/types";
import { cn, todayIso } from "../lib/utils";

/* The week / 3-day / day grid, in the Today page's language: quiet hour lines, each item a soft rounded card with
   the same kind mark as Today (a square box for a task, a round one for a reminder, an icon for alarms, meetings
   and outside events), the name in 14 px and the time under it. A card is never shorter than its two lines, and
   cards that would touch sit side by side, so no text is hidden under another card.
   Tasks and reminders can be dragged to another time or day; tasks can be resized from their top or bottom edge.
   Everything snaps to 15 minutes. A press without movement is a click (opens the editor). */
export const HOUR_PX = 76;  // the default; the calendar's zoom changes it (HOUR_MIN..HOUR_MAX)
export const HOUR_MIN = 44;
export const HOUR_MAX = 160;
const SNAP = 15;
const DRAG_START_PX = 4;
const MIN_CARD_PX = 60;  // two lines of name + the time, always readable
const KIND_NAME = ["Task", "Reminder", "Alarm", "From a meeting (not decided yet)", "Event"];
/** Card fill per kind: tasks, reminders and alarms on the neutral card; meeting items dashed (not decided); events
 *  in their own pastel so a busy day reads at a glance. */
const CARD = [
  "bg-paper-2 hover:bg-line",
  "bg-paper-2 hover:bg-line",
  "bg-paper-2 hover:bg-line",
  "border border-dashed border-line-strong bg-surface hover:bg-paper-2",
  "bg-tint-event/70 text-tint-event-ink hover:bg-tint-event",
];
const ALLDAY_SHOWN = 3;

const toMin = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));
const fmtHour = (h: number) => new Date(2000, 0, 1, h).toLocaleTimeString([], { hour: "numeric" });
const fmtTime = (min: number) =>
  new Date(2000, 0, 1, Math.floor(min / 60) % 24, min % 60).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** Greedy lane assignment so items that would overlap on screen (their real length or the card's minimum height)
 *  sit side by side instead of on top of each other. */
function layout(items: CalItem[], hourPx: number): { item: CalItem; lane: number; lanes: number }[] {
  const timed = items.filter((i) => i.hhmm).sort((a, b) => toMin(a.hhmm) - toMin(b.hhmm));
  const minCard = Math.ceil((MIN_CARD_PX / hourPx) * 60);
  const laneEnds: number[] = [];
  const placed = timed.map((item) => {
    const start = toMin(item.hhmm);
    let lane = laneEnds.findIndex((end) => end <= start);
    if (lane < 0) lane = laneEnds.length;
    laneEnds[lane] = start + Math.max(item.duration_min, minCard);
    return { item, lane };
  });
  return placed.map((p) => ({ ...p, lanes: Math.max(1, laneEnds.length) }));
}

/** The kind mark, as on Today: tasks and reminders are a box you can tick (it does not start a drag). */
export function KindMark({ item, onToggle, size = 16 }: { item: CalItem; onToggle?: () => void; size?: number }) {
  if (item.kind === 0 || item.kind === 1) {
    const box = cn("grid shrink-0 place-items-center border-2",
      item.kind === 0 ? "rounded-[5px] border-tint-task-sub" : "rounded-full border-tint-reminder-sub",
      (item.priority ?? 0) > 0 && !item.done && "border-today",
      item.done ? "border-ink bg-ink text-paper" : "text-transparent hover:text-muted");
    return onToggle ? (
      <button type="button" aria-label={item.done ? `Mark ${item.title} not done` : `Mark ${item.title} done`}
        title={item.done ? "Mark not done" : "Mark done"} className={box} style={{ width: size, height: size }}
        onPointerDown={(e) => e.stopPropagation()} onClick={(e) => { e.stopPropagation(); onToggle(); }}>
        <Check size={size - 6} strokeWidth={3} aria-hidden /></button>
    ) : <span aria-hidden className={box} style={{ width: size, height: size }} />;
  }
  const Icon = item.kind === 2 ? AlarmClock : item.kind === 3 ? Users : CalendarDays;
  const cls = item.kind === 2 ? "text-tint-alarm-sub" : item.kind === 3 ? "text-muted" : "text-tint-event-sub";
  return <Icon size={size} aria-hidden className={cn("shrink-0", cls)} />;
}

function AllDay({ day, selectedId, onSelect, onToggle, narrow, today = false }: {
  day: DayItems; selectedId: string | null; onSelect: (item: CalItem, date: string) => void;
  onToggle?: (item: CalItem, date: string) => void; narrow: boolean; today?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const items = day.items.filter((i) => !i.hhmm);
  const shown = open ? items : items.slice(0, ALLDAY_SHOWN);
  return (
    <div className={cn("min-h-10 space-y-1 px-1.5 py-1.5", today && "rounded-[12px] bg-today-soft/70")}>
      {shown.map((i) => (
        <div key={i.id} role="button" tabIndex={0} title={i.title} onClick={() => onSelect(i, day.date)}
          onKeyDown={(e) => { if (e.key === "Enter") onSelect(i, day.date); }}
          className={cn("flex cursor-pointer items-start gap-2 rounded-[10px] px-2 py-1.5 text-left", CARD[i.kind],
            selectedId === i.id && "ring-2 ring-ink")}>
          {!narrow && <span className="mt-px"><KindMark item={i} size={14} onToggle={onToggle && (() => onToggle(i, day.date))} /></span>}
          <span className={cn("line-clamp-2 min-w-0 flex-1 break-words text-xs font-semibold leading-[15px]",
            i.done && "text-done line-through")}>{i.title}</span>
        </div>
      ))}
      {items.length > ALLDAY_SHOWN && (
        <button type="button" onClick={() => setOpen(!open)} className="w-full px-2 text-left text-xs font-semibold text-muted hover:text-ink">
          {open ? "Show less" : `+${items.length - ALLDAY_SHOWN} more`}</button>
      )}
    </div>
  );
}

/** How much of the day is done: a small ring next to the day's name (tasks and reminders). */
function DayRing({ items, lit = false }: { items: CalItem[]; lit?: boolean }) {
  const doable = items.filter((i) => i.kind === 0 || i.kind === 1);
  if (!doable.length) return null;
  const done = doable.filter((i) => i.done).length;
  const r = 6, c = 2 * Math.PI * r;
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" role="img" aria-label={`${done} of ${doable.length} done`} className="shrink-0">
      <title>{`${done} of ${doable.length} done`}</title>
      <circle cx="8" cy="8" r={r} fill="none" strokeWidth="2.5" className={lit ? "stroke-on-today/35" : "stroke-line"} />
      <circle cx="8" cy="8" r={r} fill="none" strokeWidth="2.5" className={lit ? "stroke-on-today" : "stroke-today"} strokeLinecap="round"
        strokeDasharray={`${(done / doable.length) * c} ${c}`} transform="rotate(-90 8 8)" />
    </svg>
  );
}

export type CalChange = { item: CalItem; date: string; hhmm: string; minutes: number; resized: boolean };

type Drag = {
  item: CalItem; fromDate: string; mode: "move" | "top" | "bottom"; x0: number; y0: number; pointer: number;
  start: number; dur: number; date: string; moved: boolean;
};

const hhmmOf = (min: number) => `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;

/** Events made in the app move and resize like tasks; synced ones (from the phone) are read-only here. */
const ownEvent = (i: CalItem) => i.kind === 4 && i.external === false;
const canMove = (i: CalItem) => i.kind !== 2 && (i.kind !== 4 || ownEvent(i));
const canResize = (i: CalItem) => i.kind === 0 || ownEvent(i);

export function TimeGrid({ days, selectedId, onSelect, onSlot, onChange, onToggle, hourPx = HOUR_PX, onZoom }: {
  days: DayItems[]; selectedId: string | null; onSelect: (item: CalItem, date: string) => void;
  onSlot: (date: string, hhmm: string) => void; onChange?: (c: CalChange) => void;
  onToggle?: (item: CalItem, date: string) => void;
  /** pixels an hour (zoom); onZoom gets Ctrl + wheel over the grid */
  hourPx?: number; onZoom?: (px: number) => void;
}) {
  const HOUR = hourPx;
  // the grid's visible height in px (null = fit the window), kept between visits
  const [gridH, setGridH] = useState<number | null>(() => {
    const v = Number(localStorage.getItem("pip.calendar.height"));
    return Number.isFinite(v) && v >= 240 ? v : null;
  });
  const keepH = (h: number | null) => {
    setGridH(h);
    try { if (h === null) localStorage.removeItem("pip.calendar.height"); else localStorage.setItem("pip.calendar.height", String(Math.round(h))); }
    catch { /* not kept */ }
  };
  const tallen = (e: ReactPointerEvent<HTMLDivElement>) => {
    const el = e.currentTarget, y0 = e.clientY, h0 = scroller.current?.clientHeight ?? 500;
    el.setPointerCapture(e.pointerId);
    const h = (ev: PointerEvent) => Math.min(2400, Math.max(240, h0 + ev.clientY - y0));
    const mv = (ev: PointerEvent) => setGridH(h(ev));
    const up = (ev: PointerEvent) => { el.removeEventListener("pointermove", mv); el.removeEventListener("pointerup", up); keepH(h(ev)); };
    el.addEventListener("pointermove", mv);
    el.addEventListener("pointerup", up);
  };
  // drag on the hour labels: the hour under the pointer stays under it while the hours stretch
  const stretch = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!onZoom || e.button !== 0) return;
    const el = e.currentTarget, y0 = e.clientY, px0 = hourPx;
    const top = el.getBoundingClientRect().top;
    const hoursAbove = Math.max(0.5, (y0 - top) / px0);
    el.setPointerCapture(e.pointerId);
    const mv = (ev: PointerEvent) => onZoom(Math.min(HOUR_MAX, Math.max(HOUR_MIN, Math.round(px0 + (ev.clientY - y0) / hoursAbove))));
    const up = () => { el.removeEventListener("pointermove", mv); el.removeEventListener("pointerup", up); };
    el.addEventListener("pointermove", mv);
    el.addEventListener("pointerup", up);
  };
  const scroller = useRef<HTMLDivElement>(null);
  const columns = useRef<(HTMLDivElement | null)[]>([]);
  const [drag, setDrag] = useState<Drag | null>(null);
  const dragRef = useRef<Drag | null>(null);
  const setD = (d: Drag | null) => { dragRef.current = d; setDrag(d); };

  const begin = (e: ReactPointerEvent, item: CalItem, date: string, mode: Drag["mode"]) => {
    if (e.button !== 0 || !onChange || !canMove(item) || (mode !== "move" && !canResize(item))) return;
    e.stopPropagation();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    setD({ item, fromDate: date, mode, x0: e.clientX, y0: e.clientY, pointer: e.pointerId, start: toMin(item.hhmm),
      dur: Math.max(SNAP, item.duration_min), date, moved: false });
  };
  const move = (e: ReactPointerEvent) => {
    const d = dragRef.current;
    if (!d || e.pointerId !== d.pointer) return;
    const dy = e.clientY - d.y0;
    if (!d.moved && Math.abs(dy) < DRAG_START_PX && Math.abs(e.clientX - d.x0) < DRAG_START_PX) return;
    const steps = Math.round((dy / HOUR) * 60 / SNAP) * SNAP;
    const s0 = toMin(d.item.hhmm), d0 = Math.max(SNAP, d.item.duration_min), end0 = s0 + d0;
    let start = d.start, dur = d.dur, date = d.date;
    if (d.mode === "move") {
      start = Math.min(24 * 60 - SNAP, Math.max(0, s0 + steps));
      const col = columns.current.findIndex((c) => {
        const r = c?.getBoundingClientRect();
        return !!r && e.clientX >= r.left && e.clientX < r.right;
      });
      if (col >= 0) date = days[col].date;
    } else if (d.mode === "bottom") {
      dur = Math.min(24 * 60 - s0, Math.max(SNAP, d0 + steps));
    } else {
      start = Math.min(end0 - SNAP, Math.max(0, s0 + steps));
      dur = end0 - start;
    }
    setD({ ...d, start, dur, date, moved: true });
  };
  const end = (e: ReactPointerEvent) => {
    const d = dragRef.current;
    if (!d || e.pointerId !== d.pointer) return;
    setD(null);
    if (!d.moved) {
      onSelect(d.item, d.fromDate);
      return;
    }
    const changed = d.start !== toMin(d.item.hhmm) || d.date !== d.fromDate || d.dur !== Math.max(SNAP, d.item.duration_min);
    if (changed && onChange) {
      onChange({ item: d.item, date: d.date, hhmm: hhmmOf(d.start), minutes: d.dur, resized: d.mode !== "move" });
    }
  };
  const timed = days.flatMap((d) => d.items.filter((i) => i.hhmm));
  const startH = Math.min(6, ...timed.map((i) => Math.floor(toMin(i.hhmm) / 60)));
  const endH = Math.min(24, Math.max(23, ...timed.map((i) => Math.ceil((toMin(i.hhmm) + i.duration_min) / 60))));
  const hours = Array.from({ length: endH - startH }, (_, k) => startH + k);
  const [nowMin, setNowMin] = useState(() => new Date().getHours() * 60 + new Date().getMinutes());
  useEffect(() => {
    const t = window.setInterval(() => setNowMin(new Date().getHours() * 60 + new Date().getMinutes()), 60_000);
    return () => window.clearInterval(t);
  }, []);

  useEffect(() => { // Ctrl + wheel zooms the hours (a passive listener cannot stop the page zooming)
    const el = scroller.current;
    if (!el || !onZoom) return;
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      onZoom(Math.min(HOUR_MAX, Math.max(HOUR_MIN, Math.round(hourPx * (e.deltaY < 0 ? 1.12 : 1 / 1.12)))));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [hourPx, onZoom]);

  useEffect(() => { // open at the current time (or 8 am) instead of midnight
    const target = Math.max(0, ((days.some((d) => d.date === todayIso()) ? nowMin / 60 - 1.5 : 8) - startH) * HOUR);
    scroller.current?.scrollTo({ top: target });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [days.length, startH]);

  function renderBlock(item: CalItem, date: string, start: number, durMin: number, lane: number, lanes: number,
                       ghost: boolean): ReactNode {
    const top = (start / 60 - startH) * HOUR + 2;
    const height = Math.max(MIN_CARD_PX, (durMin / 60) * HOUR - 4);
    const range = item.kind === 2 || durMin <= 0 ? fmtTime(start) : `${fmtTime(start)} – ${fmtTime(start + durMin)}`;
    const movable = !!onChange && canMove(item);
    const resizable = !!onChange && canResize(item);
    const narrow = lanes > 2 || (days.length > 3 && lanes > 1) || days.length > 5;  // no room for the mark: the name gets it
    // title lines that fit above the time line (16 px), at 15 px a line
    const lines = Math.max(1, Math.floor((height - 12 - 16) / 15));
    return (
      <div key={item.id} role="button" tabIndex={0} title={`${item.title}\n${range} · ${KIND_NAME[item.kind]}${movable ? " · drag to move" : ""}${resizable ? ", drag an edge to resize" : ""}`}
        aria-label={`${item.title}, ${range}, ${KIND_NAME[item.kind]}`} data-testid="cal-block"
        onPointerDown={(e) => (movable ? begin(e, item, date, "move") : undefined)} onPointerMove={move} onPointerUp={end}
        onPointerCancel={() => setD(null)}
        onClick={() => { if (!movable) onSelect(item, date); }}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(item, date); } }}
        className={cn("absolute z-20 flex select-none gap-2 overflow-hidden rounded-[10px] text-left hover:z-30",
          narrow ? "px-1.5 py-1.5" : "px-2 py-1.5", CARD[item.kind], "gap-1.5",
          movable ? "cursor-grab touch-none" : "cursor-pointer",
          ghost && "z-40 cursor-grabbing shadow-raised ring-2 ring-ink",
          selectedId === item.id && "ring-2 ring-ink")}
        style={{ top, height, left: `calc(${(lane / lanes) * 100}% + 3px)`, width: `calc(${100 / lanes}% - 6px)` }}>
        {resizable && <span aria-hidden className="absolute inset-x-0 top-0 h-1.5 cursor-ns-resize"
          onPointerDown={(e) => begin(e, item, date, "top")} />}
        {!narrow && <span className="mt-px"><KindMark item={item} size={14} onToggle={onToggle && (() => onToggle(item, date))} /></span>}
        <span className="min-w-0 flex-1">
          <span className={cn("block break-words text-xs font-semibold leading-[15px]", item.done && "text-done line-through")}
            style={{ display: "-webkit-box", WebkitBoxOrient: "vertical", WebkitLineClamp: lines, overflow: "hidden" }}>
            {item.title}</span>
          <span className={cn("mt-0.5 flex items-center gap-1 text-xs leading-4",
            item.done ? "text-done" : item.kind === 4 ? "opacity-80" : "font-medium text-today")}>
            <span className="tabular truncate">{range}</span>
            {item.recurring && <Repeat size={11} aria-hidden className="shrink-0" />}
          </span>
        </span>
        {resizable && <span aria-hidden className="absolute inset-x-0 bottom-0 h-2 cursor-ns-resize"
          onPointerDown={(e) => begin(e, item, date, "bottom")} />}
      </div>
    );
  }

  // a week fits beside the day panel on a laptop screen; fewer days get wider columns
  const cols = `60px repeat(${days.length}, minmax(${days.length > 5 ? 92 : days.length > 1 ? 116 : 0}px, 1fr))`;
  return (
    <div className="overflow-x-auto">
      <div className="min-w-fit">
        <div className="grid" style={{ gridTemplateColumns: cols }}>
          <div />
          {days.map((d) => {
            const dt = new Date(`${d.date}T12:00:00`);
            const today = d.date === todayIso();
            const wd = dt.toLocaleDateString([], { weekday: "short" });
            return (
              <div key={d.date} className="px-1 pb-2 pt-1">
                <div aria-current={today ? "date" : undefined}
                  className={cn("flex items-center gap-2 rounded-[12px] px-2 py-1.5",
                    today ? "bg-today text-on-today shadow-card" : "text-ink")}>
                  <span className="tabular text-2xl font-bold leading-none">{dt.getDate()}</span>
                  <span className="min-w-0 leading-tight">
                    <span className={cn("block text-xs font-bold", !today && "text-ink-2")}>{today ? "Today" : wd}</span>
                    {today && <span className="block text-xs font-semibold opacity-85">
                      {wd} · <span className="tabular">{fmtTime(nowMin)}</span></span>}
                  </span>
                  <span className="ml-auto"><DayRing items={d.items} lit={today} /></span>
                </div>
              </div>
            );
          })}
        </div>
        {/* no lines anywhere: the anytime band is a soft fill, hours are spacing and their labels */}
        <div className="mb-2 grid rounded-[12px] bg-paper-2/60" style={{ gridTemplateColumns: cols }}>
          <div className="py-2.5 pr-2 text-right text-xs font-semibold leading-tight text-muted">Anytime</div>
          {days.map((d) => <AllDay key={d.date} day={d} selectedId={selectedId} onSelect={onSelect} onToggle={onToggle}
            narrow={days.length > 5} today={d.date === todayIso()} />)}
        </div>
        <div ref={scroller} className="scroll-soft relative overflow-y-auto"
          style={{ maxHeight: gridH ? `${gridH}px` : "max(380px, calc(100vh - 17rem))" }}>
          <div className="grid" style={{ gridTemplateColumns: cols }}>
            {/* the hour labels are a handle: drag down to make hours taller, up to fit more of the day */}
            <div onPointerDown={stretch} title={onZoom ? "Drag up or down to change the hour height" : undefined}
              className={cn(onZoom && "cursor-row-resize touch-none select-none rounded-[8px] hover:bg-paper-2/70")}>
              {hours.map((h) => (
                <div key={h} className="pr-2 text-right text-xs font-medium text-muted" style={{ height: HOUR }}>
                  <span className="tabular relative -top-2">{h === startH ? "" : fmtHour(h)}</span></div>
              ))}
            </div>
            {days.map((d, di) => (
              <div key={d.date} ref={(el) => { columns.current[di] = el; }}
                className={cn("relative", d.date === todayIso() && "rounded-[12px] bg-today-soft/30")}>
                {d.date === todayIso() && nowMin / 60 > startH && (
                  <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 rounded-t-[12px] bg-today-soft/45"
                    style={{ height: (Math.min(nowMin / 60, endH) - startH) * HOUR }} />)}
                {hours.map((h) => (
                  <div key={h} style={{ height: HOUR }}>
                    {[0, 30].map((mm) => (
                      <button key={mm} aria-label={`Schedule on ${d.date} at ${String(h).padStart(2, "0")}:${mm ? "30" : "00"}`}
                        title={`Add at ${fmtTime(h * 60 + mm)}`}
                        onClick={() => onSlot(d.date, `${String(h).padStart(2, "0")}:${mm ? "30" : "00"}`)}
                        className="block w-full rounded-[8px] hover:bg-paper-2/80" style={{ height: HOUR / 2 }} />
                    ))}
                  </div>
                ))}
                {d.date === todayIso() && nowMin / 60 >= startH && nowMin / 60 <= endH && (
                  <div aria-hidden className="pointer-events-none absolute inset-x-0 z-10 border-t-2 border-today"
                    style={{ top: (nowMin / 60 - startH) * HOUR }}>
                    <span className="tabular absolute -top-[10px] right-1 rounded-full bg-today px-1.5 text-xs font-bold leading-[18px] text-on-today shadow-card">
                      {fmtTime(nowMin)}</span>
                    <span className="absolute -left-[5px] -top-[6px] h-2.5 w-2.5 rounded-full bg-today ring-2 ring-surface" /></div>
                )}
                {layout(d.items, hourPx).map(({ item, lane, lanes }) => {
                  const moving = drag?.moved && drag.item.id === item.id;
                  if (moving && drag.date !== d.date) return null; // shown in the column it is being dragged to
                  return renderBlock(item, d.date, moving ? drag.start : toMin(item.hhmm),
                    moving ? drag.dur : item.duration_min, moving ? 0 : lane, moving ? 1 : lanes, !!moving);
                })}
                {drag?.moved && drag.date === d.date && drag.fromDate !== d.date &&
                  renderBlock(drag.item, d.date, drag.start, drag.dur, 0, 1, true)}
              </div>
            ))}
          </div>
        </div>
        {/* the grid's height: drag the bar under it (kept for next time); double-click goes back to fitting the window */}
        <div role="separator" aria-orientation="horizontal" aria-label="Resize the calendar height" tabIndex={0}
          title="Drag to make the calendar taller or shorter (double-click: fit the window)"
          onPointerDown={tallen} onDoubleClick={() => keepH(null)}
          onKeyDown={(e) => {
            if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
            e.preventDefault();
            keepH(Math.max(240, (gridH ?? scroller.current?.clientHeight ?? 500) + (e.key === "ArrowDown" ? 40 : -40)));
          }}
          className="group flex h-4 cursor-row-resize items-center justify-center">
          <span className="h-1 w-12 rounded-full bg-line transition-colors group-hover:bg-line-strong group-focus-visible:bg-today" /></div>
      </div>
    </div>
  );
}
