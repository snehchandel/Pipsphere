import { clsx } from "clsx";
import type { ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

export function todayIso(offsetDays = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function localTime(utcIso: string): string {
  const d = new Date(utcIso);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** When a task is scheduled: "3:00 p.m." today, "Tomorrow · 3:00 p.m.", else "Tue, Dec 8 · 3:00 p.m." (the user's
 *  own clock). Null when the task has no time. */
export function scheduledLabel(date: string | null | undefined, hhmm: string | null | undefined): string | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm || "");
  if (!m) return null;
  const time = new Date(2000, 0, 1, Number(m[1]), Number(m[2])).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (!date || date === todayIso()) return time;
  if (date === todayIso(1)) return `Tomorrow · ${time}`;
  const d = new Date(`${date}T00:00`);
  return `${d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })} · ${time}`;
}