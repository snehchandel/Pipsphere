import { VoiceOffer } from "../components/VoiceOffer";
import { AlarmClock, ArrowRight, CloudSun, Play } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Alarm } from "../api/types";
import { DateStrip, shiftIso } from "../components/DateStrip";
import { NowFocusing } from "../components/NowFocusing";
import { DayPanel, ParkedPanel, focusItem } from "../components/SidePanels";
import { Button } from "../components/ui/button";
import { Panel, TopBar } from "../components/ui/shell";
import { countOpen, useAgenda } from "../lib/agenda";
import { fmtTemp } from "../components/WeatherCard";
import { cn, localTime, todayIso } from "../lib/utils";
import { formatDate, formatTime } from "../lib/format";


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
        if (k > 0) when = `${d.toLocaleDateString([], { weekday: "short" })} ${formatTime(a.local_hhmm)}`;
      }
    }
    if (at !== null && (!best || at < best.at)) best = { at, when, title: a.title };
  }
  return best && { when: best.when, title: best.title };
}

/* The day's counts (ADR-071): one tile per kind with a large number, in the kind's colour; a tile opens its tab. */
const COUNT_TILES = [
  { key: "task", one: "Task", many: "Tasks", to: "/tasks", dot: "bg-kind-task" },
  { key: "reminder", one: "Reminder", many: "Reminders", to: "/reminders", dot: "bg-kind-reminder" },
  { key: "meeting", one: "To decide", many: "To decide", to: "/meetings", dot: "bg-kind-meeting" },
  { key: "event", one: "Event", many: "Events", to: "/calendar", dot: "bg-kind-event" },
] as const;

function DayCounts({ open, label, alarm }: { open: ReturnType<typeof countOpen>; label: string; alarm: { when: string; title: string } | null }) {
  return (
    <ul aria-label={label ? `Open: ${label}` : "Nothing open"} className="grid grid-cols-2 gap-2 sm:grid-cols-5">
      {COUNT_TILES.map((t) => {
        const n = open[t.key];
        return (
          <li key={t.key}>
            <Link to={t.to} className={cn("group flex h-full flex-col gap-1 rounded-row bg-paper px-3 py-2.5 transition-colors hover:bg-paper-2", !n && "opacity-60")}>
              <span className="flex items-center gap-1.5 text-xs font-semibold text-muted"><span aria-hidden className={cn("h-2 w-2 rounded-full", t.dot)} />{n === 1 ? t.one : t.many}</span>
              <span className="tabular text-[28px] font-bold leading-none tracking-tight text-ink">{n}</span>
            </Link>
          </li>);
      })}
      <li>
        <Link to="/alarms" title={alarm ? `Next alarm: ${alarm.title}` : "Alarms"} className={cn("flex h-full flex-col gap-1 rounded-row bg-paper px-3 py-2.5 transition-colors hover:bg-paper-2", !alarm && "opacity-60")}>
          <span className="flex items-center gap-1.5 text-xs font-semibold text-muted"><span aria-hidden className="h-2 w-2 rounded-full bg-kind-alarm" />Next alarm</span>
          <span className={cn("tabular truncate font-bold leading-[28px] tracking-tight text-ink", (alarm?.when.length ?? 0) > 6 ? "text-lg" : "text-[22px]")} title={alarm?.when}>{alarm ? alarm.when : "None"}</span>
        </Link>
      </li>
    </ul>
  );
}

function plural(n: number, word: string) { return `${n} ${word}${n === 1 ? "" : "s"}`; }

/* Today (DESIGN v3 §8): the top bar carries the date, the day's counts as muted numbers, the next alarm and the
   weather, and the one primary button, Start focus. Below: the one-line date strip, the focus strip (the view's
   focal point) and the day's rows; Parked and Tomorrow fold to their headers on the right. */
export default function TodayView() {
  const { state, run } = useLive();
  const nav = useNavigate();
  const [selected, setSelected] = useState(todayIso);
  const alarm = state ? nextAlarm(state.alarms) : null;
  const temp = state?.weather?.out_temp_c10;
  // one list from the host for the strip, the counts and both day panels (lib/agenda.ts): three weeks either side
  const { byDay } = useAgenda(shiftIso(selected, -20), 42);
  const open = countOpen(byDay[selected]);
  const counts = [
    open.task && plural(open.task, "task"), open.reminder && plural(open.reminder, "reminder"),
    open.meeting && `${open.meeting} to decide`, open.event && plural(open.event, "event"), open.alarm && plural(open.alarm, "alarm"),
  ].filter(Boolean).join(" · ");
  const isToday = selected === todayIso();
  const selectedDate = new Date(`${selected}T12:00:00`);
  const next = shiftIso(selected, 1);
  const nextDate = new Date(`${next}T12:00:00`);
  const dayTitle = isToday ? "Today" : selectedDate.toLocaleDateString([], { weekday: "long" });
  const nextTitle = isToday ? "Tomorrow" : nextDate.toLocaleDateString([], { weekday: "long" });
  const task = state?.active_task;
  const running = state?.timer.state === "RUNNING" || state?.ui_state === "BREAK";
  const firstOpen = (byDay[todayIso()] ?? []).find((i) => !i.done && (i.kind === 0 || i.kind === 1));
  const startFocus = () => {
    if (running) { nav("/focus"); return; }
    if (task) { void run(() => api.timer("start")); return; }
    if (firstOpen) { void focusItem(run, { kind: firstOpen.kind === 1 ? "reminder" : "task", id: firstOpen.id }); return; }
    nav("/focus");
  };
  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_340px]">
      <TopBar title={dayTitle} meta={formatDate(selected, "short")}
        tip="Today: the day strip, the step in focus, then today's items. Parked and Tomorrow are on the right."
        primary={<Button variant="primary" onClick={startFocus} aria-keyshortcuts="Space" title="Start focus (Space)">
          {running ? <><ArrowRight size={16} aria-hidden /> Open focus</> : <><Play size={16} aria-hidden /> Start focus</>}</Button>}>
        {alarm && <span aria-label="Next alarm" className="hidden items-center gap-1 text-xs text-muted lg:inline-flex" title={`Next alarm: ${alarm.title}`}>
          <AlarmClock size={15} aria-hidden /><span className="tabular font-mono text-ink-2">{alarm.when}</span></span>}
        {temp !== undefined && <span aria-label="Weather" className="hidden items-center gap-1 text-xs text-muted lg:inline-flex" title={state?.weather?.place ?? "Weather"}>
          <CloudSun size={15} aria-hidden /><span className="tabular font-mono text-ink-2">{fmtTemp(temp)}</span></span>}
      </TopBar>
      <VoiceOffer onlyWanted className="xl:col-span-2" why="Something here is meant to be spoken (a wake-up alarm or your day summary), but this computer has no voice yet." />
      <Panel className="gap-3 p-4">
        <DateStrip selected={selected} onSelect={setSelected} load={(iso) => countOpen(byDay[iso])} />
        <DayCounts open={open} label={counts} alarm={isToday ? alarm : null} />
        {isToday && <NowFocusing />}
        <DayPanel flush title={dayTitle} day={selected} items={byDay[selected] ?? []} moveTo={next} moveLabel={nextTitle.toLowerCase()}
          litFirst={isToday} />
      </Panel>
      <section aria-label="Later" className="flex min-w-0 flex-col gap-3">
        <Panel list><ParkedPanel flush fold="parked" /></Panel>
        <Panel list><DayPanel flush title={nextTitle} day={next} items={byDay[next] ?? []} moveTo={selected} moveLabel={dayTitle.toLowerCase()} fold="tomorrow" /></Panel>
      </section>
    </div>
  );
}
