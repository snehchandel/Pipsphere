import { ArrowRight, Package, Sparkles, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { useLive } from "../../api/live";
import type { WeeklyFacts } from "../../api/review";
import { dayName, nextMonday, review } from "../../api/review";
import { Button } from "../ui/button";
import { KindIcon, MeetingPill, PILL_OF_KIND } from "../ui/pill";
import { Card, CardTitle, Empty, Input, Label, Textarea } from "../ui/primitives";
import { ProgressBars, WeekNumbers } from "./ProgressCard";

/* Weekly review (docs/productivity_research.md #2): look back kindly, empty the parked inbox, catch loose ends,
   look ahead at the next 7 days and pick up to three intentions for the week. Ten minutes, not an audit. */

const KIND = ["Task", "Reminder", "Alarm"];

export function WeeklyReview() {
  const { state, run } = useLive();
  const [f, setF] = useState<WeeklyFacts | null>(null);
  const [kept, setKept] = useState<Set<string>>(new Set());
  const [goals, setGoals] = useState(["", "", ""]);
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState(false);
  const shown = useRef("");
  const load = useCallback(() => review.weekly().then((x) => {
    setF(x);
    if (x.record && x.record.done_at !== shown.current) { // a review done earlier this week opens with what was written
      shown.current = x.record.done_at;
      const g = x.record.intentions ?? [];
      setGoals([g[0] ?? "", g[1] ?? "", g[2] ?? ""]);
      setNote(x.record.note ?? "");
    }
  }).catch(() => undefined), []);
  useEffect(() => { void load(); }, [load, state?.revision]);

  if (!f) return <Card aria-label="Weekly review"><Empty>Loading…</Empty></Card>;
  const inbox = f.parked.filter((p) => !kept.has(p.id));
  const save = async () => {
    const r = await run(() => review.saveWeek(goals, note));
    if (r) { setSaved(true); void load(); }
  };

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
      <div className="space-y-5">
        <Card aria-label="This week">
          <CardTitle aside={<span className="text-xs text-muted">week of {dayName(f.week_start)}</span>}>1. Look back</CardTitle>
          <p className="mb-4 text-sm text-ink-2">{f.stats.words}</p>
          <WeekNumbers stats={f.stats} />
          <div className="mt-4"><ProgressBars stats={f.stats} /></div>
          {f.last_week?.intentions && f.last_week.intentions.length > 0 && (
            <div className="mt-4">
              <h3 className="mb-1 text-sm font-bold text-ink">Last week you meant to</h3>
              <ul className="list-inside list-disc text-sm text-ink-2">
                {f.last_week.intentions.map((g) => <li key={g}>{g}</li>)}</ul>
              <p className="mt-1 text-xs text-muted">Whatever happened with them, you can carry any of them into this week.</p>
            </div>)}
        </Card>
        <Card aria-label="Parked inbox">
          <CardTitle aside={<span className="tabular text-xs text-muted">{inbox.length}</span>}>2. Empty the parked inbox</CardTitle>
          <p className="mb-3 text-xs text-muted">Each parked thought gets a decision: do it today, keep it parked, or let it go.</p>
          {inbox.length === 0 ? <Empty>The inbox is empty. Nothing is waiting on you.</Empty> : (
            <ul className="space-y-0.5">
              {inbox.map((p) => (
                <li key={p.id} className="group flex flex-wrap items-center gap-2 rounded-control px-2 py-1.5 hover:bg-paper-2">
                  <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink" title={p.note || p.title}>{p.title}</span>
                  <span className="tabular shrink-0 text-xs text-muted">{p.age_days === 0 ? "today" : `${p.age_days} d`}</span>
                  <span className="flex shrink-0 gap-1">
                    <Button size="sm" variant="ghost" aria-label={`Do ${p.title} today`}
                      title={p.has_steps ? "Back to today with its steps" : "Kimi breaks it into steps for today"}
                      onClick={() => void run(() => api.promoteParked(p.id)).then(() => load())}>
                      <ArrowRight size={16} aria-hidden /> Today</Button>
                    <Button size="sm" variant="ghost" aria-label={`Keep ${p.title} parked`}
                      onClick={() => setKept((k) => new Set(k).add(p.id))}>
                      <Package size={16} aria-hidden /> Keep</Button>
                    <Button size="sm" variant="ghost" aria-label={`Let go of ${p.title}`}
                      onClick={() => void run(() => api.dismissParked(p.id)).then(() => load())}>
                      <Trash2 size={16} aria-hidden /> Let go</Button>
                  </span>
                </li>))}
            </ul>)}
        </Card>
        <Card aria-label="Loose ends">
          <CardTitle>3. Loose ends</CardTitle>
          {f.overdue.length === 0 && f.meeting_items_total === 0 ? <Empty>No loose ends. Everything has a place.</Empty> : null}
          {f.overdue.length > 0 && (
            <ul className="mb-3 space-y-0.5">
              {f.overdue.map((i) => (
                <li key={i.id} className="group flex flex-wrap items-center gap-2 rounded-control px-2 py-1.5 hover:bg-paper-2">
                  <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink" title={i.title}>{i.title}</span>
                  {i.date && <span className="shrink-0 text-xs text-muted">from {dayName(i.date)}</span>}
                  <span className="flex shrink-0 gap-1">
                    <Button size="sm" variant="ghost" aria-label={`Move ${i.title} to today`}
                      onClick={() => void run(() => api.agendaMove("task", i.id, f.today)).then(() => load())}>Today</Button>
                    <Button size="sm" variant="ghost" aria-label={`Move ${i.title} to next week`}
                      onClick={() => void run(() => api.agendaMove("task", i.id, nextMonday(f.today))).then(() => load())}>Next week</Button>
                    <Button size="sm" variant="ghost" aria-label={`Park ${i.title}`}
                      onClick={() => void run(() => api.agendaPark("task", i.id)).then(() => load())}>Park</Button>
                  </span>
                </li>))}
            </ul>)}
          {f.meeting_items_total > 0 && (
            <div className="rounded-control bg-paper-2 px-3 py-2.5 text-sm text-ink-2">
              {f.meeting_items_total} meeting action item{f.meeting_items_total === 1 ? "" : "s"} of yours still to decide
              {f.meeting_items[0] && <>, like “{f.meeting_items[0].task}”</>}.{" "}
              <Link to="/meetings" className="font-semibold text-accent-ink underline-offset-2 hover:underline">Open Meetings</Link>
            </div>)}
        </Card>
      </div>
      <div className="space-y-5">
        <Card aria-label="Next 7 days">
          <CardTitle>4. Look ahead</CardTitle>
          {f.upcoming.every((d) => d.items.length === 0) ? <Empty>The next 7 days are open.</Empty> : (
            <div className="space-y-3">
              {f.upcoming.filter((d) => d.items.length > 0).map((d) => (
                <section key={d.date} aria-label={dayName(d.date, true)}>
                  <h3 className="mb-1 text-sm font-bold text-ink">{dayName(d.date, true)}</h3>
                  <ul className="space-y-0.5">
                    {d.items.slice(0, 5).map((i) => (
                      <li key={i.id + i.hhmm} className="flex items-center gap-3 rounded-control px-2 py-1 hover:bg-paper-2">
                        <KindIcon kind={PILL_OF_KIND[i.kind] ?? "task"} label={i.kind === 3 ? "Meeting item to decide" : KIND[i.kind]} />
                        <span className="tabular w-12 shrink-0 text-xs font-semibold text-muted">{i.hhmm || "any"}</span>
                        <span className="min-w-0 flex-1 truncate text-sm text-ink" title={i.title}>{i.title}</span>
                        <MeetingPill id={i.id} className="max-w-[12rem] shrink-0" />
                      </li>))}
                    {d.items.length > 5 && <li className="px-2 text-xs text-muted">+{d.items.length - 5} more</li>}
                  </ul>
                </section>))}
            </div>)}
        </Card>
        <Card aria-label="This week's intentions">
          <CardTitle>5. Up to three intentions</CardTitle>
          <p className="mb-3 text-xs text-muted">What would make this week feel good? Three at most, small is fine.</p>
          <div className="space-y-2">
            {goals.map((g, n) => (
              <Input key={n} aria-label={`Intention ${n + 1}`} value={g} maxLength={120}
                placeholder={["Finish the first draft", "Walk after lunch", "Call the landlord"][n]}
                onChange={(e) => setGoals((all) => all.map((x, k) => (k === n ? e.target.value : x)))} />))}
          </div>
          <Label htmlFor="week-note" className="mt-3">A note to yourself</Label>
          <Textarea id="week-note" value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)}
            placeholder="Go easy on Wednesday: two meetings" className="min-h-16" />
          <Button variant="secondary" className="mt-4 w-full" onClick={() => void save()}>
            <Sparkles size={18} aria-hidden /> Finish the review</Button>
          {(saved || f.record) && <p role="status" className="mt-3 rounded-control bg-ok-soft px-3 py-2 text-sm text-ok">
            Weekly review done. Your intentions are saved for this week.</p>}
        </Card>
      </div>
    </div>
  );
}
