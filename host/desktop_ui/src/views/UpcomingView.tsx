import { Check } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalItem } from "../api/types";
import { CalendarWizard } from "../components/CalendarWizard";
import { Button } from "../components/ui/button";
import { Pill, PILL_OF_KIND } from "../components/ui/pill";
import { Empty, PageHeader } from "../components/ui/primitives";
import { cn } from "../lib/utils";

/* Upcoming = the next 30 days as one feed, overdue work first. Asking about it happens on Today (Ask PIP). */

const KIND = ["Task", "Reminder", "Alarm", "Meeting item", "Event"];
const BOX = ["rounded-[5px] border-tint-task-sub", "rounded-full border-tint-reminder-sub"];
const DOT = ["", "", "bg-tint-alarm-sub", "bg-tint-reminder-sub", "bg-today"];

type Item = CalItem & { date?: string };

function dayLabel(iso: string) {
  return new Date(`${iso}T12:00:00`).toLocaleDateString([], { month: "short", day: "numeric" });
}

export default function UpcomingView() {
  const { run, state } = useLive();
  const [groups, setGroups] = useState<{ date: string; label: string; items: Item[] }[]>([]);
  const [wiz, setWiz] = useState(false);
  const [connected, setConnected] = useState(true);
  const [failing, setFailing] = useState<string[]>([]);
  const load = useCallback(() => api.upcoming(30).then((r) => setGroups(r.groups)).catch(() => undefined), []);
  useEffect(() => { void load(); }, [load, state?.revision]);
  useEffect(() => {
    api.calendarSync().then((s) => {
      setConnected(s.accounts.length > 0);
      // a calendar that stopped syncing says why (sign-in refused, no connection...), instead of going quiet
      setFailing(s.accounts.filter((a) => a.last_error).map((a) =>
        `${a.provider === "icloud" ? "iCloud" : a.provider === "google" ? "Google" : a.label} calendar isn't syncing: ${a.last_error}`));
    }).catch(() => setConnected(true));
  }, [wiz, state?.revision]);

  /** Tasks and reminders can be ticked off here; a repeating task is done for that one day. */
  const markDone = async (item: Item, day: string) => {
    if (item.kind === 1) await run(() => api.patchReminder(item.id, { done: true }));
    else if (item.recurring) await run(() => api.occurTask(item.id, day, true));
    else await run(() => api.patchTask(item.id, { status: "COMPLETED" }));
    void load();
  };

  return (
    <>
      <PageHeader title="Upcoming" subtitle={connected ? "The next 30 days"
        : "The next 30 days · connect a calendar and events from your phone show up here too"} actions={
        <Button size="sm" onClick={() => setWiz(true)}>Connect a calendar</Button>} />
      {failing.map((f) => <p key={f} role="status" className="mb-3 rounded-[10px] bg-today-soft px-4 py-2.5 text-sm text-today">{f}</p>)}
      <div className="space-y-5 rounded-[var(--radius-card)] bg-surface px-4 py-5 text-ink sm:px-6">
        {groups.filter((g) => g.items.length > 0 || g.label === "Today").map((g) => (
          <section key={g.label + g.date} aria-label={g.label}>
            <h2 className={cn("mb-2 text-base font-bold", g.label === "Today" ? "text-today" : "text-ink")}>
              {g.label}{g.date && <span className="ml-2 text-sm font-medium text-muted">{dayLabel(g.date)}</span>}</h2>
            {g.items.length === 0 ? <Empty>Nothing on this day.</Empty> : (
              <ul className="space-y-0.5">
                {g.items.map((item) => {
                  const tickable = item.kind === 0 || item.kind === 1;
                  const day = item.date || g.date;
                  return (
                    <li key={item.id + item.hhmm} className="group flex items-center gap-3 rounded-[10px] px-2 py-1.5 hover:bg-paper-2">
                      <span className={cn("tabular w-12 shrink-0 text-sm font-semibold", item.kind === 4 ? "text-today" : "text-muted")}>
                        {item.hhmm || "any"}</span>
                      {tickable ? (
                        <button type="button" aria-label={`Mark ${item.title} done`} title="Mark done"
                          onClick={() => void markDone(item, day)}
                          className={cn("grid h-5 w-5 shrink-0 place-items-center border-2 text-transparent hover:border-ink hover:text-ink", BOX[item.kind])}>
                          <Check size={12} strokeWidth={3} aria-hidden /></button>
                      ) : <span aria-hidden className="grid h-5 w-5 shrink-0 place-items-center">
                        <span className={cn("h-2 w-2 rounded-full", DOT[item.kind] || "bg-muted")} /></span>}
                      <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink" title={item.title}>{item.title}</span>
                      {g.label === "Overdue" && item.date && <span className="shrink-0 text-xs text-muted">{dayLabel(item.date)}</span>}
                      {item.tags?.map((t) => <Pill key={t.id} kind="neutral" className="shrink-0">{t.name}</Pill>)}
                      <Pill kind={PILL_OF_KIND[item.kind] ?? "neutral"} className="shrink-0">{KIND[item.kind] ?? "Item"}</Pill>
                    </li>);
                })}
              </ul>)}
          </section>))}
      </div>
      <CalendarWizard open={wiz} onOpenChange={(o) => { setWiz(o); if (!o) void load(); }} />
    </>
  );
}
