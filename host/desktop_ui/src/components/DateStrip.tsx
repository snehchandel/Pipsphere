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
  return (
    <div className="mb-5">
      <div className="mb-2 flex items-center gap-1">
        <p className="mr-auto text-base font-bold text-ink">
          {sel.toLocaleDateString([], { month: "long", year: "numeric" })}</p>
        <button type="button" className={navBtn} aria-label="A week back" title="A week back"
          onClick={() => onSelect(shiftIso(selected, -7))}><ChevronLeft size={18} aria-hidden /></button>
        <button type="button" disabled={selected === today} onClick={() => onSelect(today)}
          className={cn(navBtn, "w-auto px-3 text-sm font-semibold disabled:opacity-45 disabled:hover:bg-transparent")}>Today</button>
        <button type="button" className={navBtn} aria-label="A week on" title="A week on"
          onClick={() => onSelect(shiftIso(selected, 7))}><ChevronRight size={18} aria-hidden /></button>
        <MonthPicker selected={selected} onSelect={onSelect} />
      </div>
      <div ref={strip} role="listbox" aria-label="Choose a day"
        className="relative flex gap-1 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden
          [mask-image:linear-gradient(to_right,transparent,black_2rem,black_calc(100%-2rem),transparent)]">
        {days.map((iso) => {
          const d = dateOf(iso);
          const isToday = iso === today;
          const isSel = iso === selected;
          const wd = d.toLocaleDateString([], { weekday: "short" });
          const month = d.getDate() === 1 ? d.toLocaleDateString([], { month: "short" }) : "";
          return (
            <button key={iso} data-iso={iso} type="button" role="option" aria-selected={isSel}
              aria-label={`${d.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}${isToday ? ", today" : ""}`}
              onClick={() => onSelect(iso)}
              className={cn("relative flex w-14 shrink-0 flex-col items-center rounded-[14px] pb-2 pt-1.5 text-center",
                isSel && isToday ? "bg-today text-on-today"
                  : isSel ? "bg-ink text-paper"
                    : isToday ? "text-today ring-2 ring-inset ring-today hover:bg-today-soft"
                      : "text-muted hover:bg-paper-2 hover:text-ink")}>
              <span className={cn("h-4 text-[11px] font-bold leading-4", !isSel && "text-today")}>{month}</span>
              <span className="text-sm font-semibold">{wd}</span>
              <span className="tabular text-2xl font-bold leading-tight">{d.getDate()}</span>
              <span aria-hidden className={cn("mt-1 h-1.5 w-1.5 rounded-full",
                busy?.(iso) ? (isSel ? "bg-current" : "bg-line-strong") : "bg-transparent")} />
            </button>);
        })}
      </div>
    </div>
  );
}

const navBtn = "grid h-8 w-8 place-items-center rounded-[10px] text-ink-2 hover:bg-paper-2 hover:text-ink";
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
        className={cn(navBtn, open && "bg-paper-2 text-ink")}><CalendarDays size={17} aria-hidden /></button>
      {open && (
        <div role="dialog" aria-label="Pick a date"
          className="absolute right-0 top-full z-30 mt-2 w-[18.5rem] rounded-[16px] border border-line bg-surface p-3 shadow-[var(--shadow-raised)]">
          <div className="mb-2 flex items-center">
            <button type="button" className={navBtn} aria-label="Previous month" onClick={() => moveMonth(-1)}>
              <ChevronLeft size={17} aria-hidden /></button>
            <p className="flex-1 text-center text-sm font-bold text-ink">
              {first.toLocaleDateString([], { month: "long", year: "numeric" })}</p>
            <button type="button" className={navBtn} aria-label="Next month" onClick={() => moveMonth(1)}>
              <ChevronRight size={17} aria-hidden /></button>
          </div>
          <div className="grid grid-cols-7 gap-0.5 text-center">
            {WEEKDAYS.map((w) => <span key={w} className="pb-1 text-[11px] font-semibold text-muted">{w}</span>)}
            {cells.map((iso) => {
              const inMonth = iso.startsWith(month);
              const isSel = iso === selected;
              const isToday = iso === today;
              return (
                <button key={iso} type="button" aria-label={dateOf(iso).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", year: "numeric" })}
                  aria-current={isToday ? "date" : undefined} aria-pressed={isSel}
                  onClick={() => { onSelect(iso); setOpen(false); }}
                  className={cn("tabular grid h-9 place-items-center rounded-[10px] text-sm font-semibold",
                    isSel && isToday ? "bg-today text-on-today"
                      : isSel ? "bg-ink text-paper"
                        : isToday ? "text-today ring-2 ring-inset ring-today"
                          : inMonth ? "text-ink hover:bg-paper-2" : "text-muted/60 hover:bg-paper-2")}>
                  {Number(iso.slice(8))}</button>);
            })}
          </div>
          <button type="button" onClick={() => { onSelect(today); setOpen(false); }}
            className="mt-2 w-full rounded-[10px] py-1.5 text-sm font-semibold text-today hover:bg-today-soft">Go to today</button>
        </div>)}
    </div>
  );
}
