import { useSyncExternalStore } from "react";
import type { Plan } from "../api/types";

/** A plan request in flight (Kimi takes 20-40 s), then its outcome for a few seconds. One at a time: a newer
 *  request takes over the banner (PlanningNotice in the app shell) and the older one's outcome is not shown. */
export interface PlanJob {
  id: number;
  label: string;
  started: number;
  phase: "running" | "done";
  result?: string;
  detail?: string;
  link?: { to: string; label: string };
}

export type PlanOutcome = Pick<PlanJob, "result" | "detail" | "link">;

const SHOW_DONE_MS = 10000;
let job: PlanJob | null = null;
let seq = 0;
let hideTimer: number | undefined;
const subs = new Set<() => void>();
const emit = () => subs.forEach((f) => f());

function subscribe(f: () => void) {
  subs.add(f);
  return () => { subs.delete(f); };
}

export function usePlanJob(): PlanJob | null {
  return useSyncExternalStore(subscribe, () => job);
}

export function dismissPlanJob(id?: number) {
  if (!job || (id !== undefined && job.id !== id)) return;
  job = null;
  emit();
}

/** Runs `fn` (which resolves to undefined on failure, like `useLive().run`) with the planning banner up.
 *  On success `describe` says what happened; returning null just closes the banner. */
export async function trackPlanning<T>(label: string, fn: () => Promise<T | undefined>,
  describe: (r: T) => PlanOutcome | null): Promise<T | undefined> {
  const id = ++seq;
  window.clearTimeout(hideTimer);
  job = { id, label, started: Date.now(), phase: "running" };
  emit();
  const r = await fn();
  if (job?.id !== id) return r;
  const out = r === undefined ? null : describe(r);
  if (!out) {
    dismissPlanJob(id);
    return r;
  }
  job = { ...job, phase: "done", ...out };
  emit();
  hideTimer = window.setTimeout(() => dismissPlanJob(id), SHOW_DONE_MS);
  return r;
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** "Planned “Finish the Q3 report” · 4 steps" + "1 tangent parked · 1 alarm or reminder set". */
export function describePlan(plan: Plan, committed: boolean): PlanOutcome {
  const extras = [
    plan.parked.length ? `${plural(plan.parked.length, "tangent")} parked` : "",
    plan.scheduled.length ? `${plural(plan.scheduled.length, "alarm or reminder", "alarms and reminders")} set` : "",
  ].filter(Boolean);
  const t = plan.active_task;
  if (!committed) {
    return { result: "Your plan is ready to review", detail: plan.summary || undefined };
  }
  if (plan.needs_confirmation) {
    return { result: "Almost there: confirm the time", detail: plan.summary || undefined };
  }
  if (t) {
    return { result: `Planned “${t.title}” · ${plural(t.steps.length, "step")}`,
      detail: extras.length ? `${extras.join(" · ")}. It's on Today.` : "It's on Today.",
      link: { to: "/focus", label: "Open Focus" } };
  }
  return { result: plan.summary || "Planned", detail: extras.length ? `${extras.join(" · ")}.` : undefined };
}

export function shortTitle(s: string, max = 60) {
  return s.length > max ? `${s.slice(0, max - 1).trimEnd()}…` : s;
}
