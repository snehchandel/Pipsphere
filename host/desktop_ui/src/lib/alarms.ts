import type { Alarm } from "../api/types";

const DAYS = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];

/** When an alarm rings next (ms since the epoch), or null: a one-off at its time if still ahead, a weekly one on its
 *  next weekday at its time (today if still ahead). Disabled alarms never ring. */
export function nextRing(a: Alarm, now = new Date()): number | null {
  if (!a.enabled) return null;
  if (a.schedule_kind === "ONCE") {
    const at = a.fire_utc ? new Date(a.fire_utc).getTime() : NaN;
    return Number.isFinite(at) && at >= now.getTime() ? at : null;
  }
  const days = (a.rrule_days ?? "").split(",");
  const [h, m] = a.local_hhmm.split(":").map(Number);
  for (let k = 0; k < 8; k++) {
    const d = new Date(now);
    d.setDate(d.getDate() + k);
    d.setHours(h, m, 0, 0);
    if (days.includes(DAYS[d.getDay()]) && d.getTime() > now.getTime()) return d.getTime();
  }
  return null;
}

/** The alarm that rings first from now, with its time. */
export function firstAlarm(alarms: Alarm[], now = new Date()): { alarm: Alarm; at: number } | null {
  let best: { alarm: Alarm; at: number } | null = null;
  for (const a of alarms) {
    const at = nextRing(a, now);
    if (at !== null && (!best || at < best.at)) best = { alarm: a, at };
  }
  return best;
}
