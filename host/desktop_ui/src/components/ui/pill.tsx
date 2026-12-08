import { AlarmClock, Bell, CalendarDays, Crosshair, Flag, Repeat, SquareCheck, Tag, Users, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "../../lib/utils";

/* Kind pills (docs/BRAND.md §5, ADR-052): every item says what it is with a round, coloured pill and an icon, in the
   same colour everywhere (Today, Upcoming, Calendar, Tasks). The kind colours are the pastel tints; "important" is
   the one signal red; meetings, repeats and plain tags are neutral. */

export type PillKind = "task" | "reminder" | "alarm" | "event" | "meeting" | "repeat" | "important" | "focus" | "neutral";

const STYLE: Record<PillKind, { cls: string; icon: LucideIcon; label: string }> = {
  task: { cls: "bg-tint-task text-tint-task-ink", icon: SquareCheck, label: "Task" },
  reminder: { cls: "bg-tint-reminder text-tint-reminder-ink", icon: Bell, label: "Reminder" },
  alarm: { cls: "bg-tint-alarm text-tint-alarm-ink", icon: AlarmClock, label: "Alarm" },
  event: { cls: "bg-tint-event text-tint-event-ink", icon: CalendarDays, label: "Event" },
  meeting: { cls: "bg-paper-2 text-ink-2", icon: Users, label: "Meeting" },
  repeat: { cls: "bg-paper-2 text-ink-2", icon: Repeat, label: "Repeats" },
  important: { cls: "bg-today-soft text-today", icon: Flag, label: "Important" },
  focus: { cls: "bg-ink text-paper", icon: Crosshair, label: "In focus" },
  neutral: { cls: "bg-paper-2 text-ink-2", icon: Tag, label: "" },
};

/** The calendar API's item kinds (0 task, 1 reminder, 2 alarm, 3 meeting action item, 4 outside event). */
export const PILL_OF_KIND: PillKind[] = ["task", "reminder", "alarm", "meeting", "event"];

export function Pill({ kind, children, title, className, icon = true }: {
  kind: PillKind; children?: ReactNode; title?: string; className?: string; icon?: boolean;
}) {
  const s = STYLE[kind];
  const Icon = s.icon;
  return (
    <span title={title} className={cn("inline-flex min-w-0 max-w-full items-center gap-1 rounded-full px-2 py-px text-[12px] font-semibold leading-5",
      s.cls, className)}>
      {icon && <Icon size={12} aria-hidden className="shrink-0" />}
      <span className="truncate">{children ?? s.label}</span>
    </span>
  );
}
