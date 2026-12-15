import { CalendarClock, Check, CircleCheck, CircleParking, Coffee, Plus, Pause, Play, RotateCcw, Scissors, SkipForward, Sparkles, Timer } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { fmtMs, useLive, usePip } from "../api/live";
import { review } from "../api/review";
import type { Step } from "../api/types";
import { cn, scheduledLabel } from "../lib/utils";
import { RescueDialog } from "./RescueDialog";
import { breakDown } from "./SidePanels";
import { Button } from "./ui/button";
import { EditableText } from "./ui/editable";
import { Badge, Card, Empty, LitDot, PieTimer } from "./ui/primitives";

const STATE_COPY: Record<string, string> = {
  RUNNING: "Focusing", PAUSED: "Paused — no rush", IDLE_READY: "Ready when you are", STEP_DONE: "Step done",
  BREAK: "On a break", LISTENING: "Listening…", TRANSCRIBING: "Transcribing…", THINKING: "Planning…",
  NEEDS_CONFIRMATION: "Waiting for a time check", ALARM_RINGING: "Alarm", SLEEP: "Resting",
};

const LENGTHS = [5, 10, 15, 25, 45, 60];
// the big buttons fill a grid so they read as one set: on the timer Start/Pause and Complete share the row equally and
// extra time takes what its label needs; on Step done the next step spans the row with break and more time under it.
// The quiet row is plain muted text.
const MAIN = "w-full px-4";
const QUIET = "h-8 gap-1.5 px-2 text-sm font-medium text-muted hover:text-ink";

/* How long the step takes, chosen by the user: quick lengths and any number of minutes. The step on the timer keeps
   the time already spent (host: set_step_minutes). */
function StepLength({ step, label, children }: { step: Step; label: string; children?: ReactNode }) {
  const { run } = useLive();
  const set = (m: number) => {
    if (m >= 1 && m <= 480 && m !== step.duration_min) void run(() => api.stepTime(step.id, m));
  };
  const custom = !LENGTHS.includes(step.duration_min);
  return (
    <div className="mt-5 border-t border-line pt-4">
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

/* The big clock: a heavy mono face. Each character is keyed by its place and value, so only the digits that change
   remount and play the soft settle-in (index.css .focus-clock); the colon breathes while the timer runs. */
function Clock({ ms, running, size }: { ms: number; running: boolean; size?: number }) {
  const text = fmtMs(ms);
  return (
    <p className="focus-clock text-ink" style={size ? { fontSize: size } : undefined} aria-label={`Time remaining ${text}`} aria-live="off">
      {[...text].map((c, i) => c === ":"
        ? <span key={`c${i}`} aria-hidden className={cn("colon", running && "breathe")}>:</span>
        : <span key={`${i}-${c}`} aria-hidden className="digit">{c}</span>)}
    </p>
  );
}

/* On a wide window the Focus card fills the screen's height (FocusView), and the pie and the clock grow with it: the
   pie takes the stage's height (up to ~40 % of its width), the clock the width of the text column beside it.
   Narrow windows keep the fixed 224 px pie and 112 px clock. */
function useStageSize(el: HTMLElement | null) {
  const [box, setBox] = useState<{ w: number; h: number } | null>(null);
  useEffect(() => {
    if (!el) return;
    const wide = window.matchMedia("(min-width: 1280px)");
    const measure = () => setBox(wide.matches ? { w: el.clientWidth, h: el.clientHeight } : null);
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    wide.addEventListener("change", measure);
    measure();
    return () => { ro.disconnect(); wide.removeEventListener("change", measure); };
  }, [el]);
  if (!box) return { pie: 224, clock: 112 };
  const pie = Math.round(Math.max(224, Math.min(box.h - 16, box.w * 0.38, 620)));
  const room = box.w - pie - 28;  // the text column beside the pie (grid gap 28 px)
  // five characters at ~0.58 em each; under the clock the step, the two button rows and the minutes need ~310 px
  const clock = Math.round(Math.max(112, Math.min(room / 2.95, (box.h - 310) / 0.95, 260)));
  return { pie, clock };
}

export function FocusCard({ autoOpenSplit = false }: { autoOpenSplit?: boolean }) {
  const { state, run } = useLive();
  const pip = usePip();
  const [splitOpen, setSplitOpen] = useState(autoOpenSplit);
  const [stage, setStage] = useState<HTMLDivElement | null>(null);
  const sized = useStageSize(stage);
  const task = state?.active_task;
  const step = task?.steps.find((s) => s.id === state?.active_step_id);
  const t = state?.timer;

  if (!state || !task) {
    return (
      <Card aria-labelledby="focus-title">
        <h2 id="focus-title" className="mb-3 text-sm font-bold">Focus</h2>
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
  // the task is under way (its timer has run, or a step is ticked off): no "Just start" offer any more
  const begun = !!t?.started || task.steps.some((s) => s.status === "COMPLETED");
  const open = task.steps.filter((s) => s.status !== "COMPLETED");
  // the time the steps still need (the step on the timer by its time left): what Smaller steps fills
  const openMin = Math.max(1, Math.round(open.reduce((n, s) =>
    n + (s.id === step?.id && t ? t.remaining_ms / 1000 : s.remaining_sec), 0) / 60));
  // Step done: the clock already shows the step that comes next (loaded, not started), so the eye goes forward
  const remaining = onBreak ? state.break_remaining_ms : done && !step ? 0 : t?.remaining_ms ?? 0;
  const total = onBreak ? Math.max(remaining, 5 * 60_000) : t?.total_ms ?? 0;

  return (
    <Card aria-labelledby="focus-title" className="relative flex flex-col overflow-hidden xl:h-full">
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <h2 id="focus-title" className="min-w-0 text-sm font-bold">
          <EditableText value={task.title} label="Task name" maxLength={200} inputClassName="w-[28rem] max-w-full"
            onSave={(v) => void run(() => api.patchTask(task.id, { title: v }))} /></h2>
        {when && <Badge tone="neutral" title="When this task is scheduled"><CalendarClock size={12} aria-hidden />
          Scheduled <span className="tabular">{when}</span></Badge>}
        {step && <Badge tone={starter ? "accent" : "neutral"}>
          Step {idx + 1}/{task.steps.length}{starter ? " · 2-min starter" : ""}</Badge>}
        <Badge tone={running ? "ok" : "neutral"} className="ml-auto">{STATE_COPY[state.ui_state] ?? state.ui_state}</Badge>
      </div>

      <div ref={setStage} className="my-5 grid min-h-0 flex-1 items-center gap-7 sm:grid-cols-[auto_minmax(0,1fr)]">
        <PieTimer remainingMs={remaining} totalMs={total} size={sized.pie} tone={onBreak ? "ok" : step ? "timer" : "idle"}
          ariaLabel={`${fmtMs(remaining)} left${total ? ` of ${fmtMs(total)}` : ""}`} />
        <div className="min-w-0">
          <Clock ms={remaining} running={running || (onBreak && remaining > 0)} size={sized.clock} />
          <p className="meta tabular mt-2 font-mono">
            {onBreak ? "break" : done && step ? "up next · not started" : total ? `of ${fmtMs(total)} · ${running ? "running" : t?.started ? "paused" : "not started"}` : "no timer"}</p>
          {done ? <>
            <p className="mt-4 flex items-start gap-2 text-sm text-muted [overflow-wrap:anywhere]">
              <CircleCheck size={16} aria-hidden className="mt-0.5 shrink-0 text-ok" />
              <span>Done: <span className="line-through decoration-1">{state.done_title}</span></span></p>
            {step ? (
              /* the step that comes next is the one thing to look at: a lit key, an ink frame, its number and length in mono */
              <section aria-label="Up next" className="mt-3 rounded-[14px] border-2 border-ink bg-surface px-4 py-3.5">
                <p className="flex items-center gap-2 text-xs font-semibold text-today"><LitDot /> Up next</p>
                <div className="mt-2 flex items-start gap-3">
                  <span aria-hidden className="tabular font-mono text-3xl font-semibold leading-none text-muted">
                    {String(idx + 1).padStart(2, "0")}</span>
                  <p className="min-w-0 text-xl font-bold leading-snug text-ink [overflow-wrap:anywhere]">{step.title}</p>
                </div>
                <p className="meta tabular mt-2 font-mono">{step.duration_min} min · step {idx + 1} of {task.steps.length}</p>
              </section>
            ) : <p className="mt-3 text-lg font-semibold leading-snug">All steps finished. Well done.</p>}
          </> : (
            <p className="mt-4 text-xl font-semibold leading-snug [overflow-wrap:anywhere]">
              {onBreak ? "Stretch or grab some water." : step?.title ?? "All steps complete."}</p>
          )}

          {/* Buttons in two tiers (BRAND.md §2): the moves you make many times a step are big and sit together
              (the main one solid, the next an ink outline, extra time a soft blue); the rarer ones are a quiet text
              row underneath. */}
          <div className={cn("mt-6 grid max-w-xl gap-3",
            done || onBreak ? "grid-cols-2" : "grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]")}
            aria-label="Main actions">
            {done ? <>
              {step && <Button variant="primary" size="lg" className={cn(MAIN, "col-span-2")} onClick={() => run(() => api.timer("next"))}>
                <SkipForward size={18} aria-hidden /> Start next step</Button>}
              <Button variant="rest" size="lg" className={MAIN} onClick={() => run(() => api.timer("break"))}>
                <Coffee size={18} aria-hidden /> 5-min break</Button>
              {justDone && <Button variant="more" size="lg" className={MAIN}
                title={`Not finished: back to "${justDone.title}" with 5 more minutes, running`}
                onClick={() => run(() => api.addTime(5))}><Plus size={18} aria-hidden /> 5 min more</Button>}
            </> : onBreak ? (
              <Button variant="primary" size="lg" className={cn(MAIN, "col-span-2")} onClick={() => run(() => api.timer("end-break"))}>
                <Play size={18} aria-hidden /> I'm back</Button>
            ) : <>
              <Button variant="primary" size="lg" className={MAIN} disabled={!step}
                onClick={() => run(() => api.timer(running ? "pause" : "start"))} aria-keyshortcuts="Space">
                {running ? <><Pause size={18} aria-hidden /> Pause</> : <><Play size={18} aria-hidden /> {t?.started ? "Resume" : "Start"}</>}
              </Button>
              <Button variant="secondary" size="lg" className={MAIN} disabled={!step}
                onClick={() => step && run(() => api.completeStep(step.id))}>
                <Check size={18} aria-hidden /> Complete step</Button>
              {step && <Button variant="more" size="lg" className="px-4" title="Need longer? 5 more minutes on this step"
                onClick={() => run(() => api.addTime(5))}><Plus size={18} aria-hidden /> 5 min</Button>}
            </>}
          </div>

          {!onBreak && (
            <div className="mt-3 flex flex-wrap items-center gap-x-1 gap-y-1" aria-label="More actions">
              {done ? <>
                {justDone && <Button variant="ghost" size="sm" className={QUIET} title="Make it the current step again, with its full time"
                  onClick={() => run(() => api.redoStep(justDone.id))}><RotateCcw size={14} aria-hidden /> Not done yet</Button>}
              </> : step && <>
                {/* hard to begin: a 2-minute first move in front of the step (only before the task has begun) */}
                {!starter && !begun && <Button variant="ghost" size="sm" className={QUIET}
                  title="Do only the first move, for 2 minutes. Your step comes right after with all its time; need longer? Add 5 min."
                  onClick={() => void run(() => review.starter(step.id))}>
                  <Timer size={14} aria-hidden /> Just start: 2 min</Button>}
                {/* started and paused: start this step's time over from the full length */}
                {!running && t?.started && <Button variant="ghost" size="sm" className={QUIET}
                  title={`Start this step's ${step.duration_min} min again from the top`}
                  onClick={() => run(() => api.timer("reset"))}><RotateCcw size={14} aria-hidden /> Restart</Button>}
                <Button variant="ghost" size="sm" className={QUIET} onClick={() => setSplitOpen(true)} aria-keyshortcuts="S">
                  <Scissors size={14} aria-hidden /> Cut in half</Button>
                {/* AI, only when asked: Kimi replaces the open steps with smaller ones that fit the time they still need */}
                <Button variant="ghost" size="sm" className={QUIET} disabled={running}
                  title={running ? "Pause the timer first" : `Kimi splits the ${openMin} min ${open.length === 1 ? "you set" : "still open"} into smaller steps`}
                  onClick={() => void breakDown(run, task.id, task.title)}>
                  <Sparkles size={14} aria-hidden /> Smaller steps</Button>
              </>}
              <Button variant="ghost" size="sm" className={QUIET} title="Not now: move it to Parked tangents with its steps, resume it later"
                onClick={() => run(() => api.parkTask(task.id))}>
                <CircleParking size={14} aria-hidden /> Park for later</Button>
            </div>
          )}

          {step && !done && !onBreak &&
            <StepLength step={step} label={open.length === 1 ? "Time for this task (minutes)" : "Time for this step (minutes)"} />}
        </div>
      </div>

      {step && <RescueDialog open={splitOpen} onOpenChange={setSplitOpen} step={step}
        remainingMs={t?.remaining_ms ?? step.remaining_sec * 1000} />}
    </Card>
  );
}
