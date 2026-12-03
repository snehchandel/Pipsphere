import { AlarmClock, CloudSun } from "lucide-react";
import type { ReactNode } from "react";
import { useLive } from "../api/live";
import type { Alarm } from "../api/types";
import { BrainDumpBar } from "../components/BrainDumpBar";
import { DaySummaryCard } from "../components/DaySummaryCard";
import { NowFocusing } from "../components/NowFocusing";
import { DayPanel, ParkedPanel } from "../components/SidePanels";
import { fmtTemp } from "../components/WeatherCard";
import { localTime } from "../lib/utils";

/* Today = the overview (docs/BRAND.md §6): a slim capture bar, the raised step in focus, then today, the parked
   tangents and tomorrow. The header line carries the small facts PIP's own screen shows: next alarm and the weather. */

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

function Fact({ icon, children, label }: { icon: ReactNode; children: ReactNode; label: string }) {
  return (
    <span aria-label={label} className="inline-flex items-center gap-1.5 rounded-full bg-paper-2 px-3 py-1.5
      text-xs font-semibold text-ink-2">{icon}{children}</span>
  );
}

export default function TodayView() {
  const { state } = useLive();
  const h = new Date().getHours();
  const greeting = h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
  const alarm = state ? nextAlarm(state.alarms) : null;
  const temp = state?.weather?.out_temp_c10;
  return (
    <>
      <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="meta">
            {new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}</p>
          <h1 className="mt-0.5 text-[26px] font-extrabold leading-tight tracking-[-0.02em]">{greeting}</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          {alarm && <Fact label="Next alarm" icon={<AlarmClock size={13} aria-hidden className="text-accent-ink" />}>
            <span className="tabular">{alarm.when}</span><span className="max-w-40 truncate font-normal text-muted">{alarm.title}</span></Fact>}
          {temp !== undefined && <Fact label="Weather" icon={<CloudSun size={13} aria-hidden />}>
            <span className="tabular">{fmtTemp(temp)}</span>
            {state?.weather?.place && <span className="font-normal text-muted">{state.weather.place}</span>}</Fact>}
        </div>
      </header>
      {/* capture first but slim, then the raised focus card (BRAND.md §6) */}
      <div className="mb-5"><BrainDumpBar /></div>
      <div className="mb-5"><NowFocusing /></div>
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <DayPanel title="Today" offset={0} />
        <div className="space-y-5">
          <DaySummaryCard />
          <ParkedPanel />
          <DayPanel title="Tomorrow" offset={1} />
        </div>
      </div>
    </>
  );
}
