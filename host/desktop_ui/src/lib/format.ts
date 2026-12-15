/* One time and date formatter for the whole app (DESIGN v3 §6, I3). It follows the system's regional setting: the
   12- or 24-hour clock comes from the locale, a 12-hour time has no leading zero ("5:30 p.m."), a 24-hour one keeps
   it ("09:30"), ranges use an en dash. Every view formats through here so one build never shows two shapes. */

const timeFmt = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const h12 = timeFmt.resolvedOptions().hourCycle === "h12" || timeFmt.resolvedOptions().hourCycle === "h11";

/** True when the user's clock is 12-hour. */
export const is12h = (): boolean => h12;

function asDate(v: Date | string | number): Date | null {
  if (v instanceof Date) return Number.isNaN(v.getTime()) ? null : v;
  if (typeof v === "number") return new Date(v);
  const m = /^(\d{1,2}):(\d{2})(?::\d{2})?$/.exec(v.trim());
  if (m) return new Date(2000, 0, 1, Number(m[1]), Number(m[2]));
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** "17:00", a Date, an ISO string or epoch ms -> "5:00 p.m." or "17:00". "" when there is no time. */
export function formatTime(v: Date | string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "";
  const d = asDate(v);
  if (!d) return "";
  const s = timeFmt.format(d);
  // 24-hour locales pad to "09:30"; 12-hour ones never pad
  return h12 ? s : s.replace(/^(\d):/, "0$1:");
}

/** "9:00 a.m. – 10:30 a.m." */
export function formatTimeRange(a: Date | string | number, b: Date | string | number): string {
  return `${formatTime(a)} – ${formatTime(b)}`;
}

/** Minutes after midnight -> the user's clock. */
export function formatMinutes(min: number): string {
  const m = ((Math.round(min) % 1440) + 1440) % 1440;
  return formatTime(new Date(2000, 0, 1, Math.floor(m / 60), m % 60));
}

function asDay(v: Date | string): Date | null {
  if (v instanceof Date) return v;
  const d = new Date(/^\d{4}-\d{2}-\d{2}$/.test(v) ? `${v}T00:00` : v);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** "Tue, Dec 15" (style "short"), "Tuesday, December 15" ("long"), "Dec 15" ("day"). */
export function formatDate(v: Date | string | null | undefined, style: "short" | "long" | "day" = "short"): string {
  if (!v) return "";
  const d = asDay(v);
  if (!d) return "";
  if (style === "long") return d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
  if (style === "day") return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

/** A seconds count as a running clock: "3:07" or "1:02:07". */
export function formatDuration(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const mm = String(Math.floor(s / 60) % 60).padStart(h ? 2 : 1, "0");
  return `${h ? `${h}:` : ""}${mm}:${String(s % 60).padStart(2, "0")}`;
}
