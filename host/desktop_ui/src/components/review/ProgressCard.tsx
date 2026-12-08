import type { FocusStats } from "../../api/review";
import { dayName } from "../../api/review";
import { cn } from "../../lib/utils";
import { Card, CardTitle, Empty } from "../ui/primitives";

/* Progress without guilt (docs/productivity_research.md): finished steps per day as quiet bars, the week as counts.
   No streak and no "missed" day: a day with nothing done is just a short bar, never a gap that is pointed at. */

export function ProgressBars({ stats }: { stats: FocusStats }) {
  const top = Math.max(1, ...stats.days.map((d) => d.steps));
  return (
    <div role="img" aria-label={`Steps done per day, last ${stats.days.length} days`}
      className="flex h-24 items-end gap-1.5">
      {stats.days.map((d, i) => {
        const today = i === stats.days.length - 1;
        return (
          <div key={d.date} className="flex min-w-0 flex-1 flex-col items-center gap-1"
            title={`${dayName(d.date)}: ${d.steps} step${d.steps === 1 ? "" : "s"}, ${d.minutes} min`}>
            <div className="flex h-20 w-full items-end">
              <div className={cn("w-full rounded-t-[4px]", d.steps ? (today ? "bg-accent" : "bg-ok") : "bg-paper-2")}
                style={{ height: `${d.steps ? Math.max(10, (d.steps / top) * 100) : 6}%` }} />
            </div>
            <span className={cn("tabular text-[10px]", today ? "font-semibold text-ink" : "text-muted")}>
              {new Date(`${d.date}T12:00:00`).toLocaleDateString([], { weekday: "narrow" })}</span>
          </div>);
      })}
    </div>
  );
}

export function WeekNumbers({ stats }: { stats: FocusStats }) {
  const n = [
    [stats.week.steps, "steps done"],
    [stats.week.minutes, "minutes of steps"],
    [stats.week.tasks_done, stats.week.tasks_done === 1 ? "task finished" : "tasks finished"],
    [stats.week.active_days, "days with progress"],
  ] as const;
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {n.map(([v, label]) => (
        <div key={label} className="rounded-[10px] bg-paper-2 px-3 py-2.5">
          <dt className="text-xs text-muted">{label}</dt>
          <dd className="tabular font-mono text-2xl font-bold text-ink">{v}</dd>
        </div>))}
    </dl>
  );
}

export function ProgressCard({ stats }: { stats: FocusStats | null }) {
  if (!stats) return <Card aria-label="Your progress"><CardTitle>Your progress</CardTitle><Empty>Loading…</Empty></Card>;
  return (
    <Card aria-label="Your progress">
      <CardTitle aside={<span className="text-xs text-muted">last 7 days</span>}>Your progress</CardTitle>
      <p className="mb-4 text-sm text-ink-2" id="progress-words">{stats.words}</p>
      <WeekNumbers stats={stats} />
      <div className="mt-5">
        <ProgressBars stats={stats} />
        <p className="mt-2 text-xs text-muted">Two weeks of finished steps. Today is the blue bar.</p>
      </div>
      <h3 className="mt-5 mb-2 text-sm font-bold text-ink">Finished this week</h3>
      {stats.finished.length === 0 ? <Empty>No whole task finished yet this week. Every step still counts.</Empty> : (
        <ul className="space-y-0.5">
          {stats.finished.map((t) => (
            <li key={t.id} className="flex items-center gap-3 rounded-[10px] px-2 py-1.5 hover:bg-paper-2">
              <span className="tabular w-24 shrink-0 text-xs text-muted">{dayName(t.day)}</span>
              <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink" title={t.title}>{t.title}</span>
            </li>))}
        </ul>)}
    </Card>
  );
}
