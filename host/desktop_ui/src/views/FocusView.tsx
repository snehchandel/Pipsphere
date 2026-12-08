import { useSearchParams } from "react-router-dom";
import { useLive, usePip } from "../api/live";
import { FocusCard } from "../components/FocusCard";
import { StepList } from "../components/StepList";
import { UnstickCard } from "../components/review/UnstickCard";
import { Card, CardTitle, Empty, PageHeader } from "../components/ui/primitives";
import { splitPreview } from "../components/RescueDialog";
import { fmtMs } from "../api/live";

/** Focus owns the full timer and its controls (Today only shows a slim strip), the rescue preview and the step list. */
export default function FocusView() {
  const { state } = useLive();
  const pip = usePip();
  const [params] = useSearchParams();
  const step = state?.active_task?.steps.find((s) => s.id === state.active_step_id);
  const rem = Math.ceil((state?.timer.remaining_ms ?? 0) / 1000);
  const [cur, nxt] = splitPreview(rem);
  return (
    <>
      <PageHeader title="Focus" subtitle="The timer, the step in front of you and every step after it. Stuck? Cut the step in half — the work moves, it never disappears." />
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <FocusCard autoOpenSplit={params.get("split") === "1"} />
        <Card aria-label="Rescue preview">
          <CardTitle>Rescue preview</CardTitle>
          {step ? (
            <dl className="grid grid-cols-2 gap-3 text-sm">
              <dt className="text-muted">Remaining now</dt><dd className="tabular font-semibold">{fmtMs(rem * 1000)}</dd>
              <dt className="text-muted">First half</dt><dd className="tabular font-semibold">{fmtMs(cur * 1000)}</dd>
              <dt className="text-muted">Second half</dt><dd className="tabular font-semibold">{fmtMs(nxt * 1000)}</dd>
              <dt className="text-muted">Total preserved</dt><dd className="tabular font-semibold">{fmtMs((cur + nxt) * 1000)}</dd>
            </dl>
          ) : <Empty>No active step to rescue.</Empty>}
          {pip.known && <p className="mt-4 text-xs text-muted">On PIP: hold BOOT for 1.2 s to cut the current step in half, or
            double-click BOOT to park the task for later (its steps and time left are kept).</p>}
        </Card>
      </div>
      <UnstickCard />
      {state?.active_task && (
        <Card className="mt-5" aria-label="All steps">
          <CardTitle aside={<span className="text-xs text-muted">Alt+↑/↓ to reorder</span>}>All steps</CardTitle>
          <StepList task={state.active_task} activeId={state.active_step_id} />
        </Card>
      )}
    </>
  );
}
