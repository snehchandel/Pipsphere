import { ChevronDown, ChevronRight, X } from "lucide-react";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { HTMLAttributes, ReactNode } from "react";
import { createPortal } from "react-dom";
import { dismissToast, useToasts } from "../../lib/toast";
import type { Toast } from "../../lib/toast";
import { cn } from "../../lib/utils";

/* The shell's shared parts (DESIGN v3 §5): the top bar every view fills, panels with a one-line header, and the
   toast region in the bottom-right corner. */

/** Where a view's TopBar lands: the shell renders the bar, the view portals its contents into it. */
export const TopBarSlot = createContext<{ left: HTMLElement | null; right: HTMLElement | null }>({ left: null, right: null });

/** The view's one bar (36-40 px): title + a muted count or date, tabs, then search, filters, ghost actions and the
 *  single primary button on the right. The shell adds Ask PIP and the side-panel toggle after them. */
export function TopBar({ title, meta, tip, tabs, children, primary }: {
  title: ReactNode; meta?: ReactNode; tip?: string; tabs?: ReactNode; children?: ReactNode; primary?: ReactNode;
}) {
  const slot = useContext(TopBarSlot);
  useEffect(() => {
    const t = typeof title === "string" ? title : "";
    if (t) document.title = `${t} · Pipsphere`;
  }, [title]);
  return (
    <>
      {slot.left && createPortal(
        <div className="flex h-full min-w-0 items-center gap-4">
          <h1 className="page-title flex shrink-0 items-baseline gap-2 whitespace-nowrap" title={tip}>
            {title}{meta !== undefined && <span className="tabular text-xs font-medium text-muted">{meta}</span>}</h1>
          {tabs && <div className="flex h-full min-w-0 items-stretch overflow-x-auto">{tabs}</div>}
        </div>, slot.left)}
      {slot.right && createPortal(
        <div className="flex items-center gap-1.5">{children}{primary}</div>, slot.right)}
      {!slot.left && <h1 className="sr-only">{title}</h1>}
    </>
  );
}

/** A panel: the one surface level on the page (12 px corners, 12 px padding, or 8 px when it holds only a list). */
export function Panel({ className, list, ...p }: HTMLAttributes<HTMLElement> & { list?: boolean }) {
  return <section className={cn("flex min-w-0 flex-col rounded-panel bg-surface shadow-card", list ? "p-2" : "p-3", className)} {...p} />;
}

/** A panel's single-line header (28-32 px): chevron + uppercase title + muted count on the left, ghost actions right.
 *  With `open`/`onToggle` the title folds the panel. */
export function PanelHeader({ title, count, actions, open, onToggle, id, className, note }: {
  title: ReactNode; count?: number | string; actions?: ReactNode; open?: boolean; onToggle?: () => void; id?: string;
  className?: string; note?: ReactNode;
}) {
  const head = <>
    {onToggle && (open ? <ChevronDown size={15} aria-hidden /> : <ChevronRight size={15} aria-hidden />)}
    <span id={id} className="panel-title">{title}</span>
    {count !== undefined && <span className="tabular font-mono text-xs text-muted">{count}</span>}
  </>;
  return (
    <div className={cn("flex h-8 min-w-0 shrink-0 items-center gap-2 px-1", className)}>
      {onToggle
        ? <button type="button" onClick={onToggle} aria-expanded={open} className="flex cursor-pointer items-center gap-1.5 text-muted hover:text-ink">{head}</button>
        : <div className="flex items-center gap-1.5 text-muted">{head}</div>}
      {note && <span className="min-w-0 truncate text-xs text-muted">{note}</span>}
      {actions && <div className="ml-auto flex shrink-0 items-center gap-0.5">{actions}</div>}
    </div>
  );
}

function ToastCard({ t }: { t: Toast }) {
  const [hold, setHold] = useState(false);
  const left = useRef(t.ms);
  const since = useRef(0);
  useEffect(() => {
    if (hold) { left.current -= Date.now() - since.current; return; }
    since.current = Date.now();
    const id = window.setTimeout(() => dismissToast(t.id), Math.max(800, left.current));
    return () => window.clearTimeout(id);
  }, [hold, t.id]);
  return (
    <div role={t.tone === "danger" ? "alert" : "status"} onMouseEnter={() => setHold(true)} onMouseLeave={() => setHold(false)}
      onFocus={() => setHold(true)} onBlur={() => setHold(false)}
      className="pointer-events-auto flex min-h-10 max-w-[360px] items-center gap-3 rounded-row bg-ink py-2 pl-3 pr-1.5 text-sm text-paper shadow-raised">
      <span className={cn("min-w-0 flex-1 truncate", t.tone === "danger" && "font-semibold")} title={t.text}>{t.text}</span>
      {t.action && <button type="button" onClick={() => { t.action?.run(); dismissToast(t.id); }}
        className="h-7 shrink-0 cursor-pointer rounded-control px-2 text-sm font-semibold underline-offset-2 hover:underline">{t.action.label}</button>}
      <button type="button" aria-label="Close" onClick={() => dismissToast(t.id)}
        className="grid h-7 w-7 shrink-0 cursor-pointer place-items-center rounded-control opacity-70 hover:opacity-100"><X size={16} aria-hidden /></button>
    </div>
  );
}

/** The bottom-right corner (16 px margin): the cards the shell stacks there (alarm, recording), toasts below them - one
    column, so a toast never covers a card. */
export function ToastRegion({ children, className }: { children?: ReactNode; className?: string }) {
  const toasts = useToasts();
  return (
    <div className={cn("pointer-events-none fixed bottom-4 z-[60] flex w-[min(440px,calc(100vw-2rem))] flex-col items-end gap-2", className)}>
      {children}
      <div aria-live="polite" className="flex w-full flex-col items-end gap-2 empty:hidden">
        {toasts.map((t) => <ToastCard key={t.id} t={t} />)}
      </div>
    </div>
  );
}
