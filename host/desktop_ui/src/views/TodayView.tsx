import { AlarmClock, CloudSun } from "lucide-react";
import { Fragment, useState, type ReactNode } from "react";
import { useLive } from "../api/live";
import type { Alarm } from "../api/types";
import { AskDay } from "../components/AskDay";
import { DateStrip, shiftIso } from "../components/DateStrip";
import { NowFocusing } from "../components/NowFocusing";
import { DayPanel, ParkedPanel } from "../components/SidePanels";
import { countOpen, useAgenda } from "../lib/agenda";
import { Pill, type PillKind } from "../components/ui/pill";
import { fmtTemp } from "../components/WeatherCard";
import { cn, localTime, todayIso } from "../lib/utils";

/* Today = the overview (docs/BRAND.md §6): the day strip, the step in focus, then today, the parked tangents and
   tomorrow, with Ask PIP beside them (between today and later on a narrow window). The header line carries the small facts PIP's own screen shows: next alarm and the weather. */

const DAYS = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];

/** The next alarm that will ring today or later (one-off: its time; recurring: today's or the next day's). */
function nextAlarm(alarms: Alarm[], now = new Date()): { when: string; title: string } | null {
  let best: { at: number; when: string; title: string } | null = null;
  const hhmmNow = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
  for (const a of alarms) {
    if (!a.enabled) continue;
    let at: number | null = null;
    let when = a.local_hhmm;
    if (a.schedule_kind === "ONCE" && a.fire_utc) {
      at = new Date(a.fire_utc).getTime();
      if (at < now.getTime()) continue;
      const d = new Date(at);
      when = d.toDateString() === now.toDateString() ? localTime(a.fire_utc)
        : `${d.toLocaleDateString([], { weekday: "short" })} ${localTime(a.fire_utc)}`;
    } else if (a.schedule_kind === "RECURRING" && a.rrule_days) {
      const days = a.rrule_days.split(",");
      for (let k = 0; k < 8 && at === null; k++) {
        const d = new Date(now);
        d.setDate(d.getDate() + k);
        if (!days.includes(DAYS[d.getDay()]) || (k === 0 && a.local_hhmm <= hhmmNow)) continue;
        const [h, m] = a.local_hhmm.split(":").map(Number);
        d.setHours(h, m, 0, 0);
        at = d.getTime();
        if (k > 0) when = `${d.toLocaleDateString([], { weekday: "short" })} ${a.local_hhmm}`;
      }
    }
    if (at !== null && (!best || at < best.at)) best = { at, when, title: a.title };
  }
  return best && { when: best.when, title: best.title };
}

function plural(n: number, word: string) { return `${n} ${word}${n === 1 ? "" : "s"}`; }

function Fact({ icon, children, label }: { icon: ReactNode; children: ReactNode; label: string }) {
  return (
    <span aria-label={label} className="inline-flex items-center gap-1.5 rounded-[var(--radius-tag)] bg-paper-2 px-3 py-1.5
      text-xs font-semibold text-ink-2">{icon}{children}</span>
  );
}

export default function TodayView() {
  const { state } = useLive();
  const [selected, setSelected] = useState(todayIso);
  const h = new Date().getHours();
  const greeting = h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  const alarm = state ? nextAlarm(state.alarms) : null;
  const temp = state?.weather?.out_temp_c10;
  // one list from the host for the strip, the summary and both day panels (lib/agenda.ts): three weeks either side
  const { byDay } = useAgenda(shiftIso(selected, -20), 42);
  const open = countOpen(byDay[selected]);
  const chips: { n: number; label: string; kind: PillKind }[] = [
    { n: open.reminder, label: plural(open.reminder, "reminder"), kind: "reminder" as const },
    { n: open.task, label: plural(open.task, "task"), kind: "task" as const },
    { n: open.meeting, label: `${open.meeting} to decide`, kind: "meeting" as const },
    { n: open.event, label: plural(open.event, "event"), kind: "event" as const },
    { n: open.alarm, label: plural(open.alarm, "alarm"), kind: "alarm" as const },
    { n: open.important, label: `${open.important} important`, kind: "important" as const },
  ].filter((c) => c.n > 0);
  const isToday = selected === todayIso();
  const selectedDate = new Date(`${selected}T12:00:00`);
  const next = shiftIso(selected, 1);
  const nextDate = new Date(`${next}T12:00:00`);
  const dayTitle = isToday ? "Today" : selectedDate.toLocaleDateString([], { weekday: "long" });
  const nextTitle = isToday ? "Tomorrow" : nextDate.toLocaleDateString([], { weekday: "long" });
  const sheet = "flex min-w-0 flex-col rounded-[var(--radius-card)] bg-surface p-6 text-ink sm:p-7";
  return (
    <div className="flex flex-col gap-3 lg:grid lg:grid-cols-[minmax(0,1.45fr)_minmax(300px,0.72fr)] lg:items-start">
      <div className="contents lg:flex lg:min-w-0 lg:flex-col lg:gap-3">
        <section className={cn(sheet, "order-1 lg:order-none")}>
          <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
            <div>
              <h1 className="text-[34px] font-bold leading-tight text-ink">{isToday ? "Today" : dayTitle}</h1>
              <p className="mt-1 text-base text-muted">
                {selectedDate.toLocaleDateString([], { year: "numeric", month: "long", day: "numeric" })}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {alarm && <Fact label="Next alarm" icon={<AlarmClock size={16} aria-hidden className="text-accent-ink" />}>
                <span className="tabular">{alarm.when}</span><span className="max-w-40 truncate font-normal text-muted">{alarm.title}</span></Fact>}
              {temp !== undefined && <Fact label="Weather" icon={<CloudSun size={16} aria-hidden />}>
                <span className="tabular">{fmtTemp(temp)}</span>
                {state?.weather?.place && <span className="font-normal text-muted">{state.weather.place}</span>}</Fact>}
            </div>
          </header>
          <DateStrip selected={selected} onSelect={setSelected}
            busy={(iso) => (byDay[iso] ?? []).some((i) => !i.done && i.kind !== 2)} />
          <p className="mb-5 flex flex-wrap items-center gap-2 rounded-[14px] bg-paper-2 px-4 py-3 text-base text-ink">
            <span>{isToday ? greeting : dayTitle}{chips.length ? (isToday ? ", you have" : " has") : ". Nothing open."}</span>
            {chips.map((c, i) => <Fragment key={c.label}>
              {i > 0 && i === chips.length - 1 && <span>and</span>}
              <Pill kind={c.kind} className="px-2.5 py-0.5 text-[13px]">{c.label}</Pill>
            </Fragment>)}
          </p>
          <div className="mb-6"><NowFocusing /></div>
          <DayPanel flush hideTitle title={dayTitle} day={selected} items={byDay[selected] ?? []} moveTo={next} moveLabel={nextTitle.toLowerCase()} />
        </section>
        <section aria-label="Later" className={cn(sheet, "order-3 gap-8 lg:order-none")}>
          <ParkedPanel flush />
          <DayPanel flush title={nextTitle} day={next} items={byDay[next] ?? []} moveTo={selected} moveLabel={dayTitle.toLowerCase()} />
        </section>
      </div>
      <section aria-label="Ask and your day" className={cn(sheet, "order-2 min-h-[26rem] overflow-hidden lg:order-none lg:sticky lg:top-6 lg:max-h-[calc(100dvh-3rem)] lg:min-h-[calc(100dvh-3rem)]")}>
        <AskDay />
      </section>
    </div>
  );
}
