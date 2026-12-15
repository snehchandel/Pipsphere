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
      <Link to="/focus">Open Focus <ArrowRight size={14} aria-hidden /></Link>
    </Button>
  );

  if (!state || !task) {
    return (
      <section aria-label="Now focusing" {...drop.props}
        className={cn("flex h-10 items-center gap-3 rounded-row border border-dashed border-line-strong px-3 text-sm",
          drop.over && "border-solid border-accent bg-accent-soft")}>
        <Crosshair size={15} aria-hidden className="shrink-0 text-muted" />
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
  const label = onBreak ? "On a break" : done ? "Step done" : step ? `Step ${idx + 1} of ${n}` : "All steps done";
  const line = done ? (step ? `Up next: ${step.title}` : `Done: ${state.done_title}`)
    : onBreak ? "Stretch or grab some water." : step?.title ?? "All steps complete.";
  const time = onBreak ? state.break_remaining_ms : t.remaining_ms;
  const showRing = (step || onBreak) && !done;
  const when = scheduledLabel(task.target_date, task.start_hhmm);
  const doneCount = task.steps.filter((s) => s.status === "COMPLETED").length;
  const live = running || onBreak;

  return (
    <section aria-label="Now focusing" {...drop.props}
      className={cn("rounded-row bg-surface px-3 py-2", live ? "lit" : "border border-line", drop.over && "ring-1 ring-accent")}>
      <div className="flex items-center gap-3">
        {showRing ? (
          <Dial size={56} remainingMs={time} totalMs={onBreak ? Math.max(time, 5 * 60_000) : t.total_ms}
            running={live} label={fmtMs(time)} tone={onBreak ? "ok" : live ? "timer" : "idle"}
            hubClass="fill-surface" caption={onBreak ? "break" : running ? "left" : "paused"} />
        ) : (
          <span className="tabular grid h-14 w-14 shrink-0 place-items-center font-mono text-sm font-semibold text-ok" title="Steps done">{doneCount}/{n}</span>
        )}
        <div className="min-w-0 flex-1">
          <p className="flex min-w-0 items-center gap-2 text-xs text-muted">
            <span className="shrink-0">{label}</span><span className="truncate" title={task.title}>· {task.title}</span>
            {when && <span className="tabular hidden shrink-0 md:inline" title="When this task is scheduled">· {when}</span>}</p>
          <p className="truncate text-sm font-semibold text-ink" title={line}>{line}</p>
          {step && n > 1 && <div className="mt-1.5 max-w-80"><StepBars total={n} current={idx} /></div>}
        </div>
        <div className="flex shrink-0 items-center gap-0.5">
          {done ? (
            <>
              {step && <Button size="sm" variant="secondary" onClick={() => run(() => api.timer("next"))}>
                <SkipForward size={14} aria-hidden /> Start next step</Button>}
              <Button size="sm" variant="ghost" onClick={() => run(() => api.timer("break"))}><Coffee size={14} aria-hidden /> Break</Button>
            </>
          ) : onBreak ? (
            <Button size="sm" variant="secondary" onClick={() => run(() => api.timer("end-break"))}>I'm back</Button>
          ) : step ? (
            running ? (
              <>
                <Button size="sm" variant="ghost" aria-label="Mark step done" onClick={() => run(() => api.completeStep(step.id))}>
                  <Check size={14} aria-hidden /> Done</Button>
                <Button size="sm" variant="ghost" aria-keyshortcuts="Space" onClick={() => run(() => api.timer("pause"))}>
                  <Pause size={14} aria-hidden /> Pause</Button>
              </>
            ) : (
              <>
                {t.started && <Button size="sm" variant="ghost" aria-keyshortcuts="Space" onClick={() => run(() => api.timer("start"))}>
                  <Play size={14} aria-hidden /> Resume</Button>}
                {t.started && <Button size="sm" variant="ghost" title="Start this step's time again from the top"
                  onClick={() => run(() => api.timer("reset"))}><RotateCcw size={14} aria-hidden /> Restart</Button>}
                <Button size="sm" variant="ghost" aria-label="Mark step done" onClick={() => run(() => api.completeStep(step.id))}>
                  <Check size={14} aria-hidden /> Done</Button>
                <Button size="sm" variant="ghost" title="Break this task into small steps with AI"
                  onClick={() => void breakDown(run, task.id, task.title)}><Sparkles size={14} aria-hidden /> Steps</Button>
              </>
            )
          ) : null}
          {openFocus}
        </div>
      </div>
    </section>
  );
}
