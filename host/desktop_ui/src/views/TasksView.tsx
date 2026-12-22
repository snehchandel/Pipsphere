import { Bell, Columns3, Crosshair, FileText, Filter, Folder as FolderIcon, LayoutList, ListChecks, NotebookPen, Play, Plus, Repeat, Search, Sparkles, Table2, Users, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Folder, NoteBrief, Tag, Task } from "../api/types";
import { focusItem } from "../components/SidePanels";
import { NewTaskForm, setStage, SourcePill, TaskEditor } from "../components/TaskPanel";
import { KindIcon, MeetingPill } from "../components/ui/pill";
import { ListRow } from "../components/ui/listrow";
import { Panel, PanelHeader, TopBar } from "../components/ui/shell";
import { usePendingDeletes } from "../lib/toast";
import { Button } from "../components/ui/button";
import { Pill } from "../components/ui/pill";
import { Empty, Select } from "../components/ui/primitives";
import {
  applyFilters, dueOf, filterCount, groupTasks, loadView, PRIORITIES, saveView, shortDay, sortTasks, sourceLabel, SOURCES,
  stageOf, STAGES, type DueFilter, type GroupBy, type Layout, type SortBy, type Stage, type TaskViewPrefs,
} from "../lib/taskView";
import { cn, todayIso } from "../lib/utils";
import { formatTime } from "../lib/format";
import { Checkbox, IconButton, KindCheck, Tabs } from "../components/ui/controls";
import { MOD } from "../lib/platform";

const SOURCE_ICON: Record<string, typeof Bell> = { meeting: Users, note: NotebookPen, reminder: Bell, brain_dump: Sparkles, manual: FileText };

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
      className={cn("h-6 cursor-pointer rounded-full border px-2.5 text-xs font-medium", on ? "border-accent-line bg-accent-soft text-ink" : "border-line text-ink-2 hover:bg-paper-2")}>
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
      <Button size="sm" variant={n ? "secondary" : "ghost"} aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Filter size={16} aria-hidden /> Filter{n ? ` · ${n}` : ""}</Button>
      {open && (
        <div role="dialog" aria-label="Filter tasks" className="absolute right-0 z-30 mt-1 w-80 rounded-row border border-line bg-surface p-3 shadow-raised">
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
          <Select aria-label="Folder" value={view.folder} onChange={(e) => set({ folder: e.target.value })} >
            <option value="">Any folder</option>
            <option value="none">No folder</option>
            {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </Select>
          <div className="mt-4 flex items-center justify-between">
            <label className="flex items-center gap-2 text-sm"><Checkbox label="Hide done tasks" checked={view.hideDone}
              onChange={(checked: boolean) => set({ hideDone: checked })} /> Hide done</label>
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
  return <span className={cn("tabular", d === "overdue" && "font-semibold text-today")}>{day}{t.start_hhmm ? ` · ${formatTime(t.start_hhmm)}` : ""}</span>;
}

function Tick({ t, today, run }: { t: Task; today: string; run: ReturnType<typeof useLive>["run"] }) {
  const done = stageOf(t) === "done";
  const repeatsToday = !!t.rrule_days && dueOf(t, today) === "today";
  if (t.rrule_days && !repeatsToday) return <span aria-hidden className="h-4 w-4 shrink-0" />;
  return (
    <KindCheck kind="task" checked={done} important={t.priority > 0} disabled={t.status === "ACTIVE"}
      label={done ? `Mark ${t.title} not done` : `Mark ${t.title} done`}
      onChange={() => void run(() => repeatsToday ? api.occurTask(t.id, today, true) : api.patchTask(t.id, { status: done ? "SCHEDULED" : "COMPLETED" }))} />
  );
}

function stepsText(t: Task): string | null {
  if (t.steps.length <= 1) return null;
  return `${t.steps.filter((s) => s.status === "COMPLETED").length}/${t.steps.length} steps`;
}

/** Put an open task on the timer (paused, its first open step loaded) and go to Focus, where it can be broken into
 *  steps. Hidden for done tasks and for the task already in focus. */
function FocusButton({ t }: { t: Task }) {
  const { state, run } = useLive();
  const nav = useNavigate();
  if (stageOf(t) === "done" || state?.active_task?.id === t.id) return null;
  return (
    <IconButton label={`Focus on ${t.title}`} title="Put it on the timer and open Focus"
      onClick={async (e) => { e.stopPropagation(); await focusItem(run, { kind: "task", id: t.id }); nav("/focus"); }}>
      <Play size={16} aria-hidden /></IconButton>
  );
}

function dueLabel(t: Task, today: string): { text: string; late: boolean } {
  if (t.rrule_days) return { text: t.rrule_days.split(",").map((d) => d[0] + d[1].toLowerCase()).join(" "), late: false };
  const d = dueOf(t, today);
  if (t.start_hhmm && t.target_date === today) return { text: formatTime(t.start_hhmm), late: d === "overdue" };
  const day = t.target_date === today ? "Today" : t.target_date === todayIso(1) ? "Tomorrow" : shortDay(t.target_date);
  return { text: day, late: d === "overdue" };
}

/** One task: a 32 px row in the list (DESIGN v3 §4.4), or a card on the board. Kind is the checkbox; importance its
 *  red box; repeats, in focus, steps and source are icons; at most two tags. */
function TaskRow({ t, today, picked, onOpen, card = false, folders, lit = false }: {
  t: Task; today: string; picked: boolean; onOpen: () => void; card?: boolean; folders: Folder[]; lit?: boolean;
}) {
  const { state, run } = useLive();
  const done = stageOf(t) === "done";
  const folder = t.folder_id ? folders.find((f) => f.id === t.folder_id)?.name : null;
  const steps = stepsText(t);
  const due = dueLabel(t, today);
  const inFocus = state?.active_task?.id === t.id;
  const SrcIcon = t.source ? SOURCE_ICON[t.source] : undefined;
  const icons = [
    t.rrule_days && { icon: Repeat, label: "Repeats" },
    inFocus && { icon: Crosshair, label: "In focus", tone: "today" as const },
    !!steps && { icon: ListChecks, label: steps },
    !!folder && { icon: FolderIcon, label: `Folder: ${folder}` },
    SrcIcon && t.source !== "manual" && t.source !== "meeting" && { icon: SrcIcon, label: `From ${sourceLabel(t.source ?? "")}` },
  ];
  if (card) return (
    <div role="button" tabIndex={0} onClick={onOpen} data-testid="task-row" aria-label={t.title}
      onKeyDown={(e) => { if (e.key === "Enter" && e.target === e.currentTarget) onOpen(); }}
      draggable onDragStart={(e: DragEvent) => { e.dataTransfer.setData("text/pip-task", t.id); e.dataTransfer.effectAllowed = "move"; }}
      className={cn("group/row flex cursor-pointer items-start gap-2 rounded-row border border-line bg-surface px-2.5 py-2 text-left hover:border-line-strong active:cursor-grabbing",
        picked && "bg-accent-soft", inFocus && "lit")}>
      <span className="mt-0.5" onClick={(e) => e.stopPropagation()}><Tick t={t} today={today} run={run} /></span>
      <span className="min-w-0 flex-1">
        <span className={cn("line-clamp-2 text-sm font-medium text-ink", done && "text-done line-through")}>{t.title}</span>
        <span className="mt-1 flex items-center gap-1.5 text-xs text-muted">
          <span className={cn("tabular font-mono", due.late && "font-semibold text-danger")}>{due.text}</span>
          {(icons.filter(Boolean) as { icon: typeof Repeat; label: string }[]).map((i) => <i.icon key={i.label} size={15} aria-label={i.label} role="img" />)}
          {(t.tags ?? []).slice(0, 2).map((x) => <span key={x.id} className="truncate">#{x.name}</span>)}
        </span>
        {t.source === "meeting" && <span className="mt-1.5 flex" onClick={(e) => e.stopPropagation()}><SourcePill task={t} /></span>}
      </span>
    </div>
  );
  return (
    <ListRow data-testid="task-row" check={<KindIcon kind="task" />} tick={<Tick t={t} today={today} run={run} />} title={t.title} titleText={t.note ? `${t.title}\n${t.note}` : t.title}
      onOpen={onOpen} done={done} selected={picked} lit={lit || inFocus} tags={(t.tags ?? []).map((x) => x.name)} icons={icons}
      pills={t.source === "meeting" ? <SourcePill task={t} /> : <MeetingPill id={t.id} />}
      time={due.text} timeTone={due.late && !done ? "danger" : undefined}
      actions={!done ? <FocusButton t={t} /> : undefined} />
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
          className={cn("min-h-40 rounded-panel bg-paper-2 p-2", over === c.key && "ring-1 ring-accent")}>
          <PanelHeader title={c.label} count={c.tasks.length} />
          <div className="space-y-1.5">
            {c.tasks.map((t) => <TaskRow key={t.id} t={t} today={today} picked={picked === t.id} onOpen={() => open(t.id)} card folders={folders} />)}
            {c.tasks.length === 0 && <p className="rounded-row border border-dashed border-line-strong px-2 py-4 text-center text-xs text-muted">Drag a task here</p>}
          </div>
        </section>))}
    </div>
  );
}

function TableView({ tasks, today, picked, open, folders }: {
  tasks: Task[]; today: string; picked: string | null; open: (id: string) => void; folders: Folder[];
}) {
  const { run } = useLive();
  const th = "h-8 px-2 text-left text-2xs font-semibold uppercase tracking-wider text-muted";
  const td = "h-8 px-2 align-middle";
  return (
    <div className="overflow-x-auto rounded-panel bg-surface p-2 shadow-card">
      <table className="w-full min-w-[760px] text-sm">
        <thead><tr>
          <th className={th}>Name</th><th className={th}>Status</th><th className={th}>Due</th><th className={th}>Importance</th>
          <th className={th}>Tags</th><th className={th}>Folder</th><th className={th}>Source</th><th className={th}>Steps</th></tr></thead>
        <tbody>
          {tasks.map((t) => {
            const stage = stageOf(t);
            return (
              <tr key={t.id} data-testid="task-row" onClick={() => open(t.id)}
                className={cn("cursor-pointer hover:bg-paper-2 [&>td:first-child]:rounded-l-control [&>td:last-child]:rounded-r-control", picked === t.id && "bg-paper-2")}>
                <td className={td}><span className="group/row flex items-center gap-2" onClick={(e) => { if ((e.target as HTMLElement).closest("[role=checkbox]")) e.stopPropagation(); }}><Tick t={t} today={today} run={run} />
                  <span className={cn("min-w-0 flex-1 truncate text-sm font-medium", stage === "done" && "text-done line-through")}>{t.title}</span>
                  <span className="row-actions"><FocusButton t={t} /></span></span></td>
                <td className={td} onClick={(e) => e.stopPropagation()}>
                  <Select aria-label={`Status of ${t.title}`} value={stage} className="h-7 w-32 text-xs"
                    onChange={(e) => void run(() => setStage(t, e.target.value as Stage))}>
                    {STAGES.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</Select></td>
                <td className={cn(td, "whitespace-nowrap font-mono text-xs")}><DueText t={t} today={today} /></td>
                <td className={cn(td, "text-xs")}>{t.priority > 0 ? <span className="font-semibold text-danger">{PRIORITIES[Math.min(3, t.priority)]}</span> : <span className="text-muted">Normal</span>}</td>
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

export default function TasksView() {
  const { state } = useLive();
  const [params, setParams] = useSearchParams();
  const [view, setViewState] = useState<TaskViewPrefs>(loadView);
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [allTags, setAllTags] = useState<Tag[]>([]);
  const [notes, setNotes] = useState<NoteBrief[]>([]);
  const [search, setSearch] = useState("");
  const pending = usePendingDeletes();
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
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "n") { e.preventDefault(); open("new"); } };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open]);

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    const base = applyFilters((tasks ?? []).filter((t) => !pending.has(`task:${t.id}`)), view, today);
    return q ? base.filter((t) => t.title.toLowerCase().includes(q) || (t.note ?? "").toLowerCase().includes(q)
      || (t.tags ?? []).some((x) => x.name.toLowerCase().includes(q))) : base;
  }, [tasks, view, today, search, pending]);
  const groups = useMemo(() => groupTasks(shown, view, today, folders), [shown, view, today, folders]);
  const task = openId && openId !== "new" ? (tasks ?? []).find((t) => t.id === openId) ?? null : null;

  const openN = (tasks ?? []).filter((t) => stageOf(t) !== "done").length;
  const firstOpen = !state?.active_task ? shown.find((t) => stageOf(t) !== "done" && !t.rrule_days && t.target_date <= today) : undefined;
  const [doneOpen, setDoneOpen] = useState(() => localStorage.getItem("pip-fold-tasks-done") === "1");
  return (
    <>
      <TopBar title="Tasks" meta={tasks ? `${openN} open` : undefined}
        tip="Every task as a list, a board or a table. Ctrl+Tab switches the view."
        tabs={<Tabs label="Layout" hotkeys value={view.layout} onChange={(l) => set({ layout: l })}
          tabs={LAYOUTS.map((l) => ({ value: l.key, label: l.label, icon: <l.icon size={16} aria-hidden /> }))} />}
        primary={<Button variant="primary" onClick={() => open("new")} aria-keyshortcuts="Control+N" title={`Add task (${MOD}+N)`}><Plus size={16} aria-hidden /> Add task</Button>} />
      <div className="mb-2 flex flex-wrap items-center gap-1.5" role="toolbar" aria-label="Task view">
        <div className="relative">
          <Search size={16} aria-hidden className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-muted" />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search tasks" aria-label="Search tasks"
            className="h-7 w-48 rounded-control border border-line bg-surface pl-7 pr-7 text-sm text-ink placeholder:text-muted focus:border-accent focus:outline-none" />
          {search && <button type="button" aria-label="Clear the search" onClick={() => setSearch("")}
            className="absolute right-1 top-1/2 grid h-5 w-5 -translate-y-1/2 cursor-pointer place-items-center rounded-full text-muted hover:bg-paper-2"><X size={14} aria-hidden /></button>}
        </div>
        <span className="flex-1" />
        {view.layout !== "board" && (
          <label className="flex items-center gap-1 text-xs text-muted">Group
            <Select aria-label="Group by" value={view.group} onChange={(e) => set({ group: e.target.value as GroupBy })} className="h-7 w-32 text-xs">
              {GROUPS.map((g) => <option key={g.key} value={g.key}>{g.label}</option>)}</Select></label>)}
        <label className="flex items-center gap-1 text-xs text-muted">Sort
          <Select aria-label="Sort by" value={view.sort} onChange={(e) => set({ sort: e.target.value as SortBy })} className="h-7 w-28 text-xs">
            {SORTS.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</Select></label>
        <FilterMenu view={view} set={set} tags={allTags} folders={folders} />
      </div>

      <div className={cn("grid items-start gap-3", openId && openId !== "new" && "xl:grid-cols-[minmax(0,1fr)_380px]")}>
        <div className="min-w-0 space-y-3">
          {/* Add task: an inline composer at the top of the list, never a panel that is always open */}
          {openId === "new" && (
            <Panel aria-label="New task panel" className="p-4">
              <NewTaskForm wide folders={folders} allTags={allTags}
                defaults={view.folder && view.folder !== "none" ? { folder_id: view.folder } : undefined}
                onMade={(id) => { load(); open(id); }} onCancel={() => open(null)} />
            </Panel>)}
          {tasks && shown.length === 0 && <Empty>{tasks.length ? "No task matches these filters." : "No tasks yet. Add one, or make them from a brain dump or a note."}</Empty>}
          {view.layout === "board" && shown.length > 0 && <Board tasks={sortTasks(shown, view.sort)} today={today} picked={openId} open={open} folders={folders} />}
          {view.layout === "table" && shown.length > 0 && (view.group === "none"
            ? <TableView tasks={groups[0]?.tasks ?? []} today={today} picked={openId} open={open} folders={folders} />
            : groups.map((g) => (
              <section key={g.key} aria-label={g.label}>
                <PanelHeader title={g.label} count={g.tasks.length} />
                <TableView tasks={g.tasks} today={today} picked={openId} open={open} folders={folders} />
              </section>)))}
          {view.layout === "list" && shown.length > 0 && (
            <Panel list aria-label="Task list" className="gap-2">
              {groups.map((g) => g.tasks.length > 0 && (() => {
                const fold = g.key === "done" && groups.length > 1;
                const shownG = !fold || doneOpen;
                return (
                  <section key={g.key} aria-label={g.label}>
                    <PanelHeader title={g.label} count={g.tasks.length} open={shownG}
                      onToggle={fold ? () => { localStorage.setItem("pip-fold-tasks-done", doneOpen ? "0" : "1"); setDoneOpen(!doneOpen); } : undefined} />
                    {shownG && <ul>
                      {g.tasks.map((t) => <TaskRow key={`${g.key}:${t.id}`} t={t} today={today} picked={openId === t.id} onOpen={() => open(t.id)}
                        folders={folders} lit={firstOpen?.id === t.id && g.key !== "done"} />)}
                    </ul>}
                  </section>);
              })())}
            </Panel>)}
        </div>
        {task && (
          <aside aria-label="Task details" className="scroll-soft rounded-panel bg-surface p-4 shadow-card xl:sticky xl:top-0 xl:max-h-[calc(100vh-4.5rem)] xl:overflow-y-auto">
            <TaskEditor key={task.id} task={task} folders={folders} allTags={allTags} notes={notes} onOpenTask={open} onClose={() => open(null)} />
          </aside>)}
        {!task && openId && openId !== "new" && tasks && (
          <aside aria-label="Task details" className="rounded-panel bg-surface p-4">
            <Empty>That task is gone.</Empty></aside>)}
      </div>
    </>
  );
}
