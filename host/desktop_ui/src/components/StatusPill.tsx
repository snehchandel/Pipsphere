import { useLive } from "../api/live";
import { cn } from "../lib/utils";

/** Calm, non-blocking link indicator right under the sidebar menu (BRAND.md §5): a dot, "Linked" and how, never a
    banner. Narrow sidebar: the dot alone (the label stays for screen readers and as the tooltip). */
export function StatusPill() {
  const { health, conn } = useLive();
  const offline = conn === "offline" || !health;
  const linked = !offline && health.link_state === "TETHERED";
  const label = offline ? "Service offline" : linked ? "Linked" : "Standalone / Disconnected";
  const via = linked ? (health.device_transport === "SIMULATOR" ? "Simulator" : "PIP device") : "";
  return (
    <p role="status" aria-live="polite" title={via ? `${label} · ${via}` : label}
      className="flex items-center justify-center gap-2 px-1 py-1 lg:justify-start lg:px-3">
      <span aria-hidden className={cn("h-2 w-2 shrink-0 rounded-full",
        linked ? "bg-side-ok" : offline ? "bg-side-danger" : "bg-side-muted")} />
      <span className="sr-only text-xs font-semibold text-side-ink lg:not-sr-only">{label}</span>
      {via && <span className="sr-only text-xs text-side-muted lg:not-sr-only">{via}</span>}
    </p>
  );
}
