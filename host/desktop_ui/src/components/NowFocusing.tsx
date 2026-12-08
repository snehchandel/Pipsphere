import { ArrowRight, Check, Coffee, Pause, Play, RotateCcw, SkipForward, Sparkles } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { fmtMs, useLive, usePip } from "../api/live";
import { cn, scheduledLabel, todayIso } from "../lib/utils";
import { breakDown, focusItem, useDropZone } from "./SidePanels";
import { Button } from "./ui/button";
import { Card, Dial, StepBars } from "./ui/primitives";

/* Today's focal point (docs/BRAND.md §6): the step in focus, raised above the rest. Left column: step label, step,
   step bars, actions and metadata pills; right: the timer ring. The Focus page owns the step list and the tools. */

function Pill({ children }: { children: ReactNode }) {
  return <span className="max-w-56 truncate rounded-full bg-paper-2 px-2.5 py-0.5 text-xs font-medium text-ink-2">{children}</span>;
}

export function NowFocusing() {
  const { state, run } = useLive();
  const pip = usePip();
  const drop = useDropZone((d) => (d.kind === "task" || d.kind === "reminder") && d.from === todayIso(),
    (d) => { void focusItem(run, d); });
  const task = state?.active_task;
  const openFocus = (
    <Button asChild size="sm" variant="ghost">
      <Link to="/focus">Open Focus <ArrowRight size={15} aria-hidden /></Link>
    </Button>
  );

  if (!state || !task) {
    return (
      <Card aria-label="Now focusing" {...drop.props}
        className={cn("bg-paper-2 p-6 shadow-none", drop.over && "ring-2 ring-accent")}>
        <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-6">
          <div className="min-w-0">
            <p className="meta">Now focusing</p>
            <p className="mt-0.5 text-lg font-bold">Nothing in focus yet</p>
            <p className="mt-1 text-sm text-muted">Drag a task here, or press Focus on a task below.
              {pip.known ? " You can also hold KEY on PIP." : ""}</p>
            <div className="mt-4">{openFocus}</div>
          </div>
          <Dial remainingMs={0} totalMs={1} running={false} label="--:--" ariaLabel="No timer running" caption="idle"
            tone="idle" hubClass="fill-paper-2" />
        </div>
      </Card>
    );
  }

  const t = state.timer;
  const step = task.steps.find((s) => s.id === state.active_step_id);
  const idx = task.steps.findIndex((s) => s.id === step?.id);
  const running = t.state === "RUNNING";
  const done = state.ui_state === "STEP_DONE";
  const onBreak = state.ui_state === "BREAK";
  const n = task.steps.length;
  const label = onBreak ? "On a break" : done ? "Step done" : step ? `Now focusing · step ${idx + 1} of ${n}` : "All steps done";
  const line = done ? (step ? `Up next: ${step.title}` : `Done: ${state.done_title}`)
    : onBreak ? "Stretch or grab some water." : step?.title ?? "All steps complete.";
  const time = onBreak ? state.break_remaining_ms : t.remaining_ms;
  const showRing = (step || onBreak) && !done;
  const when = scheduledLabel(task.target_date, task.start_hhmm);
  const doneCount = task.steps.filter((s) => s.status === "COMPLETED").length;

  return (
    <Card aria-label="Now focusing" {...drop.props} className={cn("bg-paper-2 p-6 shadow-none", drop.over && "ring-2 ring-accent")}>
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-6">
        <div className="min-w-0">
          <p className="meta">{label}</p>
          <p className="mt-0.5 text-lg font-bold leading-snug [overflow-wrap:anywhere]">{line}</p>
          {/* the step bars stay in this column and end before the ring */}
          {step && n > 1 && <div className="mt-3"><StepBars total={n} current={idx} /></div>}
          <div className="mt-4 flex flex-wrap items-center gap-2">
            {done ? (
              <>
                {step && <Button size="sm" variant="primary" onClick={() => run(() => api.timer("next"))}>
                  <SkipForward size={15} aria-hidden /> Start next step</Button>}
                <Button size="sm" onClick={() => run(() => api.timer("break"))}><Coffee size={15} aria-hidden /> Break</Button>
              </>
            ) : onBreak ? (
              <Button size="sm" variant="primary" onClick={() => run(() => api.timer("end-break"))}>I'm back</Button>
            ) : step ? (
              running ? (
                <>
                  <Button size="sm" variant="primary" aria-label="Mark step done" onClick={() => run(() => api.completeStep(step.id))}>
                    <Check size={15} aria-hidden /> Done</Button>
                  <Button size="sm" aria-keyshortcuts="Space" onClick={() => run(() => api.timer("pause"))}>
                    <Pause size={15} aria-hidden /> Pause</Button>
                </>
              ) : (
                <>
                  <Button size="sm" variant="primary" aria-keyshortcuts="Space" onClick={() => run(() => api.timer("start"))}>
                    <Play size={15} aria-hidden /> {t.started ? "Resume" : "Start"}</Button>
                  {t.started && <Button size="sm" variant="ghost" title="Start this step's time again from the top"
                    onClick={() => run(() => api.timer("reset"))}><RotateCcw size={15} aria-hidden /> Restart</Button>}
                  <Button size="sm" aria-label="Mark step done" onClick={() => run(() => api.completeStep(step.id))}>
                    <Check size={15} aria-hidden /> Done</Button>
                </>
              )
            ) : null}
            {/* small steps only when asked: Kimi replaces the open steps (not while the timer runs) */}
            {step && !running && !done && !onBreak && (
              <Button size="sm" variant="ghost" title="Break this task into small steps with AI"
                onClick={() => void breakDown(run, task.id, task.title)}><Sparkles size={15} aria-hidden /> Break into steps</Button>
            )}
            {openFocus}
            <span className="flex-1" />
            {/* metadata, not buttons */}
            {when && <Pill><span className="tabular" title="When this task is scheduled">Scheduled {when}</span></Pill>}
            <Pill>{task.title}</Pill>
            {step?.duration_min ? <Pill>{step.duration_min} min</Pill> : null}
          </div>
        </div>
        {showRing ? (
          <Dial remainingMs={time} totalMs={onBreak ? Math.max(time, 5 * 60_000) : t.total_ms}
            running={running || onBreak} label={fmtMs(time)} tone={onBreak ? "ok" : "timer"}
            hubClass="fill-paper-2" caption={onBreak ? "break" : undefined} />
        ) : (
          <div className="flex h-[104px] w-[104px] shrink-0 flex-col items-center justify-center rounded-full border-2 border-ok-line text-ok">
            <span className="tabular font-mono text-2xl font-semibold">{doneCount}/{n}</span>
            <span className="meta !text-[11px] !text-ok">steps done</span>
          </div>
        )}
      </div>
    </Card>
  );
}
