import { Plus, Tag as TagIcon, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { Tag } from "../api/types";
import { cn } from "../lib/utils";

/** The one way to add tags anywhere in the app (it began on the Notes page): chips with a remove button, "Add a tag"
 *  opens a box that lists the tags that already exist and contain the typed words, arrow keys + Enter pick, and a
 *  name that does not exist yet is offered as "Create ...". `all` is only a head start; the list is refreshed from
 *  the host whenever the box opens. */
export function TagInput({ value, onChange, all: seed, id, limit }: {
  value: string[]; onChange: (names: string[]) => void; all?: Tag[]; id?: string;
  /** show this many chips and fold the rest behind "+N more" */
  limit?: number;
}) {
  const [expanded, setExpanded] = useState(false);
  const [all, setAll] = useState<Tag[]>(seed ?? []);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [index, setIndex] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  useEffect(() => {
    if (!open) return;
    void api.tags().then((r) => setAll(r.tags)).catch(() => undefined);
    input.current?.focus();
  }, [open]);

  const have = new Set(value.map((t) => t.toLowerCase()));
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = all.filter((t) => !have.has(t.name.toLowerCase()) && words.every((w) => t.name.toLowerCase().includes(w))).slice(0, 8);
  const typed = text.trim().replace(/^#/, "").slice(0, 32);
  const canCreate = typed !== "" && !have.has(typed.toLowerCase()) && !all.some((t) => t.name.toLowerCase() === typed.toLowerCase());
  const options = [...matches.map((t) => ({ key: t.id, name: t.name, create: false })), ...(canCreate ? [{ key: "new", name: typed, create: true }] : [])];
  const add = (name: string) => { onChange([...value, name]); setText(""); setIndex(0); input.current?.focus(); };
  const close = () => { setOpen(false); setText(""); setIndex(0); };

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {(limit && !expanded ? value.slice(0, limit) : value).map((v) => (
        <span key={v} className="inline-flex items-center gap-1 rounded-full bg-paper-2 py-0.5 pl-2.5 pr-1 text-xs font-semibold text-ink-2">
          {v}
          <button type="button" aria-label={`Remove tag ${v}`} onClick={() => onChange(value.filter((n) => n !== v))}
            className="flex h-5 w-5 items-center justify-center rounded-full text-muted hover:bg-line hover:text-ink"><X size={12} aria-hidden /></button>
        </span>))}
      {limit !== undefined && value.length > limit && (
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded((e) => !e)}
          title={expanded ? undefined : value.slice(limit).join(", ")}
          className="inline-flex h-6 cursor-pointer items-center rounded-full px-2 text-xs font-semibold text-muted hover:bg-paper-2 hover:text-ink">
          {expanded ? "Show fewer" : `+${value.length - limit} more`}</button>)}
      {open ? (
        <span className="relative">
          <input ref={input} id={id} aria-label="Add a tag" role="combobox" aria-expanded={options.length > 0} aria-controls={listId} value={text}
            placeholder="Type a tag" autoComplete="off"
            onChange={(e) => { setText(e.target.value.replace(/,/g, "")); setIndex(0); }}
            onBlur={close}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                if (options.length) setIndex((index + (e.key === "ArrowDown" ? 1 : -1) + options.length) % options.length);
              } else if (e.key === "Enter" || e.key === ",") {
                e.preventDefault();
                const pick = options[Math.min(index, options.length - 1)];
                if (pick) add(pick.name);
              } else if (e.key === "Escape") { e.stopPropagation(); close(); }
            }}
            className="h-8 w-44 rounded-[10px] border border-line-strong bg-surface px-2.5 text-xs text-ink outline-none focus:border-ink-2" />
          {options.length > 0 && (
            <ul id={listId} role="listbox" aria-label="Tags"
              className="absolute left-0 top-9 z-30 max-h-60 w-56 overflow-y-auto rounded-[12px] bg-surface p-1 shadow-[var(--shadow-pop,0_8px_28px_rgba(0,0,0,0.16))]"
              onMouseDown={(e) => e.preventDefault()}>
              {options.map((o, k) => (
                <li key={o.key} role="option" aria-selected={k === index}>
                  <button type="button" onClick={() => add(o.name)} onMouseEnter={() => setIndex(k)}
                    className={cn("flex w-full items-center gap-2 rounded-[8px] px-2 py-1.5 text-left text-xs text-ink", k === index && "bg-paper-2")}>
                    {o.create ? <Plus size={13} aria-hidden className="text-muted" /> : <TagIcon size={13} aria-hidden className="text-muted" />}
                    <span className="truncate">{o.create ? `Create “${o.name}”` : o.name}</span></button></li>))}
            </ul>)}
        </span>
      ) : (
        <button type="button" id={id} onClick={() => setOpen(true)}
          className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-[10px] border border-dashed border-line-strong px-2.5 text-xs text-muted hover:bg-paper-2 hover:text-ink">
          <TagIcon size={13} aria-hidden />Add a tag</button>)}
    </div>
  );
}
