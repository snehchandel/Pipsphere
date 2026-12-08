import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { CalItem } from "../api/types";

/* One source for "what is on a day": the host's /calendar items (tasks, reminders, alarms incl. repeating ones,
   meeting action items still to decide, events from synced calendars), the same day items the Calendar and Upcoming
   pages show. Today, its counts and its date strip all read it, so they can never disagree. */

export type DayMap = Record<string, CalItem[]>;

/** Items for `days` days from `start`, refetched whenever the state, a meeting or the calendar sync changes. */
export function useAgenda(start: string, days: number, enabled = true): { byDay: DayMap; loaded: boolean; reload: () => void } {
  const { state, meetingEvt } = useLive();
  const [byDay, setByDay] = useState<DayMap>({});
  const [loaded, setLoaded] = useState(false);
  const load = useCallback(() => {
    if (!enabled) return;
    api.calendar(start, days).then((rows) => {
      setByDay(Object.fromEntries(rows.map((d) => [d.date, d.items])));
      setLoaded(true);
    }).catch(() => undefined);
  }, [start, days, enabled]);
  useEffect(load, [load, state?.revision, meetingEvt.n]);
  // events from synced calendars change without the state changing
  useEffect(() => {
    const t = window.setInterval(load, 120_000);
    return () => window.clearInterval(t);
  }, [load]);
  return { byDay, loaded, reload: load };
}

export type KindName = "task" | "reminder" | "alarm" | "meeting" | "event";
export const KIND_NAME: KindName[] = ["task", "reminder", "alarm", "meeting", "event"];

/** Still open on a day, by kind (alarms ring rather than get done, so they count while they are ahead). */
export function countOpen(items: CalItem[] | undefined): Record<KindName, number> & { important: number } {
  const out = { task: 0, reminder: 0, alarm: 0, meeting: 0, event: 0, important: 0 };
  for (const i of items ?? []) {
    if (i.done) continue;
    out[KIND_NAME[i.kind] ?? "task"] += 1;
    if (i.kind === 0 && (i.priority ?? 0) > 0) out.important += 1;
  }
  return out;
}
