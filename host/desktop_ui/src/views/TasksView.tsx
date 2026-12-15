import { ArrowRight, Check, ChevronDown, Columns3, Filter, Folder as FolderIcon, LayoutList, Play, Plus, Search, Table2, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { fmtMs } from "../api/live";
import { useLive } from "../api/live";
import type { Folder, NoteBrief, Tag, Task } from "../api/types";
import { focusItem } from "../components/SidePanels";
import { NewTaskForm, setStage, SourcePill, TaskEditor } from "../components/TaskPanel";
import { Button } from "../components/ui/button";
import { Pill } from "../components/ui/pill";
import { Empty, FocusReadout, LitDot, PageHeader, SectionTitle, Select, Sheet } from "../components/ui/primitives";
import {
  applyFilters, dueOf, filterCount, groupTasks, loadView, PRIORITIES, saveView, shortDay, sortTasks, SOURCES,
  stageOf, STAGES, type DueFilter, type GroupBy, type Layout, type SortBy, type Stage, type TaskViewPrefs,
} from "../lib/taskView";
import { cn, todayIso } from "../lib/utils";

/* Tasks: every task (done ones too) as a list, a board (To do / In progress / Done) or a table; grouped, sorted and
   filtered by status, due date, importance, source, tags and folder (kept between visits). The panel on the right
   is always there: the picked task's details (?open=<id>), or a new task. */

const TAG_TONE: Record<string, string> = {
  task: "bg-tint-task text-tint-task-ink",
  event: "bg-tint-event text-tint-event-ink",
  reminder: "bg-tint-reminder text-tint-reminder-ink",
  alarm: "bg-tint-alarm text-tint-alarm-ink",
  neutral: "bg-paper-2 text-ink-2",
};

export function TagChips({ tags }: { tags?: Tag[] }) {
  if (!tags?.length) return null;
  return <span className="flex flex-wrap gap-1">{tags.map((t) => (
    <Pill key={t.id} kind="neutral" className={TAG_TONE[t.color] ?? TAG_TONE.neutral}>{t.name}</Pill>))}</span>;
}

const LAYOUTS: { key: Layout; label: string; icon: typeof LayoutList }[] = [
  { key: "list", label: "List", icon: LayoutList }, { key: "board", label: "Board", icon: Columns3 },
  { key: "table", label: "Table", icon: Table2 }];
const GROUPS: { key: GroupBy; label: string }[] = [
  { key: "due", label: "Due date" }, { key: "stage", label: "Status" }, { key: "priority", label: "Importance" },
  { key: "tag", label: "Tag" }, { key: "folder", label: "Folder" }, { key: "source", label: "Source" }, { key: "none", label: "No groups" }];
const SORTS: { key: SortBy; label: string }[] = [
  { key: "due", label: "Due date" }, { key: "priority", label: "Importance" }, { key: "title", label: "Name" },
  { key: "created", label: "Newest" }];
const DUES: { key: DueFilter; label: string }[] = [
  { key: "any", label: "Any time" }, { key: "overdue", label: "Overdue" }, { key: "today", label: "Today" },
  { key: "week", label: "Next 7 days" }, { key: "later", label: "Later" }, { key: "repeating", label: "Repeating" }];

function toggle<T>(list: T[], v: T): T[] {
  return list.includes(v) ? list.filter((x) => x !== v) : [...list, v];
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={cn("rounded-full px-2.5 py-1 text-xs font-semibold", on ? "bg-ink text-paper" : "bg-paper-2 text-ink-2 hover:bg-line")}>
      {children}</button>
  );
}

function FilterMenu({ view, set, tags, folders }: {
  view: TaskViewPrefs; set: (p: Partial<TaskViewPrefs>) => void; tags: Tag[]; folders: Folder[];
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", off);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, [open]);
  const n = filterCount(view);
  const row = "mb-1 mt-3 text-xs font-semibold text-muted first:mt-0";
  return (
    <div ref={box} className="relative">
      <Button size="sm" variant={n ? "primary" : "outline"} aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Filter size={14} aria-hidden /> Filter{n ? ` · ${n}` : ""}</Button>
      {open && (
        <div role="dialog" aria-label="Filter tasks" className="absolute right-0 z-30 mt-1 w-80 rounded-xl bg-surface p-4 shadow-raised">
          <p className={row}>Status</p>
          <div className="flex flex-wrap gap-1">{STAGES.map((s) => (
            <Chip key={s.key} on={view.stages.includes(s.key)} onClick={() => set({ stages: toggle(view.stages, s.key) })}>{s.label}</Chip>))}</div>
          <p className={row}>Due</p>
          <div className="flex flex-wrap gap-1">{DUES.map((d) => (
            <Chip key={d.key} on={view.due === d.key} onClick={() => set({ due: d.key })}>{d.label}</Chip>))}</div>
          <p className={row}>Importance</p>
          <div className="flex flex-wrap gap-1">
            <Chip on={!view.importantOnly} onClick={() => set({ importantOnly: false })}>All</Chip>
            <Chip on={view.importantOnly} onClick={() => set({ importantOnly: true })}>Important only</Chip></div>
          <p className={row}>Source</p>
          <div className="flex flex-wrap gap-1">{Object.entries(SOURCES).map(([k, label]) => (
            <Chip key={k} on={view.sources.includes(k)} onClick={() => set({ sources: toggle(view.sources, k) })}>{label}</Chip>))}</div>
          {tags.length > 0 && <>
            <p className={row}>Tags</p>
            <div className="flex max-h-28 flex-wrap gap-1 overflow-y-auto">{tags.map((t) => (
              <Chip key={t.id} on={view.tags.includes(t.name)} onClick={() => set({ tags: toggle(view.tags, t.name) })}>{t.name}</Chip>))}</div>
          </>}
          <p className={row}>Folder</p>
          <Select aria-label="Folder" value={view.folder} onChange={(e) => set({ folder: e.target.value })} className="h-9">
            <option value="">Any folder</option>
            <option value="none">No folder</option>
            {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </Select>
          <div className="mt-4 flex items-center justify-between">
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" aria-label="Hide done tasks" checked={view.hideDone}
              onChange={(e) => set({ hideDone: e.target.checked })} /> Hide done</label>
            <Button size="sm" variant="ghost" disabled={!n && !view.hideDone}
              onClick={() => set({ stages: [], due: "any", importantOnly: false, sources: [], tags: [], folder: "", hideDone: false })}>
              Clear all</Button>
          </div>
        </div>)}
    </div>
  );
}

function DueText({ t, today }: { t: Task; today: string }) {
  if (t.rrule_days) return <span>{t.rrule_days.split(",").map((d) => d[0] + d[1].toLowerCase()).join(" ")}</span>;
  const d = dueOf(t, today);
  const day = t.target_date === today ? "Today" : t.target_date === todayIso(1) ? "Tomorrow" : shortDay(t.target_date);
  return <span className={cn("tabular", d === "overdue" && "font-semibold text-today")}>{day}{t.start_hhmm ? ` · ${t.start_hhmm}` : ""}</span>;
}

function Tick({ t, today, run }: { t: Task; today: string; run: ReturnType<typeof useLive>["run"] }) {
  const done = stageOf(t) === "done";
  const repeatsToday = !!t.rrule_days && dueOf(t, today) === "today";
  if (t.rrule_days && !repeatsToday) return <span aria-hidden className="mt-0.5 h-5 w-5 shrink-0" />;
  return (
    <button type="button" aria-label={done ? `Mark ${t.title} not done` : `Mark ${t.title} done`}
      title={t.status === "ACTIVE" ? "In focus: finish it on the Focus page" : done ? "Mark not done" : "Mark done"}
      disabled={t.status === "ACTIVE"}
      onClick={(e) => {
        e.stopPropagation();
        void run(() => repeatsToday ? api.occurTask(t.id, today, true) : api.patchTask(t.id, { status: done ? "SCHEDULED" : "COMPLETED" }));
      }}
      className={cn("mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-[5px] border-2 disabled:cursor-not-allowed",
        done ? "border-ink bg-ink text-paper" : t.priority > 0 ? "border-today text-transparent hover:text-muted"
          : "border-tint-task-sub text-transparent hover:text-muted")}>
      <Check size={12} strokeWidth={3} aria-hidden /></button>
  );
}

function stepsText(t: Task): string | null {
  if (t.steps.length <= 1) return null;
  return `${t.steps.filter((s) => s.status === "COMPLETED").length}/${t.steps.length} steps`;
}

/** Put an open task on the timer (paused, its first open step loaded) and go to Focus, where it can be broken into
 *  steps. Hidden for done tasks and for the task already in focus. */
function FocusButton({ t, compact = false }: { t: Task; compact?: boolean }) {
  const { state, run } = useLive();
  const nav = useNavigate();
  if (stageOf(t) === "done" || state?.active_task?.id === t.id) return null;
  return (
    <Button size="sm" variant={compact ? "ghost" : "primary"} aria-label={`Focus on ${t.title}`} title="Put it on the timer and open Focus"
      className={cn("shrink-0", compact && "h-7 px-2")}
      onClick={async (e) => { e.stopPropagation(); await focusItem(run, { kind: "task", id: t.id }); nav("/focus"); }}>
      <Play size={14} aria-hidden /> Focus</Button>
  );
}

/** One task as a row (list) or a card (board): tick, name, then what it is at a glance. */
function TaskRow({ t, today, picked, onOpen, card = false, folders }: {
  t: Task; today: string; picked: boolean; onOpen: () => void; card?: boolean; folders: Folder[];
}) {
  const { state, run } = useLive();
  const done = stageOf(t) === "done";
  const folder = t.folder_id ? folders.find((f) => f.id === t.folder_id)?.name : null;
  const steps = stepsText(t);
  return (
    <div role="button" tabIndex={0} onClick={onOpen} data-testid="task-row"
      onKeyDown={(e) => { if (e.key === "Enter" && e.target === e.currentTarget) onOpen(); }}
      draggable={card} onDragStart={card ? (e: DragEvent) => { e.dataTransfer.setData("text/pip-task", t.id); e.dataTransfer.effectAllowed = "move"; } : undefined}
      className={cn("flex cursor-pointer items-start gap-3 rounded-[10px] px-2 py-2 text-left",
        card ? "bg-paper-2 px-3 py-2.5 hover:bg-line active:cursor-grabbing" : "hover:bg-paper-2",
        picked && "bg-paper-2 ring-2 ring-ink")}>
      <Tick t={t} today={today} run={run} />
      <span className="min-w-0 flex-1">
        <span className={cn("flex items-center gap-2 text-sm font-medium leading-snug text-ink [overflow-wrap:anywhere]", done && "text-done line-through")}>
          {state?.active_task?.id === t.id && <LitDot label="In focus" />}{t.title}</span>
        {t.note && <span className="mt-0.5 line-clamp-1 block text-xs text-muted">{t.note}</span>}
        <span className={cn("mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted", done && "opacity-60")}>
          <DueText t={t} today={today} />
          {t.rrule_days && <Pill kind="repeat" />}
          {t.priority > 0 && !done && <Pill kind="important">{PRIORITIES[Math.min(3, t.priority)]}</Pill>}
          {state?.active_task?.id === t.id && <Pill kind="focus" />}
          {steps && <span className="tabular">{steps}</span>}
          <SourcePill task={t} />
          {folder && <Pill kind="neutral" icon={false} className="max-w-[12rem]"><FolderIcon size={12} aria-hidden className="mr-1 inline" />{folder}</Pill>}
          <TagChips tags={t.tags} />
        </span>
      </span>
      <FocusButton t={t} compact />
    </div>
  );
}

function Board({ tasks, today, picked, open, folders }: {
  tasks: Task[]; today: string; picked: string | null; open: (id: string) => void; folders: Folder[];
}) {
  const { run } = useLive();
  const [over, setOver] = useState<Stage | null>(null);
  // Done: the latest first (the other columns follow the chosen order)
  const cols = STAGES.map((s) => {
    const list = tasks.filter((t) => stageOf(t) === s.key);
    return { ...s, tasks: s.key === "done" ? [...list].sort((a, b) => b.target_date.localeCompare(a.target_date)) : list };
  });
  const drop = (e: DragEvent, s: Stage) => {
    e.preventDefault();
    setOver(null);
    const id = e.dataTransfer.getData("text/pip-task");
    const t = tasks.find((x) => x.id === id);
    if (t && stageOf(t) !== s) void run(() => setStage(t, s));
  };
  return (
    <div className="grid gap-3 md:grid-cols-3" aria-label="Board">
      {cols.map((c) => (
        <section key={c.key} aria-label={c.label} data-testid={`board-${c.key}`}
          onDragOver={(e) => { if (e.dataTransfer.types.includes("text/pip-task")) { e.preventDefault(); setOver(c.key); } }}
          onDragLeave={() => setOver(null)} onDrop={(e) => drop(e, c.key)}
          className={cn("min-h-40 rounded-[var(--radius-card)] bg-surface p-4", over === c.key && "ring-2 ring-ink")}>
          <h2 className="mb-3 flex items-center gap-2 px-1 text-lg font-bold">
            <span className={cn("h-2 w-2 rounded-full", c.key === "todo" ? "bg-line-strong" : c.key === "doing" ? "bg-timer" : "bg-ok")} aria-hidden />
            {c.label} <span className="font-semibold text-muted">{c.tasks.length}</span></h2>
          <div className="space-y-2">
            {c.tasks.map((t) => <TaskRow key={t.id} t={t} today={today} picked={picked === t.id} onOpen={() => open(t.id)} card folders={folders} />)}
            {c.tasks.length === 0 && <p className="rounded-[10px] bg-paper-2 px-2 py-6 text-center text-xs text-muted">Drag a task here</p>}
          </div>
        </section>))}
    </div>
  );
}

function TableView({ tasks, today, picked, open, folders }: {
  tasks: Task[]; today: string; picked: string | null; open: (id: string) => void; folders: Folder[];
}) {
  const { run } = useLive();
  const th = "px-3 py-2 text-left text-xs font-semibold text-muted";
  const td = "px-3 py-2 align-top";
  return (
    <div className="overflow-x-auto rounded-[var(--radius-card)] bg-surface p-3">
      <table className="w-full min-w-[760px] text-sm">
        <thead><tr>
          <th className={th}>Name</th><th className={th}>Status</th><th className={th}>Due</th><th className={th}>Importance</th>
          <th className={th}>Tags</th><th className={th}>Folder</th><th className={th}>Source</th><th className={th}>Steps</th></tr></thead>
        <tbody>
          {tasks.map((t) => {
            const stage = stageOf(t);
            return (
              <tr key={t.id} data-testid="task-row" onClick={() => open(t.id)}
                className={cn("cursor-pointer hover:bg-paper-2 [&>td:first-child]:rounded-l-[10px] [&>td:last-child]:rounded-r-[10px]", picked === t.id && "bg-paper-2")}>
                <td className={td}><span className="flex items-start gap-2"><Tick t={t} today={today} run={run} />
                  <span className={cn("min-w-0 flex-1 text-sm font-medium [overflow-wrap:anywhere]", stage === "done" && "text-done line-through")}>{t.title}</span>
                  <FocusButton t={t} compact /></span></td>
                <td className={td} onClick={(e) => e.stopPropagation()}>
                  <Select aria-label={`Status of ${t.title}`} value={stage} className="h-8 w-32 py-0 text-xs"
                    onChange={(e) => void run(() => setStage(t, e.target.value as Stage))}>
                    {STAGES.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</Select></td>
                <td className={cn(td, "whitespace-nowrap text-xs")}><DueText t={t} today={today} /></td>
                <td className={cn(td, "text-xs")}>{t.priority > 0 ? <Pill kind="important">{PRIORITIES[Math.min(3, t.priority)]}</Pill> : <span className="text-muted">Normal</span>}</td>
                <td className={td}><TagChips tags={t.tags} /></td>
                <td className={cn(td, "text-xs text-muted")}>{folders.find((f) => f.id === t.folder_id)?.name ?? ""}</td>
                <td className={td}><SourcePill task={t} /></td>
                <td className={cn(td, "tabular whitespace-nowrap text-xs text-muted")}>{stepsText(t) ?? `${t.steps[0]?.duration_min ?? 0} min`}</td>
              </tr>);
          })}
        </tbody>
      </table>
    </div>
  );
}

/** The tab's focus item (BRAND.md §5): the task in focus with its time left and steps meter; else the next open task
 *  due (overdue and today first), so the page always says what comes first. */
function TaskFocus({ tasks, today, onOpen }: { tasks: Task[]; today: string; onOpen: (id: string) => void }) {
  const { state } = useLive();
  const active = state?.active_task;
  if (active) {
    const n = active.steps.length;
    const doneN = active.steps.filter((s) => s.status === "COMPLETED").length;
    const running = state.timer.state === "RUNNING";
    return <FocusReadout label={running ? "In focus · running" : "In focus"} hero={fmtMs(state.timer.remaining_ms)} unit="left"
      title={active.title} onOpen={() => onOpen(active.id)} caption={`${doneN} of ${n} step${n === 1 ? "" : "s"} done`}
      meter={n ? doneN / n : 0} meterTone="ok" meterLabel={`${doneN} of ${n} steps done`}
      actions={<Link to="/focus" className="inline-flex items-center gap-1 text-xs font-semibold text-ink-2 hover:underline">
        Open Focus <ArrowRight size={14} aria-hidden /></Link>} className="bg-surface" />;
  }
  const next = tasks.filter((t) => stageOf(t) !== "done" && !t.rrule_days && t.target_date <= today)
    .sort((a, b) => (a.target_date + (a.start_hhmm ?? "99")).localeCompare(b.target_date + (b.start_hhmm ?? "99")))[0];
  if (!next) return null;
  const late = next.target_date < today;
  return <FocusReadout label={late ? "First up · overdue" : "First up today"} title={next.title} onOpen={() => onOpen(next.id)}
    hero={next.start_hhmm ?? (late ? shortDay(next.target_date) : "Today")}
    caption={next.steps.length > 1 ? `${next.steps.length} steps · ${next.steps.reduce((m, s) => m + s.duration_min, 0)} min` : `${next.steps[0]?.duration_min ?? 25} min`}
    actions={<FocusButton t={next} />} className="bg-surface" />;
}

export default function TasksView() {
  const { state } = useLive();
  const [params, setParams] = useSearchParams();
  const [view, setViewState] = useState<TaskViewPrefs>(loadView);
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [allTags, setAllTags] = useState<Tag[]>([]);
  const [notes, setNotes] = useState<NoteBrief[]>([]);
  const [search, setSearch] = useState("");
  const today = todayIso();
  const openId = params.get("open");
  const set = (p: Partial<TaskViewPrefs>) => setViewState((v) => { const n = { ...v, ...p }; saveView(n); return n; });
  const open = useCallback((id: string | null) => setParams(id ? { open: id } : {}, { replace: true }), [setParams]);

  const load = useCallback(() => {
    api.tasks().then(setTasks).catch(() => undefined);
    api.folders().then((r) => setFolders(r.folders)).catch(() => undefined);
    api.tags().then((r) => setAllTags(r.tags)).catch(() => undefined);
    api.notes().then((r) => setNotes(r.notes)).catch(() => undefined);
  }, []);
  useEffect(() => { load(); }, [load, state?.revision]);

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    const base = applyFilters(tasks ?? [], view, today);
    return q ? base.filter((t) => t.title.toLowerCase().includes(q) || (t.note ?? "").toLowerCase().includes(q)
      || (t.tags ?? []).some((x) => x.name.toLowerCase().includes(q))) : base;
  }, [tasks, view, today, search]);
  const groups = useMemo(() => groupTasks(shown, view, today, folders), [shown, view, today, folders]);
  const task = openId && openId !== "new" ? (tasks ?? []).find((t) => t.id === openId) ?? null : null;

  return (
    <>
      <PageHeader title="Tasks" subtitle={tasks ? `${tasks.filter((t) => stageOf(t) !== "done").length} open · ${tasks.filter((t) => stageOf(t) === "done").length} done` : undefined}
 />
      <div className="mb-4 flex flex-wrap items-center gap-2" role="toolbar" aria-label="Task view">
        <div role="radiogroup" aria-label="Layout" className="flex rounded-[10px] bg-paper-2 p-1">
          {LAYOUTS.map((l) => (
            <button key={l.key} type="button" role="radio" aria-checked={view.layout === l.key} onClick={() => set({ layout: l.key })}
              className={cn("flex items-center gap-1.5 rounded-[8px] px-2.5 py-1 text-xs font-semibold",
                view.layout === l.key ? "bg-surface text-ink shadow-card" : "text-muted hover:text-ink")}>
              <l.icon size={14} aria-hidden /> {l.label}</button>))}
        </div>
        {view.layout !== "board" && (
          <label className="flex items-center gap-1.5 text-xs text-muted">Group
            <Select aria-label="Group by" value={view.group} onChange={(e) => set({ group: e.target.value as GroupBy })} className="h-8 w-32 py-0 text-xs">
              {GROUPS.map((g) => <option key={g.key} value={g.key}>{g.label}</option>)}</Select></label>)}
        <label className="flex items-center gap-1.5 text-xs text-muted">Sort
          <Select aria-label="Sort by" value={view.sort} onChange={(e) => set({ sort: e.target.value as SortBy })} className="h-8 w-28 py-0 text-xs">
            {SORTS.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</Select></label>
        <div className="relative ml-auto">
          <Search size={14} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search tasks" aria-label="Search tasks"
            className="h-8 w-44 rounded-lg border border-line bg-surface pl-8 pr-7 text-sm text-ink placeholder:text-muted focus:border-accent focus:outline-none" />
          {search && <button type="button" aria-label="Clear the search" onClick={() => setSearch("")}
            className="absolute right-1.5 top-1/2 grid h-5 w-5 -translate-y-1/2 place-items-center rounded-full text-muted hover:bg-paper-2"><X size={12} aria-hidden /></button>}
        </div>
        <FilterMenu view={view} set={set} tags={allTags} folders={folders} />
      </div>

      <div className={cn("grid items-start gap-3", openId && openId !== "new" && "xl:grid-cols-[minmax(0,1fr)_380px]")}>
        <div className="min-w-0 space-y-3">
          {/* making a task: a panel across the top that opens into the whole form */}
          {openId === "new" ? (
            <section aria-label="New task panel" className="rounded-[var(--radius-card)] bg-surface p-5 shadow-card">
              <NewTaskForm wide folders={folders} allTags={allTags}
                defaults={view.folder && view.folder !== "none" ? { folder_id: view.folder } : undefined}
                onMade={(id) => { load(); open(id); }} onCancel={() => open(null)} />
            </section>
          ) : (
            <button type="button" onClick={() => open("new")} aria-label="New task"
              className="flex w-full items-center gap-3 rounded-[var(--radius-card)] bg-surface px-5 py-4 text-left shadow-card transition-colors hover:bg-paper-2">
              <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-ink text-paper"><Plus size={16} aria-hidden /></span>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold text-ink">New task</span>
                <span className="block text-xs text-muted">Name, description, date, importance, folder and tags</span></span>
              <ChevronDown size={16} aria-hidden className="text-muted" />
            </button>)}
          <TaskFocus tasks={tasks ?? []} today={today} onOpen={open} />
          {tasks && shown.length === 0 && <Empty>{tasks.length ? "No task matches these filters." : "No tasks yet. Make one with New task, a brain dump or a note."}</Empty>}
          {view.layout === "board" && shown.length > 0 && <Board tasks={sortTasks(shown, view.sort)} today={today} picked={openId} open={open} folders={folders} />}
          {view.layout === "table" && shown.length > 0 && (view.group === "none"
            ? <TableView tasks={groups[0]?.tasks ?? []} today={today} picked={openId} open={open} folders={folders} />
            : groups.map((g) => (
              <section key={g.key} aria-label={g.label}>
                <h2 className="mb-1.5 px-1 text-lg font-bold">{g.label} <span className="tabular ml-1 rounded-[var(--radius-tag)] bg-paper-2 px-2 py-px text-xs font-semibold text-muted">{g.tasks.length}</span></h2>
                <TableView tasks={g.tasks} today={today} picked={openId} open={open} folders={folders} />
              </section>)))}
          {view.layout === "list" && shown.length > 0 && (
            <Sheet aria-label="Task list" className="gap-6">
              {groups.map((g) => g.tasks.length > 0 && (
                <section key={g.key} aria-label={g.label}>
                  <SectionTitle title={g.label} count={g.tasks.length} />
                  <ul className="space-y-0.5">
                    {g.tasks.map((t) => <li key={`${g.key}:${t.id}`}><TaskRow t={t} today={today} picked={openId === t.id} onOpen={() => open(t.id)} folders={folders} /></li>)}
                  </ul>
                </section>))}
            </Sheet>)}
        </div>
        {task && (
          <aside aria-label="Task details" className="scroll-soft rounded-[var(--radius-card)] bg-surface p-6 xl:sticky xl:top-6 xl:max-h-[calc(100vh-3rem)] xl:overflow-y-auto">
            <TaskEditor key={task.id} task={task} folders={folders} allTags={allTags} notes={notes} onOpenTask={open} onClose={() => open(null)} />
          </aside>)}
        {!task && openId && openId !== "new" && tasks && (
          <aside aria-label="Task details" className="rounded-[var(--radius-card)] bg-surface p-6">
            <Empty>That task is gone.</Empty></aside>)}
      </div>
    </>
  );
}

