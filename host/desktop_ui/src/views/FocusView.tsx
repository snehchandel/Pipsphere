import { useSearchParams } from "react-router-dom";
import { useLive } from "../api/live";
import { FocusCard } from "../components/FocusCard";
import { StepList } from "../components/StepList";
import { Card, CardTitle, PageHeader } from "../components/ui/primitives";

/** Focus owns the full timer and its controls (Today only shows a slim strip) and the step list. */
export default function FocusView() {
  const { state } = useLive();
  const [params] = useSearchParams();
  return (
    <>
      <PageHeader title="Focus" />
      <FocusCard autoOpenSplit={params.get("split") === "1"} />
      {state?.active_task && (
        <Card className="mt-5" aria-label="All steps">
          <CardTitle aside={<span className="text-xs text-muted">Alt+↑/↓ to reorder</span>}>All steps</CardTitle>
          <StepList task={state.active_task} activeId={state.active_step_id} />
        </Card>
      )}
    </>
  );
}
