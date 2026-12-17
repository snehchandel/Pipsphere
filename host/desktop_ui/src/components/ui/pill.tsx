import { AlarmClock, Bell, CalendarDays, Crosshair, Flag, Repeat, SquareCheck, Tag, Users, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { meetingLink, useMeetingSources } from "../../lib/meetingSources";
import { cn } from "../../lib/utils";

/* Kind pills (docs/BRAND.md §5, ADR-052): every item says what it is with a round, coloured pill and an icon, in the
   same colour everywhere (Today, Upcoming, Calendar, Tasks). The kind colours are the pastel tints; "important" is
   the one signal red; meetings, repeats and plain tags are neutral. */

export type PillKind = "task" | "reminder" | "alarm" | "event" | "meeting" | "repeat" | "important" | "focus" | "neutral";

const STYLE: Record<PillKind, { cls: string; icon: LucideIcon; label: string }> = {
  task: { cls: "bg-tint-task text-tint-task-ink [--pill-dot:var(--color-kind-task)]", icon: SquareCheck, label: "Task" },
  reminder: { cls: "bg-tint-reminder text-tint-reminder-ink [--pill-dot:var(--color-kind-reminder)]", icon: Bell, label: "Reminder" },
  alarm: { cls: "bg-tint-alarm text-tint-alarm-ink [--pill-dot:var(--color-kind-alarm)]", icon: AlarmClock, label: "Alarm" },
  event: { cls: "bg-tint-event text-tint-event-ink [--pill-dot:var(--color-kind-event)]", icon: CalendarDays, label: "Event" },
  meeting: { cls: "bg-kind-meeting-soft text-kind-meeting-ink [--pill-dot:var(--color-kind-meeting)]", icon: Users, label: "Meeting" },
  repeat: { cls: "bg-paper-2 text-ink-2", icon: Repeat, label: "Repeats" },
  important: { cls: "bg-today-soft text-today", icon: Flag, label: "Important" },
  focus: { cls: "bg-accent-soft text-ink", icon: Crosshair, label: "In focus" },
  neutral: { cls: "bg-paper-2 text-ink-2", icon: Tag, label: "" },
};

/** The calendar API's item kinds (0 task, 1 reminder, 2 alarm, 3 meeting action item, 4 outside event). */
export const PILL_OF_KIND: PillKind[] = ["task", "reminder", "alarm", "meeting", "event"];

/** `to`: the pill is a link to that item's own tab (a meeting's pill opens the meeting, a task's pill the task...).
 *  It lifts and underlines on hover so it reads as clickable, and never starts a drag or opens the row's editor. */
const KIND_ICON_CLS: Partial<Record<PillKind, string>> = {
  task: "text-kind-task", reminder: "text-kind-reminder", alarm: "text-kind-alarm", event: "text-kind-event",
  meeting: "text-kind-meeting", important: "text-today",
};

/** What an item is, as its colour-coded icon alone (ADR-071, owner: lists show no kind pill and no kind word). The
 *  word stays for screen readers and in the tooltip. */
export function KindIcon({ kind, size = 18, className, label }: { kind: PillKind; size?: number; className?: string; label?: string }) {
  const s = STYLE[kind];
  const Icon = s.icon;
  const word = label ?? s.label;
  return <Icon size={size} role="img" aria-label={word || undefined} strokeWidth={2.2}
    className={cn("shrink-0", KIND_ICON_CLS[kind] ?? "text-muted", className)}><title>{word}</title></Icon>;
}

/** Where an item came from, when that is a meeting: a pill naming the meeting that opens it (ADR-071, a standing
 *  rule: every item from a meeting carries one, on every tab, and it is always clickable). `id` = the item's id;
 *  `meeting` = a meeting already known (an undecided action item). Renders nothing for other items. */
export function MeetingPill({ id, meeting, className, titleFromId }: {
  id?: string; meeting?: { id: string; title: string } | null; className?: string; titleFromId?: boolean;
}) {
  const map = useMeetingSources();
  let m = meeting ?? (id && map[id] ? { id: map[id].meeting_id, title: map[id].title } : null);
  if (m && titleFromId && !m.title) m = { id: m.id, title: Object.values(map).find((x) => x.meeting_id === m!.id)?.title ?? "Meeting" };
  if (!m) return null;
  return <Pill kind="meeting" to={meetingLink(m.id)} title={`From the meeting "${m.title}": open it`} className={cn("max-w-[14rem]", className)}>{m.title}</Pill>;
}

export function Pill({ kind, children, title, className, icon = true, to }: {
  kind: PillKind; children?: ReactNode; title?: string; className?: string; icon?: boolean; to?: string;
}) {
  const s = STYLE[kind];
  const Icon = s.icon;
  const cls = cn("inline-flex h-6 min-w-0 max-w-full items-center gap-1.5 rounded-full px-2.5 text-xs font-semibold",
    s.cls, to && "cursor-pointer ring-current/30 transition-[box-shadow,transform] hover:ring-1 hover:-translate-y-px focus-visible:ring-1", className);
  const body = <>{icon && <Icon size={14} aria-hidden className="shrink-0 text-[var(--pill-dot,currentColor)]" strokeWidth={2.3} />}<span className="truncate">{children ?? s.label}</span></>;
  if (!to) return <span title={title} className={cls}>{body}</span>;
  return (
    <Link to={to} title={title ?? `Open ${s.label ? s.label.toLowerCase() : "it"}`} className={cls} draggable={false}
      onClick={(e) => e.stopPropagation()} onPointerDown={(e) => e.stopPropagation()}>{body}</Link>
  );
}
