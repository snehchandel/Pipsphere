import { Check, Sparkles, X } from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink } from "react-router-dom";
import { useLive } from "../api/live";
import { dismissPlanJob, usePlanJob } from "../lib/planning";
import { PC } from "../lib/platform";

/** "PIP is planning" while Kimi works (typed dumps, Move to today, or a voice dump from the board), then what it did;
 *  "Tidying your note" while the local AI cleans a voice note. Sticky at the top of every view, so it is seen even when the request came from further down the page. */
export function PlanningNotice() {
  const job = usePlanJob();
  const { state } = useLive();
  const hostBusy = state?.ui_state === "THINKING" || state?.ui_state === "TRANSCRIBING";
  const running = job?.phase === "running" || (!job && hostBusy);

  if (job?.phase === "done") {
    return (
      <div role="status" data-testid="planning-done"
        className="flex items-center gap-3 rounded-xl bg-ok-soft px-4 py-3 shadow-raised">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-surface text-ok"><Check size={20} aria-hidden /></span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-ok [overflow-wrap:anywhere]">{job.result}</p>
          {job.detail && <p className="text-xs text-ink-2">{job.detail}</p>}
        </div>
        {job.link && <NavLink to={job.link.to} onClick={() => dismissPlanJob(job.id)}
          className="shrink-0 text-sm font-semibold text-ok underline-offset-2 hover:underline">{job.link.label}</NavLink>}
        <button type="button" onClick={() => dismissPlanJob(job.id)} aria-label="Close"
          className="grid h-7 w-7 shrink-0 place-items-center rounded-full text-ink-2 hover:bg-surface">
          <X size={18} aria-hidden /></button>
      </div>
    );
  }
  if (!running) return null;
  const transcribing = !job && state?.ui_state === "TRANSCRIBING";
  // a voice note is tidied by the local AI on this PC, never planned by Kimi (host stage "Tidying your note...")
  const note = !job && !transcribing && /\bnote\b/i.test(state?.thinking_stage ?? "");
  const label = job?.label ?? (transcribing ? "Pipsphere heard you: transcribing…"
    : note ? "Tidying your note…" : "Planning what you told PIP…");
  const detail = transcribing ? `Turning your words into text on this ${PC}.`
    : note ? `The AI on this ${PC} is cleaning up your words. It goes into Notes when it's done; you can carry on meanwhile.`
    : "Kimi is breaking it into small steps. It usually takes 20–40 seconds; you can carry on meanwhile.";
  // keyed: a new request starts its own clock at 0 s
  return <Running key={job?.id ?? (transcribing ? "stt" : note ? "note" : "host")} label={label} detail={detail} />;
}

function Running({ label, detail }: { label: string; detail: string }) {
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    const t0 = Date.now();
    const t = window.setInterval(() => setSecs(Math.floor((Date.now() - t0) / 1000)), 1000);
    return () => window.clearInterval(t);
  }, []);
  return (
    <div role="status" aria-live="polite" data-testid="planning-notice"
      className="overflow-hidden rounded-xl bg-surface shadow-raised">
      <div className="flex items-center gap-3 px-4 py-3">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent-soft text-accent-ink">
          <Sparkles size={18} aria-hidden className="motion-safe:animate-pulse" /></span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-ink [overflow-wrap:anywhere]">{label}</p>
          <p className="text-xs text-muted">{detail}</p>
        </div>
        <span className="tabular shrink-0 text-sm font-semibold text-ink-2" aria-hidden>{secs} s</span>
      </div>
      <div className="plan-progress" aria-hidden />
    </div>
  );
}
