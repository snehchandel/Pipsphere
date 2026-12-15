import { AtSign, Bell, CalendarDays, ChevronRight, Code2, FilePlus2, Heading1, Heading2, Heading3, Image, Lightbulb, Link2,
  List, ListChecks, ListOrdered, ListTree, Minus, MoreHorizontal, Quote, SquareCheck, Table, Type, type LucideIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { cn } from "../../lib/utils";
import type { Kind } from "./blocks";

/* The notes toolbar (a pill floating at the bottom of the page): one click puts a block where you are - a task, an
   event, a reminder, a page inside this one, a heading, a list, a table, a quote, a picture - and ... opens every
   block and every action a page has. The / menu inside the text does the same from the keyboard. */

export type Insert = Kind | "link" | "mention" | "page" | "image";
export type PageAction = { label: string; icon: LucideIcon; run: () => void; danger?: boolean; hint?: string };

type Tool = { key: Insert; label: string; icon: LucideIcon; hint?: string };
const BLOCKS: Tool[] = [
  { key: "paragraph", label: "Text", icon: Type },
  { key: "h1", label: "Heading 1", icon: Heading1 },
  { key: "h2", label: "Heading 2", icon: Heading2 },
  { key: "h3", label: "Heading 3", icon: Heading3 },
  { key: "bullet", label: "Bullet list", icon: List },
  { key: "numbered", label: "Numbered list", icon: ListOrdered },
  { key: "todo", label: "To-do", icon: ListChecks, hint: "only on this page" },
  { key: "task", label: "Task", icon: SquareCheck, hint: "Today, calendar, PIP" },
  { key: "subtask", label: "Subtask", icon: ListTree, hint: "a step of the task above" },
  { key: "event", label: "Event", icon: CalendarDays, hint: "goes to your phone" },
  { key: "reminder", label: "Reminder", icon: Bell },
  { key: "callout", label: "Callout", icon: Lightbulb },
  { key: "quote", label: "Quote", icon: Quote },
  { key: "table", label: "Table", icon: Table },
  { key: "image", label: "Image", icon: Image },
  { key: "toggle", label: "Toggle", icon: ChevronRight },
  { key: "code", label: "Code", icon: Code2 },
  { key: "divider", label: "Divider", icon: Minus },
];
const INSERTS: Tool[] = [
  { key: "page", label: "Page inside", icon: FilePlus2, hint: "a new page, linked here" },
  { key: "link", label: "Link to a page", icon: Link2, hint: "[[" },
  { key: "mention", label: "Mention a task", icon: AtSign, hint: "@" },
];
const BAR: (Tool | "heading")[] = [
  { key: "task", label: "Task", icon: SquareCheck },
  { key: "event", label: "Event", icon: CalendarDays },
  { key: "reminder", label: "Reminder", icon: Bell },
  { key: "page", label: "Page inside", icon: FilePlus2 },
  "heading",
  { key: "bullet", label: "Bullet list", icon: List },
  { key: "table", label: "Table", icon: Table },
  { key: "quote", label: "Quote", icon: Quote },
  { key: "image", label: "Image", icon: Image },
];

function useClose(open: boolean, close: () => void) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) close(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("pointerdown", off);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", off); document.removeEventListener("keydown", esc); };
  }, [open, close]);
  return box;
}

const pop = "absolute bottom-full z-50 mb-3 rounded-[16px] bg-ink p-2 text-on-accent shadow-raised";
const tile = "grid h-8 w-8 shrink-0 place-items-center rounded-[9px] bg-on-accent/10";

function Row({ t, onPick }: { t: Tool; onPick: (k: Insert) => void }) {
  return (
    <button type="button" role="menuitem" onClick={() => onPick(t.key)}
      className="flex w-full items-center gap-3 rounded-[10px] px-2 py-1.5 text-left hover:bg-on-accent/10 focus-visible:bg-on-accent/10">
      <span className={tile}><t.icon size={16} aria-hidden /></span>
      <span className="min-w-0 flex-1 text-sm font-semibold">{t.label}</span>
      {t.hint && <span className="shrink-0 text-xs opacity-60">{t.hint}</span>}
    </button>
  );
}

export function NotesToolbar({ onInsert, page }: { onInsert: (k: Insert) => void; page: PageAction[] }) {
  const [open, setOpen] = useState<"more" | "heading" | null>(null);
  const close = () => setOpen(null);
  const box = useClose(open !== null, close);
  const pick = (k: Insert) => { setOpen(null); onInsert(k); };
  const btn = "grid h-10 w-10 place-items-center rounded-full text-ink-2 hover:bg-paper-2 hover:text-ink aria-expanded:bg-paper-2 aria-expanded:text-ink";
  return (
    <div ref={box} role="toolbar" aria-label="Add to the page" onMouseDown={(e) => e.preventDefault()}
      className="relative flex items-center gap-0.5 rounded-full border border-line bg-surface/95 p-1.5 shadow-raised backdrop-blur">
      {BAR.map((t) => t === "heading" ? (
        <div key="heading" className="relative">
          <button type="button" aria-label="Heading" title="Heading" aria-haspopup="menu" aria-expanded={open === "heading"}
            onClick={() => setOpen(open === "heading" ? null : "heading")} className={btn}>
            <span aria-hidden className="text-sm font-bold">A<span className="text-lg">A</span></span></button>
          {open === "heading" && (
            <div role="menu" aria-label="Heading" className={cn(pop, "left-1/2 w-52 -translate-x-1/2")}>
              {BLOCKS.slice(0, 4).map((b) => <Row key={b.key} t={b} onPick={pick} />)}
            </div>)}
        </div>
      ) : (
        <button key={t.key} type="button" aria-label={t.label} title={t.label} onClick={() => pick(t.key)} className={btn}>
          <t.icon size={18} aria-hidden /></button>
      ))}
      <span aria-hidden className="mx-0.5 h-6 w-px bg-line" />
      <button type="button" aria-label="Everything you can add" title="More" aria-haspopup="menu" aria-expanded={open === "more"}
        onClick={() => setOpen(open === "more" ? null : "more")} className={btn}><MoreHorizontal size={18} aria-hidden /></button>
      {open === "more" && (
        <div role="menu" aria-label="Everything you can add" className={cn(pop, "right-0 max-h-[min(70vh,560px)] w-80 overflow-y-auto")}>
          <p className="px-2 pb-1 pt-1 text-xs font-semibold opacity-60">Blocks</p>
          {BLOCKS.map((b) => <Row key={b.key} t={b} onPick={pick} />)}
          <p className="px-2 pb-1 pt-3 text-xs font-semibold opacity-60">Link</p>
          {INSERTS.map((b) => <Row key={b.key} t={b} onPick={pick} />)}
          {page.length > 0 && <p className="px-2 pb-1 pt-3 text-xs font-semibold opacity-60">This page</p>}
          {page.map((a) => (
            <button key={a.label} type="button" role="menuitem" onClick={() => { setOpen(null); a.run(); }}
              className={cn("flex w-full items-center gap-3 rounded-[10px] px-2 py-1.5 text-left hover:bg-on-accent/10",
                a.danger && "text-today")}>
              <span className={tile}><a.icon size={16} aria-hidden /></span>
              <span className="min-w-0 flex-1 text-sm font-semibold">{a.label}</span>
              {a.hint && <span className="shrink-0 text-xs opacity-60">{a.hint}</span>}
            </button>))}
          <p className="px-2 pt-3 pb-1 text-xs leading-snug opacity-60">
            In the text: / for blocks, [[ to link a page, @ for a task. Tab makes a subtask, Enter adds the next item.</p>
        </div>)}
    </div>
  );
}
