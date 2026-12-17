import { ArrowRight, Check, Coffee, Crosshair, Pause, Play, RotateCcw, SkipForward, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { fmtMs, useLive, usePip } from "../api/live";
import { cn, scheduledLabel, todayIso } from "../lib/utils";
import { breakDown, focusItem, useDropZone } from "./SidePanels";
import { Button } from "./ui/button";
import { Dial, StepBars } from "./ui/primitives";

/* Today's focus strip (DESIGN v3 §8 Today): idle, one 40 px line (the primary "Start focus" is in the top bar);
   running, a compact card of about 72 px with the step, its bars, a small live timer (G2) and ghost actions, lit as
   the view's one active item (G5). The Focus page owns the step list and the tools. */

export function NowFocusing() {
  const { state, run } = useLive();
  const pip = usePip();
  const drop = useDropZone((d) => (d.kind === "task" || d.kind === "reminder") && d.from === todayIso(),
    (d) => { void focusItem(run, d); });
  const task = state?.active_task;
  const openFocus = (
    <Button asChild size="sm" variant="ghost">
      <Link to="/focus">Open Focus <ArrowRight size={16} aria-hidden /></Link>
    </Button>
  );
  // with a task in focus, Open Focus is the widget's lit key (ADR-071): the one thing to press here
  const openFocusKey = (
    <Link to="/focus" className="key-primary inline-flex h-10 shrink-0 items-center gap-2 rounded-control px-4 text-[15px] font-semibold active:scale-[0.97]">
      Open Focus <ArrowRight size={18} aria-hidden strokeWidth={2.4} /></Link>
  );

  if (!state || !task) {
    return (
      <section aria-label="Now focusing" {...drop.props}
        className={cn("flex h-12 items-center gap-3 rounded-row border border-dashed border-line-strong px-4 text-sm",
          drop.over && "border-solid border-accent bg-accent-soft")}>
        <Crosshair size={18} aria-hidden className="shrink-0 text-muted" />
        <p className="min-w-0 flex-1 truncate text-muted"><span className="font-medium text-ink">Nothing in focus.</span> Drag a task here
          or press Start focus{pip.known ? ", or hold KEY on PIP" : ""}.</p>
        <span className="sr-only" aria-label="No timer running" />
        {openFocus}
      </section>
    );
  }

  const t = state.timer;
  const step = task.steps.find((s) => s.id === state.active_step_id);
  const idx = task.steps.findIndex((s) => s.id === step?.id);
  const running = t.state === "RUNNING";
  const done = state.ui_state === "STEP_DONE";
  const onBreak = state.ui_state === "BREAK";
  const n = task.steps.length;
  const label = onBreak ? "On a break" : done ? "Step done" : step ? (n === 1 ? "In focus" : `Step ${idx + 1} of ${n}`) : "All steps done";
  const line = done ? (step ? `Up next: ${step.title}` : `Done: ${state.done_title}`)
    : onBreak ? "Stretch or grab some water." : step?.title ?? "All steps complete.";
  const time = onBreak ? state.break_remaining_ms : t.remaining_ms;
  const showRing = (step || onBreak) && !done;
  const when = scheduledLabel(task.target_date, task.start_hhmm);
  const doneCount = task.steps.filter((s) => s.status === "COMPLETED").length;
  const live = running || onBreak;

  return (
    <section aria-label="Now focusing" {...drop.props}
      className={cn("rounded-panel bg-surface px-4 py-4", live ? "lit" : "border border-line", drop.over && "ring-1 ring-accent")}>
      <div className="flex flex-wrap items-center gap-5">
        {showRing ? (
          <Dial size={112} remainingMs={time} totalMs={onBreak ? Math.max(time, 5 * 60_000) : t.total_ms}
            running={live} label={fmtMs(time)} tone={onBreak ? "ok" : live ? "timer" : "idle"}
            hubClass="fill-surface" caption={onBreak ? "break" : running ? "left" : "paused"} />
        ) : (
          <span className="tabular grid h-28 w-28 shrink-0 place-items-center rounded-full bg-ok-soft font-mono text-2xl font-bold text-ok" title="Steps done">{doneCount}/{n}</span>
        )}
        <div className="min-w-0 flex-1">
          <p className="flex min-w-0 items-center gap-2 text-sm text-muted">
            <span className="shrink-0">{label}</span>
            {task.title.trim().toLowerCase() !== line.trim().toLowerCase() && <span className="truncate" title={task.title}>· {task.title}</span>}
            {when && <span className="tabular hidden shrink-0 md:inline" title="When this task is scheduled">· {when}</span>}</p>
          <p className="mt-1 line-clamp-2 text-2xl font-bold leading-tight tracking-tight text-ink" title={line}>{line}</p>
          {step && n > 1 && <div className="mt-3 max-w-md"><StepBars total={n} current={idx} /></div>}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {done ? (
            <>
              {step && <Button variant="secondary" onClick={() => run(() => api.timer("next"))}>
                <SkipForward size={16} aria-hidden /> Start next step</Button>}
              <Button variant="ghost" onClick={() => run(() => api.timer("break"))}><Coffee size={16} aria-hidden /> Break</Button>
            </>
          ) : onBreak ? (
            <Button variant="secondary" onClick={() => run(() => api.timer("end-break"))}>I'm back</Button>
          ) : step ? (
            running ? (
              <>
                <Button variant="ghost" aria-label="Mark step done" onClick={() => run(() => api.completeStep(step.id))}>
                  <Check size={16} aria-hidden /> Done</Button>
                <Button variant="ghost" aria-keyshortcuts="Space" onClick={() => run(() => api.timer("pause"))}>
                  <Pause size={16} aria-hidden /> Pause</Button>
              </>
            ) : (
              <>
                {t.started && <Button variant="ghost" aria-keyshortcuts="Space" onClick={() => run(() => api.timer("start"))}>
                  <Play size={16} aria-hidden /> Resume</Button>}
                {t.started && <Button variant="ghost" title="Start this step's time again from the top"
                  onClick={() => run(() => api.timer("reset"))}><RotateCcw size={16} aria-hidden /> Restart</Button>}
                <Button variant="ghost" aria-label="Mark step done" onClick={() => run(() => api.completeStep(step.id))}>
                  <Check size={16} aria-hidden /> Done</Button>
                <Button variant="ghost" title="Break this task into small steps with AI"
                  onClick={() => void breakDown(run, task.id, task.title)}><Sparkles size={16} aria-hidden /> Steps</Button>
              </>
            )
          ) : null}
          {openFocusKey}
        </div>
      </div>
    </section>
  );
}
