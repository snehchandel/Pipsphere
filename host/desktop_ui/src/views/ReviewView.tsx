import { CalendarCheck, Moon, TrendingUp } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useLive } from "../api/live";
import type { FocusStats } from "../api/review";
import { review } from "../api/review";
import { ProgressCard } from "../components/review/ProgressCard";
import { ShutdownPanel } from "../components/review/ShutdownPanel";
import { WeeklyReview } from "../components/review/WeeklyReview";
import { Tabs } from "../components/ui/controls";
import { TopBar } from "../components/ui/shell";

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
      <TopBar title="Review" tip="Close the day, look over the week, and see how far you've come. Kind, short, and yours."
        tabs={<Tabs label="Review" value={tab} hotkeys onChange={(id) => setParams(id === "day" ? {} : { tab: id })}
          tabs={TABS.map(({ id, label, icon: Icon }) => ({ value: id, label, icon: <Icon size={16} aria-hidden /> }))} />} />
      <div id="review-panel" role="tabpanel" aria-label={TABS.find((t) => t.id === tab)?.label}>
        {tab === "day" && <ShutdownPanel />}
        {tab === "week" && <WeeklyReview />}
        {tab === "progress" && <div className="max-w-3xl"><ProgressCard stats={stats} /></div>}
      </div>
    </>
  );
}
