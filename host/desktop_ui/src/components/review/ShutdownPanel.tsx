import { ArrowRight, Check, CircleCheck, Moon, Package } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import { useLive } from "../../api/live";
import type { ReviewItem, ShutdownFacts } from "../../api/review";
import { dayName, review } from "../../api/review";
import { Button } from "../ui/button";
import { KindIcon, MeetingPill, PILL_OF_KIND } from "../ui/pill";
import { Card, CardTitle, Empty, Input, Label, Textarea } from "../ui/primitives";
import { formatTime } from "../../lib/format";
import { Checkbox, Select, TimeInput } from "../ui/controls";

/* End-of-day shutdown (docs/productivity_research.md #1): see what got done, give every open item a place, write
   where you left off and plan the first thing for tomorrow as "when-then". A plan for an unfinished task is what
   lets the mind stop holding on to it (Masicampo & Baumeister 2011). */

const KIND = ["Task", "Reminder", "Alarm"];

function doneAt(utc?: string): string {
  return utc ? formatTime(new Date(utc)) : "";
}

function OpenRow({ item, today, tomorrow, onDone }: { item: ReviewItem; today: string; tomorrow: string;
  onDone: (what: string) => void }) {
  const { run } = useLive();
  const kind = item.kind === 1 ? "reminder" : "task";
  const act = async (what: "tomorrow" | "park" | "done") => {
    if (what === "tomorrow") await run(() => api.agendaMove(kind, item.id, tomorrow));
    else if (what === "park") await run(() => api.agendaPark(kind, item.id));
    else if (item.kind === 1) await run(() => api.patchReminder(item.id, { done: true }));
    else if (item.recurring) await run(() => api.occurTask(item.id, today, true));
    else await run(() => api.patchTask(item.id, { status: "COMPLETED" }));
    onDone(what);
  };
  return (
    <li className="group flex flex-wrap items-center gap-2 rounded-control px-2 py-1.5 hover:bg-paper-2">
      <KindIcon kind={PILL_OF_KIND[item.kind] ?? "task"} label={item.kind === 3 ? "Meeting item to decide" : KIND[item.kind]} />
      <span className="tabular w-12 shrink-0 text-sm font-semibold text-muted">{item.hhmm || "any"}</span>
      <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink" title={item.title}>{item.title}</span>
      {item.overdue && item.date && <span className="shrink-0 text-xs text-muted">from {dayName(item.date)}</span>}
      <MeetingPill id={item.id} className="max-w-[12rem] shrink-0" />
      <span className="flex shrink-0 gap-1">
        {!item.recurring && <Button size="sm" variant="ghost" aria-label={`Move ${item.title} to tomorrow`}
          onClick={() => void act("tomorrow")}><ArrowRight size={16} aria-hidden /> Tomorrow</Button>}
        <Button size="sm" variant="ghost" aria-label={`Park ${item.title}`} onClick={() => void act("park")}>
          <Package size={16} aria-hidden /> Park</Button>
        <Button size="sm" variant="ghost" aria-label={`Mark ${item.title} done`} onClick={() => void act("done")}>
          <Check size={16} aria-hidden /> Done</Button>
      </span>
    </li>
  );
}

export function ShutdownPanel() {
  const { state, run } = useLive();
  const [f, setF] = useState<ShutdownFacts | null>(null);
  const [leftOff, setLeftOff] = useState("");
  const [carry, setCarry] = useState(true);
  const [pick, setPick] = useState(""); // an open task's id, or "" for a new one
  const [title, setTitle] = useState("");
  const [hhmm, setHhmm] = useState("09:00");
  const [where, setWhere] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const load = useCallback(() => review.shutdown().then((x) => {
    setF(x);
    setLeftOff((v) => v || x.record?.left_off || ""); // a shutdown redone today opens with what was written
  }).catch(() => undefined), []);
  useEffect(() => { void load(); }, [load, state?.revision]);

  if (!f) return <Card aria-label="Shut down today"><Empty>Loading…</Empty></Card>;
  const tasks = f.open.filter((i) => i.kind === 0);
  const close = async () => {
    const r = await run(() => review.closeDay({
      left_off: leftOff, carry_over: carry, first_task_id: pick || null, first_title: pick ? null : title || null,
      first_hhmm: hhmm || null, first_where: where || null,
    }));
    if (!r) return;
    const first = r.first ? ` First thing tomorrow${r.first.hhmm ? ` at ${formatTime(r.first.hhmm)}` : ""}: ${r.first.title}.` : "";
    const moved = r.moved.length ? ` ${r.moved.length} moved to tomorrow.` : "";
    setSaved(`Shutdown complete.${moved}${first}`);
    setTitle("");
    void load();
  };

  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
      <div className="space-y-5">
        {f.previous && (f.previous.left_off || f.previous.first) && !f.record && (
          <Card aria-label="Last time">
            <CardTitle aside={<span className="text-xs text-muted">{dayName(f.previous.period)}</span>}>Last time</CardTitle>
            {f.previous.left_off && <p className="text-sm text-ink-2">You stopped at: {f.previous.left_off}</p>}
            {f.previous.first && <p className="mt-1 text-sm text-ink-2">
              First thing was: {f.previous.first.title}{f.previous.first.hhmm ? ` (${formatTime(f.previous.first.hhmm)})` : ""}</p>}
          </Card>)}
        <Card aria-label="Done today">
          <CardTitle aside={f.minutes_done > 0 ? <span className="tabular text-xs text-muted">
            {f.steps_done.length} steps · {f.minutes_done} min</span> : undefined}>1. What you got done</CardTitle>
          {f.done.length === 0 && f.steps_done.length === 0
            ? <Empty>Nothing ticked off today. That's okay, rest counts too.</Empty> : (
              <ul className="space-y-0.5">
                {f.done.map((i) => (
                  <li key={i.id} className="flex items-center gap-2 px-2 py-1 text-sm text-ink">
                    <CircleCheck size={18} aria-hidden className="shrink-0 text-ok" />
                    <span className="min-w-0 flex-1 truncate" title={i.title}>{i.title}</span></li>))}
                {f.steps_done.filter((s) => !f.done.some((d) => d.title === s.task)).slice(0, 8).map((s, n) => (
                  <li key={`${s.title}-${n}`} className="flex items-center gap-2 px-2 py-1 text-sm text-ink-2">
                    <Check size={16} aria-hidden className="shrink-0 text-ok" />
                    <span className="min-w-0 flex-1 truncate" title={`${s.task}: ${s.title}`}>{s.title}
                      <span className="text-muted"> · {s.task}</span></span></li>))}
              </ul>)}
        </Card>
        <Card aria-label="Still open">
          <CardTitle aside={<span className="tabular text-xs text-muted">{f.open.length}</span>}>2. Give each open item a place</CardTitle>
          {f.open.length === 0 ? <Empty>Nothing left open. Nice and clear.</Empty> : (
            <ul className="space-y-0.5">
              {f.open.map((i) => <OpenRow key={i.id} item={i} today={f.date} tomorrow={f.tomorrow} onDone={() => void load()} />)}
            </ul>)}
          {f.open.some((i) => !i.recurring) && (
            <label className="mt-3 flex items-center gap-2 text-sm text-ink-2">
              <Checkbox label="Move whatever is still open to tomorrow when I shut down" checked={carry} onChange={(checked: boolean) => setCarry(checked)} />
              Move whatever is still open to tomorrow when I shut down</label>)}
          {(f.parked_today.length > 0 || f.loose_ends > 0) && <p className="mt-3 text-xs text-muted">
            {f.parked_today.length > 0 && `${f.parked_today.length} thought${f.parked_today.length === 1 ? "" : "s"} parked today. `}
            {f.loose_ends > 0 && `${f.loose_ends} meeting action item${f.loose_ends === 1 ? "" : "s"} still to decide (Meetings).`}</p>}
        </Card>
      </div>
      <div className="space-y-5">
        <Card aria-label="Close the day">
          <CardTitle>3. Close the loop</CardTitle>
          <Label htmlFor="left-off">Where you left off</Label>
          <Textarea id="left-off" value={leftOff} maxLength={500} onChange={(e) => setLeftOff(e.target.value)}
            placeholder="The next sentence of the intro; the totals still need checking" className="min-h-20" />
          <h3 className="mt-4 mb-1 text-xs font-semibold text-ink-2">First thing tomorrow</h3>
          {tasks.length > 0 && (
            <Select aria-label="Pick an open task" value={pick} onChange={(e) => setPick(e.target.value)}
              className="mb-2 h-10 w-full rounded-lg border border-line bg-surface px-3 text-sm text-ink">
              <option value="">Something new…</option>
              {tasks.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
            </Select>)}
          {!pick && <Input aria-label="First thing tomorrow" value={title} maxLength={120}
            onChange={(e) => setTitle(e.target.value)} placeholder="Open the draft and write one line" />}
          <div className="mt-2 grid grid-cols-[7rem_minmax(0,1fr)] gap-2">
            <TimeInput aria-label="Start time tomorrow" value={hhmm} onChange={(e) => setHhmm(e.target.value)} />
            <Input aria-label="Where" value={where} maxLength={60} onChange={(e) => setWhere(e.target.value)}
              placeholder="Where (my desk)" />
          </div>
          <p className="mt-2 text-xs text-muted">
            {(pick ? tasks.find((t) => t.id === pick)?.title : title)?.trim()
              ? `PIP will cue you: "When it's ${hhmm || "morning"}${where.trim() ? ` at ${where.trim()}` : ""}, I'll start: ${(pick ? tasks.find((t) => t.id === pick)?.title : title)?.trim()}"`
              : "A when-and-where plan makes starting tomorrow much easier."}</p>
          <Button variant="secondary" className="mt-4 w-full" onClick={() => void close()}>
            <Moon size={18} aria-hidden /> Shut down for today</Button>
          {f.timer_running && <p className="mt-2 text-xs text-muted">The timer is running; it pauses when you shut down.</p>}
          {(saved || f.record) && <p role="status" className="mt-3 rounded-control bg-ok-soft px-3 py-2 text-sm text-ok">
            {saved || `Shutdown complete at ${doneAt(f.record?.done_at)}. You can redo it any time.`}</p>}
        </Card>
        <Card aria-label="Tomorrow">
          <CardTitle aside={<span className="text-xs text-muted">{dayName(f.tomorrow)}</span>}>Tomorrow</CardTitle>
          {f.tomorrow_items.length === 0 ? <Empty>Nothing planned yet. A gentle start.</Empty> : (
            <ul className="space-y-0.5">
              {f.tomorrow_items.map((i) => (
                <li key={i.id + i.hhmm} className="flex items-center gap-3 rounded-control px-2 py-1.5 hover:bg-paper-2">
                  <KindIcon kind={PILL_OF_KIND[i.kind] ?? "task"} label={i.kind === 3 ? "Meeting item to decide" : KIND[i.kind]} />
                  <span className="tabular w-12 shrink-0 text-sm font-semibold text-muted">{i.hhmm || "any"}</span>
                  <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink" title={i.title}>{i.title}</span>
                  <MeetingPill id={i.id} className="max-w-[12rem] shrink-0" />
                </li>))}
            </ul>)}
        </Card>
      </div>
    </div>
  );
}
