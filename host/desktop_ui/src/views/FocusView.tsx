import { useSearchParams } from "react-router-dom";
import { useLive } from "../api/live";
import { FocusCard } from "../components/FocusCard";
import { StepList } from "../components/StepList";
import { Card, CardTitle, PageHeader } from "../components/ui/primitives";

/** Focus owns the full timer and its controls (Today only shows a slim strip); the step list is its own panel to the
 *  right of the timer on wide windows (below it on narrow ones) and scrolls on its own when the task is long. */
export default function FocusView() {
  const { state } = useLive();
  const [params] = useSearchParams();
  return (
    <>
      <PageHeader title="Focus" />
      {/* wide windows: the timer fills the screen's height, the steps sit beside it at the same height */}
      <div className="grid items-start gap-5 xl:h-[calc(100vh-8rem)] xl:min-h-[34rem] xl:grid-cols-[minmax(0,2fr)_minmax(24rem,1fr)] xl:items-stretch">
        <FocusCard autoOpenSplit={params.get("split") === "1"} />
        {state?.active_task && (
          <Card aria-label="All steps" className="xl:flex xl:min-h-0 xl:flex-col">
            <CardTitle aside={<span className="text-xs text-muted">Alt+↑/↓ to reorder</span>}>All steps</CardTitle>
            <div data-steps-scroll className="relative min-h-0 xl:-mr-2 xl:overflow-y-auto xl:pr-2">
              <StepList task={state.active_task} activeId={state.active_step_id} compact />
            </div>
          </Card>
        )}
      </div>
    </>
  );
}
