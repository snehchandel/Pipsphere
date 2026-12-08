import { MapPin, Package, Scissors, Timer } from "lucide-react";
import { useState } from "react";
import { api } from "../../api/client";
import { useLive } from "../../api/live";
import { review } from "../../api/review";
import { Button } from "../ui/button";
import { Card, CardTitle, Input } from "../ui/primitives";

/* "Stuck?" (docs/productivity_research.md #3): small moves for a step that won't start. None of them plans with AI
   except "Smaller steps", which is the existing Kimi breakdown. */

export function UnstickCard() {
  const { state, run } = useLive();
  const [thought, setThought] = useState("");
  const [cue, setCue] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  const task = state?.active_task;
  const step = task?.steps.find((s) => s.id === state?.active_step_id);
  if (!task || !step) return null;
  const running = state?.timer.state === "RUNNING";

  const starter = async () => {
    if (await run(() => review.starter(step.id))) setSaid("A 2-minute start is on the timer. Your step comes right after, with all its time.");
  };
  const park = async () => {
    if (!thought.trim()) return;
    if (await run(() => review.capture(thought))) { setThought(""); setSaid("Parked. It will be in the inbox at your weekly review."); }
  };
  const saveCue = async () => {
    if (!cue.trim()) return;
    if (await run(() => review.cue(task.id, cue))) { setCue(""); setSaid("Saved as the task's cue."); }
  };

  return (
    <Card className="mt-5" aria-label="Stuck">
      <CardTitle aside={<span className="text-xs text-muted">small moves, no judgement</span>}>Stuck?</CardTitle>
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <h3 className="text-sm font-bold text-ink">Just start for 2 minutes</h3>
          <p className="mb-2 text-xs text-muted">Starting is the hard part. Do only the first move; stopping after 2 minutes is fine.</p>
          <Button size="sm" onClick={() => void starter()} disabled={!!step.is_starter && step.duration_min <= 2}>
            <Timer size={14} aria-hidden /> 2-minute start</Button>
        </div>
        <div>
          <h3 className="text-sm font-bold text-ink">Smaller steps</h3>
          <p className="mb-2 text-xs text-muted">Kimi breaks what's left into smaller steps (pause the timer first).</p>
          <Button size="sm" disabled={running} onClick={() => void run(() => api.breakDown(task.id))}>
            <Scissors size={14} aria-hidden /> Break it down</Button>
        </div>
        <form onSubmit={(e) => { e.preventDefault(); void park(); }}>
          <h3 className="text-sm font-bold text-ink">A thought keeps pulling you away</h3>
          <p className="mb-2 text-xs text-muted">Write it down and park it; come back to it later.</p>
          <div className="flex gap-2">
            <Input aria-label="Thought to park" value={thought} maxLength={2000} onChange={(e) => setThought(e.target.value)}
              placeholder="Look up train times" className="h-8" />
            <Button size="sm" type="submit" disabled={!thought.trim()}><Package size={14} aria-hidden /> Park</Button>
          </div>
        </form>
        <form onSubmit={(e) => { e.preventDefault(); void saveCue(); }}>
          <h3 className="text-sm font-bold text-ink">Not now? Say when and where</h3>
          <p className="mb-2 text-xs text-muted">"When I sit down after lunch, I'll open the draft."</p>
          <div className="flex gap-2">
            <Input aria-label="When and where" value={cue} maxLength={200} onChange={(e) => setCue(e.target.value)}
              placeholder="When I…, I'll…" className="h-8" />
            <Button size="sm" type="submit" disabled={!cue.trim()}><MapPin size={14} aria-hidden /> Save</Button>
          </div>
        </form>
      </div>
      {said && <p role="status" className="mt-3 text-sm text-ok">{said}</p>}
    </Card>
  );
}
