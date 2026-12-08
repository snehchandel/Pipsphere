import { CalendarClock, Check, CircleParking, Coffee, Pause, Play, RotateCcw, Scissors, SkipForward, Sparkles } from "lucide-react";
import { useState, type ReactNode } from "react";
import { api } from "../api/client";
import { fmtMs, useLive, usePip } from "../api/live";
import type { Step } from "../api/types";
import { cn, scheduledLabel } from "../lib/utils";
import { RescueDialog } from "./RescueDialog";
import { breakDown } from "./SidePanels";
import { Button } from "./ui/button";
import { EditableText } from "./ui/editable";
import { Badge, Card, Empty, PieTimer } from "./ui/primitives";

const STATE_COPY: Record<string, string> = {
  RUNNING: "Focusing", PAUSED: "Paused — no rush", IDLE_READY: "Ready when you are", STEP_DONE: "Step done!",
  BREAK: "On a break", LISTENING: "Listening…", TRANSCRIBING: "Transcribing…", THINKING: "Planning…",
  NEEDS_CONFIRMATION: "Waiting for a time check", ALARM_RINGING: "Alarm", SLEEP: "Resting",
};

const LENGTHS = [5, 10, 15, 25, 45, 60];

/* How long the step takes, chosen by the user: quick lengths and any number of minutes. The step on the timer keeps
   the time already spent (host: set_step_minutes). */
function StepLength({ step, label, children }: { step: Step; label: string; children?: ReactNode }) {
  const { run } = useLive();
  const set = (m: number) => {
    if (m >= 1 && m <= 480 && m !== step.duration_min) void run(() => api.stepTime(step.id, m));
  };
  const custom = !LENGTHS.includes(step.duration_min);
  return (
    <div className="mt-4">
      <p className="meta mb-1.5">{label}</p>
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-[10px] bg-paper-2 p-0.5" role="radiogroup" aria-label={label}>
          {LENGTHS.map((m) => (
            <button key={m} type="button" role="radio" aria-checked={step.duration_min === m} onClick={() => set(m)}
              className={cn("tabular h-8 min-w-11 rounded-[8px] px-2 font-mono text-sm font-semibold transition-colors",
                step.duration_min === m ? "bg-surface text-ink" : "text-muted hover:text-ink")}>
              {m}</button>
          ))}
        </div>
        <label className="flex items-center gap-1.5 text-sm text-muted">
          <input key={`${step.id}:${step.duration_min}`} type="number" min={1} max={480} defaultValue={step.duration_min}
            aria-label="Minutes for this step"
            className={cn("tabular h-9 w-16 rounded-[10px] border bg-surface px-2 text-center font-mono text-sm text-ink",
              custom ? "border-ink" : "border-line-strong")}
            onKeyDown={(e) => { if (e.key === "Enter") set(Number((e.target as HTMLInputElement).value)); }}
            onBlur={(e) => set(Number(e.target.value))} />
          min
        </label>
        {children}
      </div>
    </div>
  );
}

export function FocusCard({ autoOpenSplit = false }: { autoOpenSplit?: boolean }) {
  const { state, run } = useLive();
  const pip = usePip();
  const [splitOpen, setSplitOpen] = useState(autoOpenSplit);
  const task = state?.active_task;
  const step = task?.steps.find((s) => s.id === state?.active_step_id);
  const t = state?.timer;

  if (!state || !task) {
    return (
      <Card aria-labelledby="focus-title">
        <h2 id="focus-title" className="mb-3 text-[15px] font-bold">Focus</h2>
        <Empty>No active task yet. Press Focus on a task in Today, or make one in Brain Dump{pip.known ? " (or hold KEY on PIP)" : ""}.</Empty>
      </Card>
    );
  }
  const idx = task.steps.findIndex((s) => s.id === step?.id);
  const running = t?.state === "RUNNING";
  const done = state.ui_state === "STEP_DONE";
  const onBreak = state.ui_state === "BREAK";
  // the step just ticked off (Done: ...), so "Not done yet" can bring it back
  const justDone = done ? [...task.steps].reverse().find((s) => s.status === "COMPLETED" && s.title === state.done_title) : undefined;
  const when = scheduledLabel(task.target_date, task.start_hhmm);
  const starter = !!step?.is_starter && step.duration_min <= 2;
  const open = task.steps.filter((s) => s.status !== "COMPLETED");
  // the time the steps still need (the step on the timer by its time left): what Break into steps fills
  const openMin = Math.max(1, Math.round(open.reduce((n, s) =>
    n + (s.id === step?.id && t ? t.remaining_ms / 1000 : s.remaining_sec), 0) / 60));
  const remaining = onBreak ? state.break_remaining_ms : done ? 0 : t?.remaining_ms ?? 0;
  const total = onBreak ? Math.max(remaining, 5 * 60_000) : t?.total_ms ?? 0;

  return (
    <Card aria-labelledby="focus-title" className="relative overflow-hidden">
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <h2 id="focus-title" className="min-w-0 text-[15px] font-bold">
          <EditableText value={task.title} label="Task name" maxLength={200} inputClassName="w-[28rem] max-w-full"
            onSave={(v) => void run(() => api.patchTask(task.id, { title: v }))} /></h2>
        {when && <Badge tone="neutral" title="When this task is scheduled"><CalendarClock size={12} aria-hidden />
          Scheduled <span className="tabular">{when}</span></Badge>}
        {step && <Badge tone={starter ? "accent" : "neutral"}>
          Step {idx + 1}/{task.steps.length}{starter ? " · 2-min starter" : ""}</Badge>}
        <Badge tone={running ? "ok" : "neutral"} className="ml-auto">{STATE_COPY[state.ui_state] ?? state.ui_state}</Badge>
      </div>

      <div className="my-5 grid items-center gap-7 sm:grid-cols-[auto_minmax(0,1fr)]">
        <PieTimer remainingMs={remaining} totalMs={total} size={224} tone={onBreak ? "ok" : step ? "timer" : "idle"}
          ariaLabel={`${fmtMs(remaining)} left${total ? ` of ${fmtMs(total)}` : ""}`} />
        <div className="min-w-0">
          <p className="tabular font-mono text-7xl font-semibold leading-none tracking-tight" aria-label="Time remaining"
            aria-live="off">{fmtMs(remaining)}</p>
          <p className="meta tabular mt-2">
            {onBreak ? "break" : total ? `of ${fmtMs(total)} · ${running ? "running" : t?.started ? "paused" : "not started"}` : "no timer"}</p>
          <p className="mt-4 text-lg font-semibold leading-snug [overflow-wrap:anywhere]">
            {done ? `Done: ${state.done_title}` : onBreak ? "Stretch or grab some water." : step?.title ?? "All steps complete."}
          </p>
          {done && step && <p className="mt-1 text-sm text-muted">Up next: {step.title} ({step.duration_min}m)</p>}
          {step && !done && !onBreak && <>
            <StepLength step={step} label={open.length === 1 ? "Time for this task (minutes)" : "Time for this step (minutes)"}>
              {/* AI, only when asked: Kimi replaces the open steps with small ones that fit the time set here */}
              <Button disabled={running} title={running ? "Pause the timer first" : `Kimi splits the ${openMin} min into small steps`}
                onClick={() => void breakDown(run, task.id, task.title)}>
                <Sparkles size={16} aria-hidden /> Break into steps</Button>
            </StepLength>
            <p className="meta mt-2">Kimi splits the {openMin} min {open.length === 1 ? "you set" : "still open"} into small steps,
              each with its own time.{running ? " Pause first." : ""}</p>
          </>}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {done ? (
          <>
            {step && <Button variant="primary" onClick={() => run(() => api.timer("next"))}>
              <SkipForward size={16} aria-hidden /> Start next step</Button>}
            <Button onClick={() => run(() => api.timer("break"))}><Coffee size={16} aria-hidden /> Take a 5-min break</Button>
            {justDone && <Button variant="ghost" title="Make it the current step again, with its full time"
              onClick={() => run(() => api.redoStep(justDone.id))}><RotateCcw size={16} aria-hidden /> Not done yet</Button>}
          </>
        ) : onBreak ? (
          <Button variant="primary" onClick={() => run(() => api.timer("end-break"))}>I'm back</Button>
        ) : (
          <>
            <Button variant={running ? "outline" : "primary"} disabled={!step}
              onClick={() => run(() => api.timer(running ? "pause" : "start"))} aria-keyshortcuts="Space">
              {running ? <><Pause size={16} aria-hidden /> Pause</> : <><Play size={16} aria-hidden /> {t?.started ? "Resume" : "Start"}</>}
            </Button>
            {/* started and paused: start this step's time over from the full length */}
            {step && !running && t?.started && (
              <Button variant="outline" title={`Start this step's ${step.duration_min} min again from the top`}
                onClick={() => run(() => api.timer("reset"))}><RotateCcw size={16} aria-hidden /> Restart</Button>)}
            <Button disabled={!step} onClick={() => step && run(() => api.completeStep(step.id))}>
              <Check size={16} aria-hidden /> Complete step</Button>

            <Button variant="ghost" disabled={!step} onClick={() => setSplitOpen(true)} aria-keyshortcuts="S">
              <Scissors size={16} aria-hidden /> Cut in half</Button>
          </>
        )}
        {!onBreak && (
          <Button variant="ghost" title="Not now: move it to Parked tangents with its steps, resume it later"
            onClick={() => run(() => api.parkTask(task.id))}>
            <CircleParking size={16} aria-hidden /> Park for later</Button>
        )}
      </div>

      {task.if_then_cue && <p className="mt-3 text-xs text-muted">Cue: {task.if_then_cue}</p>}
      {step && <RescueDialog open={splitOpen} onOpenChange={setSplitOpen} step={step}
        remainingMs={t?.remaining_ms ?? step.remaining_sec * 1000} />}
    </Card>
  );
}
