import { CalendarCheck, Moon, TrendingUp } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useLive } from "../api/live";
import type { FocusStats } from "../api/review";
import { review } from "../api/review";
import { ProgressCard } from "../components/review/ProgressCard";
import { ShutdownPanel } from "../components/review/ShutdownPanel";
import { WeeklyReview } from "../components/review/WeeklyReview";
import { PageHeader } from "../components/ui/primitives";
import { cn } from "../lib/utils";

/* Review: the end-of-day shutdown, the weekly review and progress without streaks (docs/productivity_research.md,
   ADR-055). The tab is in the address (?tab=week) so a reminder or a link can open the right one. */

const TABS = [
  { id: "day", label: "Shut down today", icon: Moon },
  { id: "week", label: "Weekly review", icon: CalendarCheck },
  { id: "progress", label: "Progress", icon: TrendingUp },
] as const;
type Tab = (typeof TABS)[number]["id"];

export default function ReviewView() {
  const { state } = useLive();
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab");
  const tab: Tab = asked === "week" || asked === "progress" ? asked : "day";
  const [stats, setStats] = useState<FocusStats | null>(null);
  useEffect(() => {
    if (tab === "progress") void review.stats(14).then(setStats).catch(() => undefined);
  }, [tab, state?.revision]);

  return (
    <>
      <PageHeader title="Review" subtitle="Close the day, look over the week, and see how far you've come. Kind, short, and yours." />
      <div role="tablist" aria-label="Review" className="mb-5 inline-flex rounded-[10px] border border-line bg-surface/70 p-0.5">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button key={id} id={`review-tab-${id}`} type="button" role="tab" aria-selected={tab === id}
            aria-controls="review-panel" onClick={() => setParams(id === "day" ? {} : { tab: id })}
            className={cn("inline-flex h-8 items-center gap-1.5 rounded-[8px] px-3 text-[13px] font-semibold",
              tab === id ? "bg-accent-soft text-accent-ink" : "text-ink-2 hover:bg-paper-2")}>
            <Icon size={14} aria-hidden /> {label}</button>))}
      </div>
      <div id="review-panel" role="tabpanel" aria-labelledby={`review-tab-${tab}`}>
        {tab === "day" && <ShutdownPanel />}
        {tab === "week" && <WeeklyReview />}
        {tab === "progress" && <div className="max-w-3xl"><ProgressCard stats={stats} /></div>}
      </div>
    </>
  );
}
