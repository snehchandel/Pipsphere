import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { cn, todayIso } from "../lib/utils";

/* The Today page's date picker (docs/BRAND.md §6): a strip of days that scrolls sideways (mouse wheel too), today
   filled red, the chosen day filled ink, a dot under days with something open; above it the month, a week back /
   Today / a week on, and a month calendar for any date further away. */

export function isoOf(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function shiftIso(iso: string, days: number): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + days);
  return isoOf(d);
}

const dateOf = (iso: string) => new Date(`${iso}T12:00:00`);

/** The days the strip shows: a month back and three ahead of today, stretched to keep the chosen day well inside. */
function stripDays(today: string, selected: string): string[] {
  const from = [shiftIso(today, -30), shiftIso(selected, -21)].sort()[0];
  const to = [shiftIso(today, 90), shiftIso(selected, 21)].sort()[1];
  const out: string[] = [];
  for (let iso = from; iso <= to; iso = shiftIso(iso, 1)) out.push(iso);
  return out;
}

export function DateStrip({ selected, onSelect, busy }: {
  selected: string; onSelect: (iso: string) => void; busy?: (iso: string) => boolean;
}) {
  const today = todayIso();
  const days = useMemo(() => stripDays(today, selected), [today, selected]);
  const strip = useRef<HTMLDivElement>(null);
  const first = useRef(true);

  // keep the chosen day in the middle of the strip (at once on first show, gliding after that)
  useLayoutEffect(() => {
    const box = strip.current;
    const el = box?.querySelector<HTMLElement>(`[data-iso="${selected}"]`);
    if (!box || !el) return;
    const left = el.offsetLeft - (box.clientWidth - el.offsetWidth) / 2;
    box.scrollTo({ left, behavior: first.current ? "auto" : "smooth" });
    first.current = false;
  }, [selected, days]);

  // a plain mouse wheel scrolls the strip sideways (React's onWheel is passive, so it can't stop the page scrolling)
  useEffect(() => {
    const box = strip.current;
    if (!box) return;
    const wheel = (e: WheelEvent) => {
      if (Math.abs(e.deltaY) <= Math.abs(e.deltaX) || e.ctrlKey) return;
      e.preventDefault();
      box.scrollBy({ left: e.deltaY });
    };
    box.addEventListener("wheel", wheel, { passive: false });
    return () => box.removeEventListener("wheel", wheel);
  }, []);

  const sel = dateOf(selected);
  // one 32 px line (DESIGN v3 §8 Today): month + arrows, then the days; today is red text with a 2 px underline,
  // the chosen day the one selected style, a dot under days with something open
  return (
    <div className="flex h-8 min-w-0 items-center gap-1">
      <p className="w-28 shrink-0 truncate text-sm font-semibold text-ink">
        {sel.toLocaleDateString([], { month: "long", year: "numeric" })}</p>
      <button type="button" className={navBtn} aria-label="A week back" title="A week back"
        onClick={() => onSelect(shiftIso(selected, -7))}><ChevronLeft size={15} aria-hidden /></button>
      <div ref={strip} role="listbox" aria-label="Choose a day"
        className="relative flex min-w-0 flex-1 gap-0.5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden
          [mask-image:linear-gradient(to_right,transparent,black_1.5rem,black_calc(100%-1.5rem),transparent)]">
        {days.map((iso) => {
          const d = dateOf(iso);
          const isToday = iso === today;
          const isSel = iso === selected;
          const wd = d.toLocaleDateString([], { weekday: "short" }).slice(0, 2);
          return (
            <button key={iso} data-iso={iso} type="button" role="option" aria-selected={isSel}
              aria-label={`${d.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}${isToday ? ", today" : ""}`}
              title={d.getDate() === 1 ? d.toLocaleDateString([], { month: "long" }) : undefined}
              onClick={() => onSelect(iso)}
              className={cn("relative flex h-8 w-12 shrink-0 cursor-pointer items-center justify-center gap-1 rounded-control text-center",
                isSel ? "bg-accent-soft text-ink" : "hover:bg-paper-2", isToday ? "text-today" : !isSel && "text-ink-2",
                d.getDate() === 1 && "border-l border-line-strong")}>
              <span className={cn("text-2xs", isToday ? "text-today" : "text-muted")}>{wd}</span>
              <span className={cn("tabular font-mono text-sm", isToday ? "font-bold underline decoration-2 underline-offset-[5px]" : "font-medium")}>{d.getDate()}</span>
              <span aria-hidden className={cn("absolute bottom-0.5 left-1/2 h-1 w-1 -translate-x-1/2 rounded-full",
                busy?.(iso) ? "bg-muted" : "bg-transparent")} />
            </button>);
        })}
      </div>
      <button type="button" className={navBtn} aria-label="A week on" title="A week on"
        onClick={() => onSelect(shiftIso(selected, 7))}><ChevronRight size={15} aria-hidden /></button>
      <button type="button" disabled={selected === today} onClick={() => onSelect(today)}
        className={cn(navBtn, "w-auto px-2 text-xs font-semibold disabled:opacity-45 disabled:hover:bg-transparent")}>Today</button>
      <MonthPicker selected={selected} onSelect={onSelect} />
    </div>
  );
}

const navBtn = "grid h-7 w-7 shrink-0 cursor-pointer place-items-center rounded-control text-ink-2 hover:bg-paper-2 hover:text-ink";
const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];

/** A month calendar in a popover, Monday first like the Calendar page, for jumping to any date. */
function MonthPicker({ selected, onSelect }: { selected: string; onSelect: (iso: string) => void }) {
  const [open, setOpen] = useState(false);
  const [month, setMonth] = useState(() => selected.slice(0, 7));
  const box = useRef<HTMLDivElement>(null);
  const today = todayIso();

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);

  const first = dateOf(`${month}-01`);
  const lead = (first.getDay() + 6) % 7;
  const cells = Array.from({ length: 42 }, (_, i) => shiftIso(`${month}-01`, i - lead));
  const moveMonth = (n: number) => {
    const d = new Date(first);
    d.setMonth(d.getMonth() + n);
    setMonth(isoOf(d).slice(0, 7));
  };

  return (
    <div ref={box} className="relative">
      <button type="button" aria-label="Pick a date" title="Pick a date" aria-expanded={open} aria-haspopup="dialog"
        onClick={() => { setMonth(selected.slice(0, 7)); setOpen((o) => !o); }}
        className={cn(navBtn, open && "bg-paper-2 text-ink")}><CalendarDays size={15} aria-hidden /></button>
      {open && (
        <div role="dialog" aria-label="Pick a date"
          className="absolute right-0 top-full z-30 mt-1 w-64 rounded-row border border-line bg-surface p-2 shadow-raised">
          <div className="mb-2 flex items-center">
            <button type="button" className={navBtn} aria-label="Previous month" onClick={() => moveMonth(-1)}>
              <ChevronLeft size={17} aria-hidden /></button>
            <p className="flex-1 text-center text-sm font-bold text-ink">
              {first.toLocaleDateString([], { month: "long", year: "numeric" })}</p>
            <button type="button" className={navBtn} aria-label="Next month" onClick={() => moveMonth(1)}>
              <ChevronRight size={17} aria-hidden /></button>
          </div>
          <div className="grid grid-cols-7 gap-0.5 text-center">
            {WEEKDAYS.map((w) => <span key={w} className="pb-1 text-xs font-semibold text-muted">{w}</span>)}
            {cells.map((iso) => {
              const inMonth = iso.startsWith(month);
              const isSel = iso === selected;
              const isToday = iso === today;
              return (
                <button key={iso} type="button" aria-label={dateOf(iso).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", year: "numeric" })}
                  aria-current={isToday ? "date" : undefined} aria-pressed={isSel}
                  onClick={() => { onSelect(iso); setOpen(false); }}
                  className={cn("tabular grid h-8 cursor-pointer place-items-center rounded-inner font-mono text-xs",
                    isSel ? "bg-accent-soft font-semibold text-ink" : inMonth ? "text-ink hover:bg-paper-2" : "text-muted/60 hover:bg-paper-2",
                    isToday && "font-bold text-today underline decoration-2 underline-offset-4")}>
                  {Number(iso.slice(8))}</button>);
            })}
          </div>
          <button type="button" onClick={() => { onSelect(today); setOpen(false); }}
            className="mt-1 h-7 w-full cursor-pointer rounded-control text-xs font-semibold text-ink hover:bg-paper-2">Go to today</button>
        </div>)}
    </div>
  );
}
