import * as D from "@radix-ui/react-dialog";
import { Check, X } from "lucide-react";
import type { ReactNode } from "react";
import { useState } from "react";
import { cn } from "../../lib/utils";
import { Button } from "./button";

/* A setup wizard: one short step at a time, numbered, with Back / Next. Each step says why in one line, then asks
   for one thing. `next` may run work (return false to stay on the step, e.g. when it failed). */

export interface WizardStep {
  title: string;
  why?: string;
  body: ReactNode;
  next?: () => Promise<boolean | void> | boolean | void;
  nextLabel?: string;
  canNext?: boolean;
  hideBack?: boolean;
}

export function Wizard({ open, onOpenChange, title, steps, step, onStep, onFinish }: {
  open: boolean; onOpenChange: (o: boolean) => void; title: string; steps: WizardStep[]; step: number;
  onStep: (i: number) => void; onFinish?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const i = Math.min(step, steps.length - 1);
  const s = steps[i];
  const last = i === steps.length - 1;
  const go = async () => {
    if (s.next) {
      setBusy(true);
      const ok = await s.next();
      setBusy(false);
      if (ok === false) return;
    }
    if (last) {
      onOpenChange(false);
      onFinish?.();
    } else {
      onStep(i + 1);
    }
  };
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-40 bg-ink/25 backdrop-blur-[2px]" />
        <D.Content className="fixed left-1/2 top-1/2 z-50 flex max-h-[92vh] w-[min(94vw,600px)] -translate-x-1/2 -translate-y-1/2 flex-col
          rounded-3xl bg-surface p-6 shadow-2xl focus:outline-none">
          <div className="mb-3 flex items-start justify-between gap-4">
            <div>
              <p className="text-xs font-semibold text-muted">{title}</p>
              <D.Title className="text-xl font-extrabold">{s.title}</D.Title>
              {s.why ? <D.Description className="mt-1 text-sm text-muted">{s.why}</D.Description>
                : <D.Description className="sr-only">{s.title}</D.Description>}
            </div>
            <D.Close aria-label="Close" className="rounded-full p-1.5 text-muted hover:bg-paper-2"><X size={20} /></D.Close>
          </div>
          <ol aria-label="Steps" className="mb-4 flex gap-1.5">
            {steps.map((st, k) => (
              <li key={k} title={st.title} aria-current={k === i ? "step" : undefined}
                className={cn("flex h-6 min-w-6 items-center justify-center rounded-full px-1.5 text-xs font-bold",
                  k < i ? "bg-ok text-paper" : k === i ? "bg-accent text-on-accent" : "bg-paper-2 text-muted")}>
                {k < i ? <Check size={14} aria-hidden /> : k + 1}</li>))}
          </ol>
          <div className="min-h-40 flex-1 overflow-y-auto pr-1 text-sm">{s.body}</div>
          <div className="mt-5 flex items-center gap-2">
            {i > 0 && !s.hideBack && <Button variant="ghost" onClick={() => onStep(i - 1)}>Back</Button>}
            <Button variant="primary" size="lg" className="ml-auto" disabled={busy || s.canNext === false} onClick={() => void go()}>
              {busy ? "One moment…" : s.nextLabel ?? (last ? "Done" : "Next")}</Button>
          </div>
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}

/** Numbered how-to list used inside wizard steps. */
export function Steps({ items }: { items: ReactNode[] }) {
  return (
    <ol className="space-y-2">
      {items.map((it, k) => (
        <li key={k} className="flex gap-3"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-paper-2 text-xs font-bold">
          {k + 1}</span><span className="pt-0.5">{it}</span></li>))}
    </ol>
  );
}

/** A big choice button (one of several ways to do something). */
export function Choice({ selected, onClick, icon, title, hint, badge }: {
  selected: boolean; onClick: () => void; icon: ReactNode; title: string; hint: string; badge?: string;
}) {
  return (
    <button type="button" role="radio" aria-checked={selected} onClick={onClick}
      className={cn("flex w-full items-start gap-3 rounded-2xl border px-4 py-3 text-left",
        selected ? "border-ink bg-surface" : "border-line bg-surface/50 hover:bg-surface")}>
      <span className="mt-0.5 shrink-0">{icon}</span>
      <span className="flex-1"><span className="flex items-center gap-2 font-semibold">{title}
        {badge && <span className="rounded-full bg-ok-soft px-2 py-0.5 text-xs text-ok">{badge}</span>}</span>
        <span className="text-sm text-muted">{hint}</span></span>
    </button>
  );
}
