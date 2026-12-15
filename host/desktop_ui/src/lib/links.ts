/* Every item opens in its home tab, deep-linked to that item (docs/design_audit.md): one map so Today, Upcoming,
   the Calendar's day panel, folder pages and search all link the same way. */

export type HomeKind = "task" | "reminder" | "alarm" | "meeting" | "event" | "note";

/** The calendar API's item kinds (0 task, 1 reminder, 2 alarm, 3 meeting action item, 4 outside event). */
const BY_NUMBER: HomeKind[] = ["task", "reminder", "alarm", "meeting", "event"];

export const HOME_NAME: Record<HomeKind, string> = {
  task: "Tasks", reminder: "Reminders", alarm: "Alarms", meeting: "Meetings", event: "Calendar", note: "Notes",
};

/** Where an item lives: tasks in Tasks, reminders in Reminders, alarms in Alarms, a meeting's action item in its
 *  meeting, an outside event on its day in the Calendar, a note in Notes. */
export function hrefOf(item: { kind: number | HomeKind; id: string; meeting_id?: string | null }, date?: string): string {
  const kind = typeof item.kind === "number" ? BY_NUMBER[item.kind] ?? "task" : item.kind;
  const id = encodeURIComponent(item.id);
  switch (kind) {
    case "task": return `/tasks?open=${id}`;
    case "reminder": return `/reminders?open=${id}`;
    case "alarm": return `/alarms?open=${id}`;
    case "meeting": return item.meeting_id ? `/meetings?id=${encodeURIComponent(item.meeting_id)}` : "/meetings";
    case "note": return `/notes/${id}`;
    default: return `/calendar?${date ? `date=${date}&` : ""}item=${id}`;
  }
}

/** A meeting's own page: by id when known, else by its name (Meetings opens the newest meeting of that name). */
export function meetingHref(id?: string | null, title?: string | null): string {
  if (id) return `/meetings?id=${encodeURIComponent(id)}`;
  return title ? `/meetings?title=${encodeURIComponent(title)}` : "/meetings";
}

export function homeOf(kind: number | HomeKind): string {
  return HOME_NAME[typeof kind === "number" ? BY_NUMBER[kind] ?? "task" : kind];
}

/** "in 25 min", "in 2 h 5 min", "now", "12 min ago" (the hero readout's caption). */
export function untilText(ms: number): string {
  const m = Math.round(ms / 60_000);
  if (Math.abs(m) < 1) return "now";
  const a = Math.abs(m);
  const t = a < 60 ? `${a} min` : `${Math.floor(a / 60)} h${a % 60 ? ` ${a % 60} min` : ""}`;
  return m > 0 ? `in ${t}` : `${t} ago`;
}

/** "17:00" -> the user's own clock ("5:00 p.m." or "17:00"). */
export function clockOf(hhmm: string | null | undefined): string {
  const m = /^(\d{1,2}):(\d{2})$/.exec(hhmm || "");
  if (!m) return "";
  return new Date(2000, 0, 1, Number(m[1]), Number(m[2])).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** A local date (YYYY-MM-DD) + "HH:MM" as a Date. */
export function at(date: string, hhmm: string): Date {
  return new Date(`${date}T${hhmm || "00:00"}:00`);
}
