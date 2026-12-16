import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";
import { cn } from "../../lib/utils";
import { Button } from "./button";

/* A small dropdown menu: a button that opens a list of actions (closes on pick, Escape or a click outside). */

export interface MenuItem { label: ReactNode; onSelect?: () => void; href?: string; download?: boolean; disabled?: boolean; hint?: string }

export function Menu({ label, items, className, align = "left" }: {
  label: ReactNode; items: MenuItem[]; className?: string; align?: "left" | "right";
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", off);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div ref={box} className={cn("relative", className)}>
      <Button size="sm" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {label} <ChevronDown size={15} aria-hidden /></Button>
      {open && (
        <div role="menu" className={cn("absolute z-30 mt-1 min-w-48 rounded-xl bg-surface p-1 shadow-raised",
          align === "right" ? "right-0" : "left-0")}>
          {items.map((it, i) => {
            const cls = "flex w-full flex-col items-start rounded-xl px-3 py-2 text-left text-sm hover:bg-paper-2 disabled:opacity-40";
            const body = <><span className="font-semibold">{it.label}</span>{it.hint && <span className="text-xs text-muted">{it.hint}</span>}</>;
            return it.href ? (
              <a key={i} role="menuitem" href={it.href} download={it.download} className={cls} onClick={() => setOpen(false)}>{body}</a>
            ) : (
              <button key={i} role="menuitem" type="button" disabled={it.disabled} className={cls}
                onClick={() => { setOpen(false); it.onSelect?.(); }}>{body}</button>
            );
          })}
        </div>
      )}
    </div>
  );
}
