import { ArrowRight, CalendarDays, CalendarPlus, CircleParking, Flag, GripVertical, Inbox, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { DragEvent, ReactNode } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalItem, DayItems, PlanBacklog, PlanBurn, PlanItem } from "../api/types";
import { Checkbox, Segmented, TimeInput } from "../components/ui/controls";
import { ListRow, RowAction } from "../components/ui/listrow";
import { Menu } from "../components/ui/menu";
import { KindIcon, MeetingPill, PILL_OF_KIND } from "../components/ui/pill";
import { Empty } from "../components/ui/primitives";
import { Panel, TopBar } from "../components/ui/shell";
import { formatTime } from "../lib/format";
import { toast } from "../lib/toast";
import { cn } from "../lib/utils";

/* Plan (ADR-072, replaces Review): pick up what has no day yet and put it on one. Left, everything waiting: overdue
   tasks and reminders, parked notes and this week's meeting items (the user's and other people's, undecided or already
   accepted), with where each came from and when it was made, sorted by age or priority. Right, the rest of this week
   as day lanes plus Next week: drag a row onto a day (or use Tomorrow / the day menu), and edit times in place. On
   top, the pace: what came in against what got done, per day. */

const MIME = "application/x-pip-plan";
type View = "all" | "overdue" | "parked" | "meetings";
type Sort = "oldest" | "priority";
type Scope = "week" | "14d" | "all";

const addDays = (iso: string, n: number) => {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + n);
  return d.toLocaleDateString("en-CA");
};
const dayWord = (iso: string, today: string) => iso === today ? "Today" : iso === addDays(today, 1) ? "Tomorrow"
  : new Date(`${iso}T12:00:00`).toLocaleDateString([], { weekday: "long" });
const shortDate = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { month: "short", day: "numeric" });
const weekDay = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { weekday: "short" });
const ago = (n: number) => n <= 0 ? "today" : n === 1 ? "yesterday" : `${n} days ago`;

/** The rank used by "Priority": important first, then overdue, then undecided meeting items, then the oldest. */
const rank = (x: PlanItem) => (x.important ? 0 : 4) + (x.state === "overdue" ? 0 : x.state === "to_decide" ? 1 : 2);

export default function PlanView() {
  const { state } = useLive();
  const [scope, setScope] = useState<Scope>(() => (localStorage.getItem("pip-plan-scope") as Scope) || "week");
  const [back, setBack] = useState<PlanBacklog | null>(null);
  const [burn, setBurn] = useState<PlanBurn | null>(null);
  const [days, setDays] = useState<DayItems[]>([]);
  const [view, setView] = useState<View>("all");
  const [sort, setSort] = useState<Sort>(() => (localStorage.getItem("pip-plan-sort") as Sort) || "oldest");
  const [showAccepted, setShowAccepted] = useState(false);
  const [showOthers, setShowOthers] = useState(true);
  const [showClosed, setShowClosed] = useState(false);
  const [over, setOver] = useState<string | null>(null);

  const load = useCallback(() => api.planBacklog(scope).then((b) => {
    setBack(b);
    const end = addDays(b.next_week, 6);
    const n = Math.round((new Date(`${end}T12:00:00`).getTime() - new Date(`${b.today}T12:00:00`).getTime()) / 864e5) + 1;
    return Promise.all([api.calendar(b.today, n).catch(() => []), api.planBurn(14).catch(() => null)]);
  }).then(([cal, br]) => { setDays(cal); setBurn(br); }).catch(() => undefined), [scope]);
  useEffect(() => { void load(); }, [load, state?.revision]);
  useEffect(() => { localStorage.setItem("pip-plan-scope", scope); }, [scope]);
  useEffect(() => { localStorage.setItem("pip-plan-sort", sort); }, [sort]);

  const today = back?.today ?? "";
  const items = useMemo(() => {
    const all = back?.items ?? [];
    const shown = all.filter((x) => {
      if (x.accepted && !showAccepted) return false;
      if (!x.mine && !showOthers) return false;
      if ((x.state === "not_for_me" || x.state === "done") && !showClosed) return false;
      if (view === "overdue") return x.state === "overdue";
      if (view === "parked") return x.state === "parked";
      if (view === "meetings") return x.source.kind === "meeting";
      return true;
    });
    return [...shown].sort((a, b) => sort === "priority"
      ? rank(a) - rank(b) || b.age_days - a.age_days
      : b.age_days - a.age_days || a.title.localeCompare(b.title));
  }, [back, view, sort, showAccepted, showOthers, showClosed]);

  const place = useCallback(async (key: string, date: string, time?: string, title?: string) => {
    try {
      await api.planSchedule(key, date, time);
      toast(`${title ? `“${title}” ` : ""}planned for ${date === back?.next_week ? "next week" : `${dayWord(date, today).toLowerCase()} (${shortDate(date)})`}`);
      void load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "That didn't work.", { tone: "danger" });
    }
  }, [back, today, load]);

  const decline = async (x: PlanItem) => {
    try {
      if (x.type === "action" && x.meeting_id != null && x.index != null) {
        await api.patchAction(x.meeting_id, x.index, { status: "dismissed" });
        toast(`“${x.title}” marked not for you`);
      } else if (x.type === "parked") {
        await api.dismissParked(x.id);
        toast(`Let go of “${x.title}”`);
      }
      void load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "That didn't work.", { tone: "danger" });
    }
  };

  const restDays = today ? Array.from({ length: 7 }, (_, i) => addDays(today, i)).filter((d) => !back || d < back.next_week) : [];
  const dayOptions = (x: PlanItem) => [
    ...restDays.map((d) => ({ label: <span className="flex w-full justify-between gap-6"><span>{dayWord(d, today)}</span>
      <span className="tabular text-muted">{shortDate(d)}</span></span>, onSelect: () => void place(x.key, d, undefined, x.title) })),
    ...(back ? [{ label: <span className="flex w-full justify-between gap-6"><span>Next week</span>
      <span className="tabular text-muted">from {shortDate(back.next_week)}</span></span>, hint: "Replan it when that week comes",
      onSelect: () => void place(x.key, back.next_week, undefined, x.title) }] : []),
  ];

  const drop = (date: string) => ({
    onDragOver: (e: DragEvent) => { if (e.dataTransfer.types.includes(MIME)) { e.preventDefault(); setOver(date); } },
    onDragLeave: () => setOver((o) => (o === date ? null : o)),
    onDrop: (e: DragEvent) => {
      const key = e.dataTransfer.getData(MIME);
      setOver(null);
      if (key) { e.preventDefault(); void place(key, date); }
    },
  });
  const drag = (key: string) => ({
    draggable: true,
    onDragStart: (e: DragEvent) => { e.dataTransfer.setData(MIME, key); e.dataTransfer.effectAllowed = "move"; },
  });

  const c = back?.counts ?? {};
  const views: { value: View; label: ReactNode }[] = [
    { value: "all", label: "All" },
    { value: "overdue", label: <>Overdue <span className="tabular text-muted">{c.overdue ?? 0}</span></> },
    { value: "parked", label: <>Parked <span className="tabular text-muted">{c.parked ?? 0}</span></> },
    { value: "meetings", label: <>From meetings <span className="tabular text-muted">{(back?.items ?? []).filter((x) => x.source.kind === "meeting").length}</span></> },
  ];

  return (
    <>
      <TopBar title="Plan" tip="Everything that has no day yet, and the rest of this week. Drag a row onto a day, or use Tomorrow and the day menu. Next week is for what can wait: replan it then."
        meta={back ? `${items.length} waiting` : undefined}>
        <Segmented label="Meetings from" value={scope} onChange={setScope} options={[
          { value: "week", label: "This week", title: "Action items from this week's meetings" },
          { value: "14d", label: "2 weeks", title: "Action items from the last 14 days" },
          { value: "all", label: "All", title: "Action items from every meeting" }]} />
      </TopBar>
      <div className="flex flex-col gap-4">
        <Pace burn={burn} />
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <Panel list aria-label="Needs a day" data-testid="plan-backlog">
            <div className="flex flex-wrap items-center gap-2 px-2 pb-2 pt-1">
              <span className="grid h-7 w-7 place-items-center rounded-control bg-paper-2 text-ink-2"><Inbox size={16} aria-hidden /></span>
              <h2 className="text-base font-bold tracking-tight text-ink">Needs a day</h2>
              <span className="tabular rounded-full bg-paper-2 px-2 py-0.5 text-xs font-semibold text-ink-2">{items.length}</span>
              <Segmented className="ml-auto" label="Sort" value={sort} onChange={setSort} options={[
                { value: "oldest", label: "Oldest first", title: "What has waited longest" },
                { value: "priority", label: "Priority", title: "Important, then overdue, then meeting items to decide" }]} />
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-2 pb-2">
              <Segmented label="Show" value={view} onChange={setView} options={views} />
              <Checkbox checked={showAccepted} onChange={setShowAccepted} label="Accepted">Accepted <span className="tabular text-muted">{c.accepted ?? 0}</span></Checkbox>
              <Checkbox checked={showOthers} onChange={setShowOthers} label="Other people's">Other people's <span className="tabular text-muted">{c.others ?? 0}</span></Checkbox>
              <Checkbox checked={showClosed} onChange={setShowClosed} label="Declined and done">Declined and done</Checkbox>
            </div>
            {back && items.length === 0
              ? <Empty>Nothing waiting for a day here. Well planned.</Empty>
              : <ul className="pt-1">{items.map((x) => (
                <BacklogRow key={x.key} x={x} today={today} nextWeek={back?.next_week ?? ""} drag={drag(x.key)}
                  onTomorrow={() => void place(x.key, addDays(today, 1), undefined, x.title)} days={dayOptions(x)}
                  onDecline={x.type === "action" && x.state === "to_decide" || x.type === "parked" ? () => void decline(x) : undefined} />))}</ul>}
          </Panel>
          <Panel list aria-label="This week" data-testid="plan-week">
            <div className="flex items-center gap-2 px-2 pb-2 pt-1">
              <span className="grid h-7 w-7 place-items-center rounded-control bg-today-soft text-today"><CalendarDays size={16} aria-hidden /></span>
              <h2 className="text-base font-bold tracking-tight text-ink">This week</h2>
              <span className="text-xs text-muted">drop a row on a day</span>
            </div>
            <div className="flex flex-col gap-1.5">
              {restDays.map((d) => (
                <Lane key={d} title={dayWord(d, today)} sub={shortDate(d)} lit={d === today} over={over === d} drop={drop(d)} testid={d}
                  items={(days.find((x) => x.date === d)?.items ?? []).filter(planned)}
                  render={(i) => <BoardItem key={i.id} i={i} date={d} drag={drag} />} />))}
              {back && (
                <Lane title="Next week" sub={`from ${shortDate(back.next_week)}`} over={over === back.next_week} drop={drop(back.next_week)}
                  testid="next-week" note="Replan these when the week comes."
                  items={days.filter((x) => x.date >= back.next_week).flatMap((x) => x.items.filter(planned).map((i) => ({ ...i, _date: x.date })))}
                  render={(i) => <BoardItem key={`${i.id}${(i as CalItem & { _date?: string })._date}`} i={i}
                    date={(i as CalItem & { _date?: string })._date ?? back.next_week} drag={drag} showDay />} />)}
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}

/** Tasks, reminders, meeting items to decide and events (for context); not alarms, not what is done. */
const planned = (i: CalItem) => !i.done && i.kind !== 2;

function Pace({ burn }: { burn: PlanBurn | null }) {
  if (!burn) return <Panel className="h-40" aria-label="Pace" />;
  const max = Math.max(1, ...burn.days.map((d) => Math.max(d.added, d.finished)));
  const { added, finished } = burn.week;
  const words = added === 0 && finished === 0 ? "A quiet week so far."
    : finished >= added ? `You're keeping up: ${added} came in this week and ${finished} got done.`
      : `${added} came in this week and ${finished} got done. Giving a few of the waiting ones a day keeps the pile small.`;
  const tiles: [string, number | string, string][] = [
    ["Came in this week", added, "New tasks, reminders, parked notes and your meeting items"],
    ["Finished this week", finished, "Tasks and reminders ticked off"],
    ["Waiting for a day", burn.open, "Yours: overdue, parked, or a meeting item to decide"],
    ["Oldest waiting", burn.open ? `${burn.oldest_days} d` : "–", "How long the oldest one has waited"],
  ];
  const today = burn.days.at(-1)?.date;
  return (
    <Panel aria-label="Pace" data-testid="plan-pace">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="panel-title">Pace · last 14 days</h2>
        <span className="flex items-center gap-3 text-xs text-muted">
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-inner bg-line-strong" />came in</span>
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-inner bg-kind-task" />got done</span>
        </span>
      </div>
      <div className="grid gap-4 md:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
        <div>
          <p className="mb-3 text-sm text-ink-2">{words}</p>
          <dl className="grid grid-cols-2 gap-2">
            {tiles.map(([k, v, hint]) => (
              <div key={k} title={hint} className="rounded-control bg-paper-2 px-3 py-2">
                <dt className="text-xs text-muted">{k}</dt>
                <dd className="tabular text-xl font-bold text-ink">{v}</dd>
              </div>))}
          </dl>
        </div>
        <div role="img" aria-label={`Per day for 14 days: ${burn.days.map((d) => `${d.added} in, ${d.finished} done`).join("; ")}`}
          className="flex h-36 items-end gap-1.5">
          {burn.days.map((d) => (
            <div key={d.date} className="flex min-w-0 flex-1 flex-col items-center gap-1"
              title={`${weekDay(d.date)} ${shortDate(d.date)}: ${d.added} came in, ${d.finished} got done`}>
              <div className="flex h-28 w-full items-end justify-center gap-0.5">
                <div className="w-1/2 max-w-3 rounded-t-inner bg-line-strong" style={{ height: `${Math.max(3, (d.added / max) * 100)}%` }} />
                <div className="w-1/2 max-w-3 rounded-t-inner bg-kind-task" style={{ height: `${Math.max(3, (d.finished / max) * 100)}%` }} />
              </div>
              <span className={cn("tabular text-2xs", d.date === today ? "font-bold text-ink" : "text-muted")}>{weekDay(d.date).slice(0, 1)}</span>
            </div>))}
        </div>
      </div>
    </Panel>
  );
}

function TypeIcon({ x }: { x: PlanItem }) {
  if (x.type === "parked") return <CircleParking size={18} role="img" aria-label="Parked note" className="shrink-0 text-ink-2"><title>Parked note</title></CircleParking>;
  if (x.type === "action") return <KindIcon kind="meeting" label="Meeting item" />;
  return <KindIcon kind={x.type} />;
}

function BacklogRow({ x, today, nextWeek, drag, onTomorrow, days, onDecline }: {
  x: PlanItem; today: string; nextWeek: string; drag: { draggable: boolean; onDragStart: (e: DragEvent) => void };
  onTomorrow: () => void; days: { label: ReactNode; onSelect: () => void; hint?: string }[]; onDecline?: () => void;
}) {
  const when = x.date ? `${x.date === today ? "Today" : `${weekDay(x.date)} ${shortDate(x.date)}`}${x.hhmm ? ` ${formatTime(x.hhmm)}` : ""}` : "";
  const status = x.state === "planned" ? (x.date && x.date >= nextWeek ? "Next week" : "Planned")
    : x.state === "done" ? "Done" : x.state === "not_for_me" ? "Not for me" : x.state === "to_decide" ? "To decide" : null;
  const open = x.state !== "done" && x.state !== "not_for_me";
  return (
    <ListRow data-testid="plan-row" data-key={x.key} {...(open ? drag : {})} done={x.state === "done"}
      className={cn(open && "cursor-grab active:cursor-grabbing")}
      check={<span className="flex items-center gap-1">{open && <GripVertical size={14} aria-hidden className="-ml-1 text-line-strong" />}<TypeIcon x={x} /></span>}
      title={<>{x.title}{!x.mine && x.owner && <span className="ml-1.5 text-xs font-normal text-muted">{x.owner}'s</span>}</>}
      titleText={x.note ? `${x.title}\n${x.note}` : x.title}
      sub={<span className="tabular">{x.created ? `added ${weekDay(x.created)} ${shortDate(x.created)} · ${ago(x.age_days)}` : ""}
        {x.source.kind !== "meeting" && x.source.label && <> · {x.source.label}</>}</span>}
      pills={<>
        {x.source.meeting_id && <MeetingPill meeting={{ id: x.source.meeting_id, title: x.source.label }} className="max-w-[11rem]" />}
        {status && <span className={cn("inline-flex h-6 items-center rounded-full px-2.5 text-2xs font-semibold",
          x.state === "planned" ? "bg-tint-task text-tint-task-ink" : x.state === "to_decide" ? "bg-kind-meeting-soft text-kind-meeting-ink" : "bg-paper-2 text-ink-2")}>{status}</span>}
      </>}
      icons={[x.important && { icon: Flag, label: "Important", tone: "today" as const }]}
      time={when} timeTone={x.state === "overdue" ? "danger" : undefined}
      actions={open ? <>
        {onDecline && <RowAction icon={X} label={x.type === "parked" ? `Let go of ${x.title}` : `Not for me: ${x.title}`}
          title={x.type === "parked" ? "Let it go" : "Not for me"} onClick={onDecline} />}
        <Menu align="right" label={<><CalendarPlus size={16} aria-hidden /><span className="sr-only">Pick a day for {x.title}</span></>} items={days} />
        <RowAction icon={ArrowRight} primary text="Tomorrow" label={`Plan ${x.title} for tomorrow`} title="Tomorrow" onClick={onTomorrow} />
      </> : undefined} />
  );
}

function Lane({ title, sub, items, render, over, drop, lit, note, testid }: {
  title: string; sub: string; items: CalItem[]; render: (i: CalItem) => ReactNode; over: boolean; lit?: boolean; note?: string;
  drop: { onDragOver: (e: DragEvent) => void; onDragLeave: () => void; onDrop: (e: DragEvent) => void }; testid: string;
}) {
  return (
    <section {...drop} data-testid="plan-lane" data-day={testid} aria-label={title}
      className={cn("rounded-row border border-transparent px-2 py-1.5 transition-colors", over ? "border-accent bg-accent-soft" : "bg-paper-2/50")}>
      <div className="flex h-7 items-center gap-2">
        <h3 className={cn("text-sm font-bold", lit ? "text-today" : "text-ink")}>{title}</h3>
        <span className="tabular text-xs text-muted">{sub}</span>
        <span className="tabular ml-auto text-xs text-muted">{items.length || ""}</span>
      </div>
      {items.length > 0 ? <ul>{items.map(render)}</ul>
        : <p className="px-1 pb-1 text-xs text-muted">{over ? "Drop it here." : note ?? "Free"}</p>}
    </section>
  );
}

function BoardItem({ i, date, drag, showDay }: {
  i: CalItem; date: string; showDay?: boolean; drag: (key: string) => { draggable: boolean; onDragStart: (e: DragEvent) => void };
}) {
  const { run } = useLive();
  const key = i.kind === 0 ? `task:${i.id}` : i.kind === 1 ? `reminder:${i.id}` : i.kind === 3 && i.meeting_id ? `action:${i.meeting_id}:${i.index}` : null;
  const setTime = (v: string) => {
    if (i.kind === 0) void run(() => api.patchTask(i.id, { start_hhmm: v }));
    else if (i.kind === 1 && v) void run(() => api.patchReminder(i.id, { due_local: `${date}T${v}` }));
  };
  return (
    <li data-testid="plan-board-item" {...(key ? drag(key) : {})}
      className={cn("group flex min-h-10 items-center gap-2.5 rounded-control px-1.5 hover:bg-surface", key && "cursor-grab active:cursor-grabbing")}>
      <KindIcon kind={PILL_OF_KIND[i.kind] ?? "task"} label={i.kind === 3 ? "Meeting item to decide" : undefined} />
      {showDay && <span className="tabular w-9 shrink-0 text-xs font-semibold text-muted">{weekDay(date)}</span>}
      <span className="min-w-0 flex-1 truncate text-sm font-medium text-ink" title={i.title}>{i.title}</span>
      {i.kind === 3 && i.meeting_id && <MeetingPill meeting={{ id: i.meeting_id, title: i.meeting ?? "Meeting" }} className="hidden max-w-[9rem] xl:inline-flex" />}
      {i.kind === 0 || i.kind === 1
        ? <TimeInput defaultValue={i.hhmm} onValueChange={setTime} aria-label={`Time for ${i.title}`} placeholder="Any time" className="h-8 w-28 text-xs" />
        : <span className="tabular w-28 shrink-0 pr-2 text-right font-mono text-xs text-muted">{i.hhmm ? formatTime(i.hhmm) : ""}</span>}
    </li>
  );
}
