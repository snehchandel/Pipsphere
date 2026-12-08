import type { Folder, Task } from "../api/types";
import { shiftIso } from "../components/DateStrip";

/* The Tasks page's view: layout, grouping, order and filters, kept between visits (localStorage). Pure functions,
   so the list, the board and the table all show the same tasks in the same order. */

export type Stage = "todo" | "doing" | "done";
export type Layout = "list" | "board" | "table";
export type GroupBy = "none" | "stage" | "due" | "priority" | "tag" | "folder" | "source";
export type SortBy = "due" | "priority" | "title" | "created";
export type DueFilter = "any" | "overdue" | "today" | "week" | "later" | "repeating";

export interface TaskViewPrefs {
  layout: Layout; group: GroupBy; sort: SortBy; hideDone: boolean;
  stages: Stage[]; due: DueFilter; importantOnly: boolean; sources: string[]; tags: string[]; folder: string;
}

export const DEFAULT_VIEW: TaskViewPrefs = {
  layout: "list", group: "due", sort: "due", hideDone: false,
  stages: [], due: "any", importantOnly: false, sources: [], tags: [], folder: "",
};

const KEY = "pip.tasks.view";

export function loadView(): TaskViewPrefs {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? { ...DEFAULT_VIEW, ...(JSON.parse(raw) as Partial<TaskViewPrefs>) } : DEFAULT_VIEW;
  } catch {
    return DEFAULT_VIEW;
  }
}

export function saveView(v: TaskViewPrefs): void {
  try { localStorage.setItem(KEY, JSON.stringify(v)); } catch { /* private mode: the view just isn't kept */ }
}

/** How many filters narrow the list (the Filter button shows it). */
export function filterCount(v: TaskViewPrefs): number {
  return (v.stages.length ? 1 : 0) + (v.due !== "any" ? 1 : 0) + (v.importantOnly ? 1 : 0) + (v.sources.length ? 1 : 0)
    + (v.tags.length ? 1 : 0) + (v.folder ? 1 : 0);
}

export const STAGES: { key: Stage; label: string }[] = [
  { key: "todo", label: "To do" }, { key: "doing", label: "In progress" }, { key: "done", label: "Done" }];

/** Done = completed. Otherwise the column the user dragged it to, else in progress once it is in focus or a step
 *  is done, else to do. */
export function stageOf(t: Task): Stage {
  if (t.status === "COMPLETED") return "done";
  if (t.board === "todo" || t.board === "doing") return t.board;
  if (t.status === "ACTIVE" || t.steps.some((s) => s.status === "COMPLETED")) return "doing";
  return "todo";
}

export const SOURCES: Record<string, string> = {
  manual: "Added here", brain_dump: "Brain dump", meeting: "Meeting", note: "Note", reminder: "Reminder",
};
export function sourceLabel(src: string | null | undefined): string {
  return SOURCES[src ?? ""] ?? "Other";
}

export const PRIORITIES = ["Normal", "Important", "High", "Urgent"];

const WEEK = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];


/** Which due bucket a task falls in (the same rules as Today: a repeating task is due today on its weekdays). */
export function dueOf(t: Task, today: string): Exclude<DueFilter, "any"> | "done" {
  if (t.rrule_days) {
    const code = WEEK[(new Date(`${today}T12:00:00`).getDay() + 6) % 7];
    const due = t.target_date <= today && t.rrule_days.split(",").includes(code) && !(t.done_dates ?? []).includes(today);
    return due ? "today" : "repeating";
  }
  if (t.status === "COMPLETED") return "done";
  if (t.target_date < today) return "overdue";
  if (t.target_date === today) return "today";
  return t.target_date <= shiftIso(today, 7) ? "week" : "later";
}

const DUE_LABEL: Record<string, string> = {
  overdue: "Overdue", today: "Today", week: "Next 7 days", later: "Later", repeating: "Repeating", done: "Done",
};
const DUE_ORDER = ["overdue", "today", "week", "later", "repeating", "done"];

export function applyFilters(tasks: Task[], v: TaskViewPrefs, today: string): Task[] {
  return tasks.filter((t) => {
    if (t.status === "ARCHIVED") return false;
    const stage = stageOf(t);
    if (v.hideDone && stage === "done") return false;
    if (v.stages.length && !v.stages.includes(stage)) return false;
    if (v.due !== "any") {
      const d = dueOf(t, today);
      if (v.due === "week" ? !(d === "today" || d === "week") : d !== v.due) return false;
    }
    if (v.importantOnly && !(t.priority > 0)) return false;
    if (v.sources.length && !v.sources.includes(t.source ?? "")) return false;
    if (v.tags.length && !(t.tags ?? []).some((x) => v.tags.includes(x.name))) return false;
    if (v.folder === "none" ? !!t.folder_id : v.folder && t.folder_id !== v.folder) return false;
    return true;
  });
}

export function sortTasks(tasks: Task[], by: SortBy): Task[] {
  const byDue = (a: Task, b: Task) => a.target_date.localeCompare(b.target_date)
    || (a.start_hhmm || "99").localeCompare(b.start_hhmm || "99");
  const cmp: Record<SortBy, (a: Task, b: Task) => number> = {
    due: (a, b) => byDue(a, b) || b.priority - a.priority,
    priority: (a, b) => b.priority - a.priority || byDue(a, b),
    title: (a, b) => a.title.localeCompare(b.title),
    created: (a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""),
  };
  return [...tasks].sort(cmp[by]);
}

export interface TaskGroup { key: string; label: string; tasks: Task[] }

/** Groups in a fixed, meaningful order (Overdue before Today, Urgent before Normal); a task with several tags is
 *  listed under each. Done tasks always go last, the latest few only, unless the user filters for them. */
export function groupTasks(tasks: Task[], v: TaskViewPrefs, today: string, folders: Folder[]): TaskGroup[] {
  const sorted = sortTasks(tasks, v.sort);
  if (v.group === "none") return [{ key: "all", label: "All tasks", tasks: sorted }];
  const groups = new Map<string, TaskGroup>();
  const put = (key: string, label: string, t: Task) => {
    const g = groups.get(key) ?? { key, label, tasks: [] };
    g.tasks.push(t);
    groups.set(key, g);
  };
  const folderName = new Map(folders.map((f) => [f.id, f.name]));
  for (const t of sorted) {
    if (v.group === "stage") { const s = stageOf(t); put(s, STAGES.find((x) => x.key === s)?.label ?? s, t); }
    else if (v.group === "due") { const d = dueOf(t, today); put(d, DUE_LABEL[d], t); }
    else if (v.group === "priority") put(String(3 - Math.min(3, t.priority)), PRIORITIES[Math.min(3, t.priority)], t);
    else if (v.group === "source") put(t.source ?? "~", sourceLabel(t.source), t);
    else if (v.group === "folder") put(t.folder_id ? `f:${folderName.get(t.folder_id) ?? ""}` : "~", t.folder_id ? folderName.get(t.folder_id) ?? "Folder" : "No folder", t);
    else if (v.group === "tag") {
      if (!t.tags?.length) put("~", "No tags", t);
      for (const tag of t.tags ?? []) put(`t:${tag.name.toLowerCase()}`, tag.name, t);
    }
  }
  const order = (k: string) => (v.group === "due" ? DUE_ORDER.indexOf(k) : v.group === "stage" ? STAGES.findIndex((s) => s.key === k) : 0);
  const out = [...groups.values()].sort((a, b) => order(a.key) - order(b.key)
    || (a.key === "~" ? 1 : 0) - (b.key === "~" ? 1 : 0) || a.key.localeCompare(b.key));
  if (v.group === "due") {
    const done = out.find((g) => g.key === "done");
    if (done) done.tasks = [...done.tasks].sort((a, b) => b.target_date.localeCompare(a.target_date)).slice(0, v.stages.includes("done") ? 200 : 15);
  }
  return out;
}

export function shortDay(iso: string): string {
  return new Date(`${iso}T12:00:00`).toLocaleDateString([], { month: "short", day: "numeric" });
}
