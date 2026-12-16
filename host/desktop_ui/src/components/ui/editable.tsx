import { Pencil } from "lucide-react";
import { useState } from "react";
import { cn } from "../../lib/utils";

/** Text you can rename in place: click it (or the pencil), type, Enter or leaving the field saves, Escape cancels.
 *  An empty name is never saved. */
export function EditableText({ value, onSave, label, className, inputClassName, maxLength = 120 }: {
  value: string; onSave: (v: string) => void; label: string; className?: string; inputClassName?: string;
  maxLength?: number;
}) {
  const [editing, setEditing] = useState(false);
  const finish = (v: string | null) => {
    setEditing(false);
    const t = v?.trim();
    if (t && t !== value) onSave(t);
  };
  if (editing) {
    return (
      <input autoFocus defaultValue={value} maxLength={maxLength} aria-label={label}
        className={cn("min-w-0 flex-1 rounded-row border border-line-strong bg-surface px-2 py-0.5 text-ink", inputClassName)}
        onFocus={(e) => e.currentTarget.select()}
        onKeyDown={(e) => {
          if (e.key === "Enter") finish(e.currentTarget.value);
          if (e.key === "Escape") finish(null);
        }}
        onBlur={(e) => finish(e.currentTarget.value)} />
    );
  }
  return (
    <button type="button" onClick={() => setEditing(true)} title={`${label}: click to rename`} aria-label={`${label}: ${value}. Rename`}
      className={cn("group/edit inline-flex min-w-0 items-start gap-1.5 rounded-control text-left hover:bg-paper-2", className)}>
      <span className="min-w-0 [overflow-wrap:anywhere]">{value}</span>
      <Pencil size={15} className="mt-1 shrink-0 text-muted opacity-0 transition-opacity group-hover/edit:opacity-100 group-focus-visible/edit:opacity-100" aria-hidden />
    </button>
  );
}
