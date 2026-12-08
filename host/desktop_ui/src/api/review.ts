/* Review rituals (host/service/review, /api/v1/review): focus progress, the end-of-day shutdown, the weekly review
   and the "stuck?" moves. Kept apart from client.ts so the review feature stays in its own files. */
import { ApiError } from "./client";

const BASE = "/api/v1/review";

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(BASE + path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export interface DayCount { date: string; steps: number; minutes: number }
export interface FocusStats {
  today: DayCount;
  days: DayCount[];
  week: { steps: number; minutes: number; active_days: number; tasks_done: number };
  best_day: DayCount | null;
  finished: { id: string; title: string; day: string }[];
  words: string;
}

/** An item of a day (the calendar's kinds: 0 task, 1 reminder, 2 alarm). */
export interface ReviewItem { id: string; title: string; hhmm: string; kind: number; done?: boolean; active?: boolean;
  overdue?: boolean; recurring?: boolean; date?: string }

export interface FirstThing { id: string; title: string; date: string; hhmm: string | null; new: boolean }
export interface ShutdownRecord { kind: "shutdown"; period: string; done_at: string; left_off?: string;
  first?: FirstThing | null; moved?: string[] }
export interface WeeklyRecord { kind: "weekly"; period: string; done_at: string; intentions?: string[]; note?: string }

export interface ShutdownFacts {
  date: string;
  tomorrow: string;
  done: ReviewItem[];
  steps_done: { title: string; task: string; minutes: number }[];
  minutes_done: number;
  open: ReviewItem[];
  parked_today: { id: string; title: string }[];
  loose_ends: number;
  tomorrow_items: ReviewItem[];
  timer_running: boolean;
  record: ShutdownRecord | null;
  previous: ShutdownRecord | null;
}

export interface ParkedRow { id: string; title: string; has_steps: boolean; age_days: number; note: string }
export interface WeeklyFacts {
  week_start: string;
  today: string;
  stats: FocusStats;
  parked: ParkedRow[];
  overdue: ReviewItem[];
  meeting_items: { meeting_id: string; meeting: string; index: number; task: string; due_date: string | null; mine: boolean }[];
  meeting_items_total: number;
  upcoming: { date: string; items: ReviewItem[] }[];
  last_week: WeeklyRecord | null;
  record: WeeklyRecord | null;
}

export interface ShutdownIn { left_off?: string; carry_over?: boolean; first_title?: string | null;
  first_task_id?: string | null; first_hhmm?: string | null; first_where?: string | null }

export const review = {
  stats: (days = 14) => req<FocusStats>("GET", `/stats?days=${days}`),
  shutdown: () => req<ShutdownFacts>("GET", "/shutdown"),
  closeDay: (body: ShutdownIn) =>
    req<{ record: ShutdownRecord; first: FirstThing | null; moved: string[] }>("POST", "/shutdown", body),
  weekly: () => req<WeeklyFacts>("GET", "/weekly"),
  saveWeek: (intentions: string[], note: string) => req<WeeklyRecord>("POST", "/weekly", { intentions, note }),
  starter: (step_id?: string) => req<{ step: { id: string; title: string } }>("POST", "/unstick/starter",
    step_id ? { step_id } : {}),
  capture: (text: string) => req<{ parked_id: string }>("POST", "/unstick/capture", { text }),
  cue: (task_id: string, cue: string) => req<{ ok: boolean }>("POST", "/unstick/cue", { task_id, cue }),
};

/** "Thu, Nov 26" for an ISO day. */
export function dayName(iso: string, long = false): string {
  return new Date(`${iso}T12:00:00`).toLocaleDateString([], long
    ? { weekday: "long", month: "short", day: "numeric" } : { weekday: "short", month: "short", day: "numeric" });
}

/** The Monday after `iso` (a week's review moves things to "next week"). */
export function nextMonday(iso: string): string {
  const d = new Date(`${iso}T12:00:00`);
  d.setDate(d.getDate() + (((8 - d.getDay()) % 7) || 7));
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
