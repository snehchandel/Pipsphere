import { ArrowDown, ArrowUp, Check, CircleDot, Circle, Plus, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import type { Task } from "../api/types";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { EditableText } from "./ui/editable";

const mins = "tabular h-7 w-11 rounded-[8px] border bg-transparent px-1 text-right font-mono text-xs text-ink";

/** Ordered micro-steps with keyboard-accessible reordering (Alt+Up / Alt+Down or the arrow buttons). A done step can
 *  be redone: it becomes the current step again with its full time, and the step you were on waits next. Steps are
 *  edited by hand here: rename one (click its name), change its minutes, remove it (a task keeps at least one) or add
 *  one at the end. */
/** compact: a narrow panel (task panel, the Focus side panel): no arrow buttons (Alt+Up / Alt+Down still move a step),
 *  Redo as an icon, Complete / Remove only on hover or focus, so the step names keep the room. */
export function StepList({ task, activeId, compact = false }: { task: Task; activeId: string | null; compact?: boolean }) {
  const { run } = useLive();
  const [draft, setDraft] = useState("");
  const [draftMin, setDraftMin] = useState("10");
  // in a panel that scrolls on its own (data-steps-scroll, the Focus side panel): bring the current step into view
  // when it changes, a third of the way down, without moving the page itself. The panel may only get its final
  // height a moment later (the page still laying out), so it waits for that once; after that it leaves the user's
  // own scrolling alone.
  const activeRef = useRef<HTMLLIElement>(null);
  const placed = useRef(false);  // the first placement jumps (a page still loading cuts a smooth scroll short)
  useEffect(() => {
    const el = activeRef.current;
    const box = el?.closest<HTMLElement>("[data-steps-scroll]");
    if (!el || !box) return;
    const smooth = placed.current && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let done = false;
    const tryScroll = () => {
      if (done || box.scrollHeight <= box.clientHeight) return;
      done = true;
      placed.current = true;
      box.scrollTo({ top: Math.max(0, el.offsetTop - box.clientHeight / 3), behavior: smooth ? "smooth" : "auto" });
    };
    const ro = new ResizeObserver(tryScroll);
    ro.observe(box);
    const frame = requestAnimationFrame(tryScroll);
    const stop = window.setTimeout(() => ro.disconnect(), 2000);
    return () => { ro.disconnect(); cancelAnimationFrame(frame); window.clearTimeout(stop); };
  }, [activeId]);
  const move = (i: number, dir: -1 | 1) => {
    const ids = task.steps.map((s) => s.id);
    const j = i + dir;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    void run(() => api.reorderSteps(task.id, ids));
  };
  const setMinutes = (id: string, was: number, raw: string) => {
    const m = Math.round(Number(raw));
    if (m >= 1 && m <= 480 && m !== was) void run(() => api.stepTime(id, m));
  };
  const addMin = Math.round(Number(draftMin));
  const canAdd = draft.trim().length > 0 && addMin >= 1 && addMin <= 480;
  const add = async () => {
    if (!canAdd) return;
    const r = await run(() => api.addStep(task.id, draft.trim(), addMin));
    if (r !== undefined) setDraft("");
  };
  return (
    <>
      <ol className="space-y-1.5" aria-label={`Steps for ${task.title}`}>
        {task.steps.map((s, i) => {
          const done = s.status === "COMPLETED";
          const active = s.id === activeId;
          return (
            <li key={s.id} tabIndex={0} ref={active ? activeRef : undefined}
              onKeyDown={(e) => {
                if (e.target !== e.currentTarget) return;  // typing a name or minutes, not moving the step
                if (e.altKey && e.key === "ArrowUp") { e.preventDefault(); move(i, -1); }
                if (e.altKey && e.key === "ArrowDown") { e.preventDefault(); move(i, 1); }
              }}
              className={cn("group flex items-center rounded-xl border py-2", compact ? "gap-2 px-2.5" : "gap-3 px-3",
                active ? "border-ok-line bg-ok-soft" : "border-line bg-surface/60")}>
              {done ? <Check size={18} className="shrink-0 text-ok opacity-60" aria-label="Completed" />
                : active ? <CircleDot size={18} className="shrink-0 text-timer" aria-label="Current step" />
                : <Circle size={18} className="shrink-0 text-muted" aria-label="Pending" />}
              <span className={cn("flex min-w-0 flex-1 text-sm", done && "text-done line-through")}>
                <EditableText value={s.title} label="Step name" className={cn("px-1 py-0.5", done && "text-done line-through")}
                  onSave={(v) => void run(() => api.renameStep(s.id, v))} />
              </span>
              {done && (
                <Button size="sm" variant="ghost" className="h-7 text-accent-ink" title="Not quite done? Make it the current step again"
                  aria-label={`Redo ${s.title}`} onClick={() => run(() => api.redoStep(s.id))}>
                  <RotateCcw size={14} aria-hidden />{!compact && "Redo"}</Button>
              )}
              {done ? <span className="tabular font-mono text-xs text-muted opacity-60">{s.duration_min} min</span> : (
                <label className="flex items-center gap-1 text-xs text-muted" title="Minutes for this step">
                  <input key={`${s.id}:${s.duration_min}`} type="number" min={1} max={480} defaultValue={s.duration_min}
                    aria-label={`Minutes for ${s.title}`}
                    className={cn(mins, "border-transparent hover:border-line-strong focus:border-line-strong focus:bg-surface")}
                    onKeyDown={(e) => { if (e.key === "Enter") setMinutes(s.id, s.duration_min, (e.target as HTMLInputElement).value); }}
                    onBlur={(e) => setMinutes(s.id, s.duration_min, e.target.value)} />min
                </label>
              )}
              {/* compact: complete / remove take no room until the row is hovered or focused, so names keep the width */}
              <span className={cn("flex items-center", compact && "hidden group-focus-within:flex group-hover:flex")}>
              {!done && !active && (
                <Button size="sm" variant="ghost" className={cn(compact && "w-7 px-0")} aria-label={`Complete ${s.title}`}
                  onClick={() => run(() => api.completeStep(s.id))}><Check size={14} aria-hidden /></Button>
              )}
              {!compact && <Button size="sm" variant="ghost" aria-label={`Move ${s.title} up`} disabled={i === 0}
                onClick={() => move(i, -1)}><ArrowUp size={14} aria-hidden /></Button>}
              {!compact && <Button size="sm" variant="ghost" aria-label={`Move ${s.title} down`} disabled={i === task.steps.length - 1}
                onClick={() => move(i, 1)}><ArrowDown size={14} aria-hidden /></Button>}
              <Button size="sm" variant="ghost" aria-label={`Remove ${s.title}`} disabled={task.steps.length <= 1}
                title={task.steps.length <= 1 ? "A task keeps at least one step" : "Remove this step"}
                className={cn("text-muted hover:text-danger", compact && "w-7 px-0")}
                onClick={() => run(() => api.removeStep(s.id))}>
                <Trash2 size={14} aria-hidden /></Button>
              </span>
            </li>
          );
        })}
      </ol>
      <form className="mt-2 flex items-center gap-3 rounded-xl border border-dashed border-line-strong px-3 py-1.5"
        onSubmit={(e) => { e.preventDefault(); void add(); }}>
        <Plus size={18} className="shrink-0 text-muted" aria-hidden />
        <input value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={120} placeholder="Add a step"
          aria-label="New step name" className="min-w-0 flex-1 bg-transparent py-1 text-sm text-ink placeholder:text-muted focus:outline-none" />
        <label className="flex items-center gap-1 text-xs text-muted">
          <input type="number" min={1} max={480} value={draftMin} onChange={(e) => setDraftMin(e.target.value)}
            aria-label="Minutes for the new step" className={cn(mins, "border-line-strong bg-surface")} />min
        </label>
        <Button size="sm" type="submit" disabled={!canAdd}>Add step</Button>
      </form>
    </>
  );
}
