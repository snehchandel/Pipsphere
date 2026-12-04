import { Check, X } from "lucide-react";
import { useEffect } from "react";
import { Link } from "react-router-dom";
import type { MadeItem } from "../api/types";
import { todayIso } from "../lib/utils";

/* Right where the button was clicked: what was made from meeting action items, and when it is due - so a click on
   "Reminders" is never silent. Goes away by itself after a while (or with the X). */

const KIND: Record<string, [string, string]> = { task: ["task", "tasks"], reminder: ["reminder", "reminders"], park: ["parked note", "parked notes"] };

function day(d: string): string {
  if (d === todayIso()) return "today";
  if (d === todayIso(1)) return "tomorrow";
  return new Date(`${d}T12:00:00`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
}

export function madeWhen(m: MadeItem): string {
  if (!m.date) return "in Parked tangents";
  return `${day(m.date)}${m.time ? ` at ${m.time}` : ""}`;
}

export function madeSummary(made: MadeItem[]): string {
  const counts = new Map<string, number>();
  for (const m of made) counts.set(m.as, (counts.get(m.as) ?? 0) + 1);
  return [...counts].map(([k, n]) => `${n} ${KIND[k]?.[n > 1 ? 1 : 0] ?? k}`).join(", ") + " made";
}

export function MadeNotice({ made, onClose, link = true }: { made: MadeItem[]; onClose: () => void; link?: boolean }) {
  useEffect(() => {
    const t = window.setTimeout(onClose, 15000);
    return () => window.clearTimeout(t);
  }, [made, onClose]);
  if (!made.length) return null;
  const parkedOnly = made.every((m) => m.as === "park");
  return (
    <div role="status" className="mt-2 rounded-lg bg-ok-soft px-3 py-2 text-sm">
      <div className="flex items-start gap-2">
        <Check size={15} aria-hidden className="mt-0.5 shrink-0 text-ok" />
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-ok">{madeSummary(made)}</p>
          <ul className="mt-0.5 space-y-0.5 text-xs">
            {made.map((m) => (
              <li key={m.id} className="break-words"><span className="text-ink">{m.title}</span>
                <span className="text-muted"> · {madeWhen(m)}</span></li>
            ))}
          </ul>
          {link && <Link to={parkedOnly ? "/" : "/calendar"} className="mt-1 inline-block text-xs font-semibold underline">
            {parkedOnly ? "See them on Today" : "See them on the calendar"}</Link>}
        </div>
        <button aria-label="Close" className="text-muted hover:text-ink" onClick={onClose}><X size={14} aria-hidden /></button>
      </div>
    </div>
  );
}
