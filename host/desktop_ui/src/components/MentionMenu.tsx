import { CalendarDays, Layers, User } from "lucide-react";
import { useEffect, useId, useState, type KeyboardEvent, type RefObject } from "react";
import { api } from "../api/client";
import type { MentionList } from "../api/types";
import { filterMentions, mentionAt, mentionItems, type MentionItem, type MentionKind } from "../lib/mentions";
import { cn } from "../lib/utils";

/* The list "@" opens in an Ask box (ADR-067): people, meeting series and single meetings, narrowed by what follows
   the "@". Arrow keys move, Enter or Tab picks, Escape closes; a click picks too. The pick is written into the
   question as text, so the box stays a plain text field. */

type Field = HTMLTextAreaElement | HTMLInputElement;

const ICON: Record<MentionKind, typeof User> = { person: User, series: Layers, meeting: CalendarDays };
const GROUP: Record<MentionKind, string> = { person: "People", series: "Series", meeting: "Meetings" };

let cached: { at: number; folder: string; list: Promise<MentionList> } | null = null;
function loadMentions(folder: string): Promise<MentionList> {
  // one fetch per half minute across both boxes; a new meeting shows up the next time the list opens
  if (!cached || cached.folder !== folder || Date.now() - cached.at > 30_000) {
    const list = api.meetingMentions(folder).catch(() => ({ people: [], meetings: [], series: [] }));
    cached = { at: Date.now(), folder, list };
  }
  return cached.list;
}

export function useMentionMenu<T extends Field>({ value, setValue, field, placement = "above", folder = "" }: {
  value: string; setValue: (v: string) => void; field: RefObject<T | null>; placement?: "above" | "below";
  folder?: string;  // only the people and meetings of this folder
}) {
  const [items, setItems] = useState<MentionItem[]>([]);
  const [caret, setCaret] = useState(0);
  const [index, setIndex] = useState(0);
  const [closedAt, setClosedAt] = useState(-1);  // this "@" was picked or Escaped: shut until another "@" is typed
  const id = useId();

  const at = mentionAt(value, Math.min(caret, value.length));
  const active = at !== null && at.start !== closedAt;
  useEffect(() => {
    if (!active) return;
    let alive = true;
    void loadMentions(folder).then((l) => { if (alive) setItems(mentionItems(l)); });
    return () => { alive = false; };
  }, [active, folder]);
  const query = active && at ? at.query : null;
  const shown = query === null ? [] : filterMentions(items, query);
  // a typed space with nothing matching means the "@" was just text
  const open = shown.length > 0;
  const sel = Math.min(index, Math.max(0, shown.length - 1));

  const track = () => setCaret(field.current?.selectionStart ?? value.length);
  const pick = (it: MentionItem) => {
    if (!at) return;
    const end = Math.min(caret, value.length);
    const next = value.slice(0, at.start) + it.insert + " " + value.slice(end).replace(/^ /, "");
    const pos = at.start + it.insert.length + 1;
    setValue(next);
    setCaret(pos);
    setClosedAt(at.start);
    setIndex(0);
    requestAnimationFrame(() => { field.current?.focus(); field.current?.setSelectionRange(pos, pos); });
  };

  /** Call first in the field's onKeyDown: true when the menu used the key (the field must not act on it). */
  const onKeyDown = (e: KeyboardEvent<T>): boolean => {
    if (!open) return false;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setIndex((sel + (e.key === "ArrowDown" ? 1 : shown.length - 1)) % shown.length);
      return true;
    }
    if ((e.key === "Enter" && !e.shiftKey) || e.key === "Tab") {
      e.preventDefault();
      pick(shown[sel]);
      return true;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      setClosedAt(at?.start ?? -1);
      return true;
    }
    return false;
  };

  const fieldProps = {
    onSelect: track, onClick: track, onKeyUp: track,
    "aria-autocomplete": "list" as const, "aria-expanded": open, "aria-controls": open ? id : undefined,
    "aria-activedescendant": open ? `${id}-${sel}` : undefined,
  };

  const menu = open ? (
    <div id={id} role="listbox" aria-label="Mention a person or meeting" onMouseDown={(e) => e.preventDefault()}
      className={cn("absolute left-0 z-40 max-h-80 w-[min(26rem,100%)] overflow-y-auto rounded-row bg-surface p-1.5 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]",
        placement === "above" ? "bottom-full mb-1" : "top-full mt-1")}>
      {shown.map((it, k) => {
        const Icon = ICON[it.kind];
        const head = k === 0 || shown[k - 1].kind !== it.kind ? GROUP[it.kind] : null;
        return (
          <div key={it.key}>
            {head && <p className="px-2 pb-0.5 pt-1.5 text-xs font-semibold text-muted">{head}</p>}
            <button id={`${id}-${k}`} type="button" role="option" aria-selected={k === sel} tabIndex={-1}
              onClick={() => pick(it)} onMouseEnter={() => setIndex(k)}
              className={cn("flex w-full items-center gap-2 rounded-row px-2 py-1.5 text-left text-sm text-ink", k === sel && "bg-paper-2")}>
              <Icon size={16} aria-hidden className="shrink-0 text-muted" />
              <span className="min-w-0 flex-1 truncate">{it.label}</span>
              <span className="shrink-0 text-xs text-muted">{it.hint}</span>
            </button>
          </div>);
      })}
      <p className="px-2 pb-0.5 pt-1 text-xs text-muted">Enter or Tab to pick · Esc to close</p>
    </div>
  ) : null;

  return { menu, onKeyDown, fieldProps, track };
}
