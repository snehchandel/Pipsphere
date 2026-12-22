import { useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive, usePip } from "../api/live";
import { DayEndCard, LinkSummaryCard } from "../components/DeviceCards";
import { RlcdMirror } from "../components/RlcdMirror";
import { PipWizard } from "../components/wizards";
import { Button } from "../components/ui/button";
import { Badge, Card, CardTitle, PageHeader } from "../components/ui/primitives";

const FIELDS: [string, string][] = [
  ["fw_ver", "Firmware"], ["reset_reason", "Reset reason"], ["batt_pct", "Battery %"], ["batt_mv", "Battery mV"],
  ["free_heap_b", "Free heap (B)"], ["free_psram_b", "Free PSRAM (B)"], ["crc_errors", "CRC errors"],
  ["rtc_ok", "RTC"], ["display_ok", "Display"], ["audio_ok", "Audio"], ["i2c_addrs", "I²C devices"],
  ["offline_queue", "Offline queue"], ["state_rev", "Device revision"],
];

const HW_ONLY = new Set(["free_heap_b", "free_psram_b", "batt_mv", "batt_pct"]);

function fmt(v: unknown, key: string, isSim: boolean): string {
  if (isSim && HW_ONLY.has(key)) return "n/a (simulator)";
  if (v === undefined || v === null) return "—";
  if (typeof v === "boolean") return v ? "OK" : "not found";
  if (v === -1) return "n/a";
  return String(v);
}

export default function DeviceView() {
  const { health, state, run } = useLive();
  const [diag, setDiag] = useState<Record<string, unknown> | null>(null);
  const linked = health?.link_state === "TETHERED";
  const isSim = health?.device_transport === "SIMULATOR";
  useEffect(() => {
    if (!linked) return;
    void api.diagnostics().then((d) => setDiag(d.diag)).catch(() => undefined);
    const t = window.setInterval(() => void api.diagnostics().then((d) => setDiag(d.diag)).catch(() => undefined), 10000);
    return () => window.clearInterval(t);
  }, [linked]);
  const pip = usePip();
  const [wiz, setWiz] = useState(false);
  const press = (b: "KEY" | "BOOT", g: "SHORT" | "DOUBLE" | "HOLD", ms = 0) => run(() => api.simulateButton(b, g, ms));
  if (!pip.known) {
    return (
      <>
        <PageHeader title="PIP device" />
        <Card><CardTitle>No PIP connected yet</CardTitle>
          <p className="text-sm text-muted">PIP is an optional desk companion you build yourself from an ESP32-S3 board. Everything else in this app works without it.</p>
          <Button variant="primary" className="mt-3" onClick={() => setWiz(true)}>Connect a PIP</Button></Card>
        {wiz && <PipWizard open onOpenChange={setWiz} />}
      </>
    );
  }
  const shown = linked ? diag : null;
  return (
    <>
      <PageHeader title="PIP device" subtitle="A live mirror of PIP's reflective screen, pixel for pixel." actions={
        <span className="inline-flex items-center gap-2 rounded-full bg-surface px-3 py-1.5 text-xs font-semibold text-ink-2">
          <span aria-hidden className={`h-2 w-2 shrink-0 rounded-full ${linked ? "bg-ok" : "border border-line-strong"}`} />{linked ? (isSim ? "Linked · simulator" : "Linked · PIP") : "Not linked"}</span>} />
      {/* the mirror column is as wide as the mirror; long help text wraps instead of widening it */}
      <div className="grid gap-5 xl:grid-cols-[minmax(0,41rem)_minmax(20rem,1fr)]">
        <div className="min-w-0 space-y-4">
          <div className="max-w-full overflow-x-auto"><RlcdMirror scale={1.5} /></div>
          <Card aria-label="Device buttons">
            <CardTitle aside={isSim ? <Badge tone="ok">Simulator</Badge> : <Badge>{linked ? "Physical board" : "Offline"}</Badge>}>Buttons</CardTitle>
            {isSim && linked ? (
              <div className="flex flex-wrap gap-2">
                <Button size="sm" onClick={() => press("KEY", "SHORT")}>KEY · click</Button>
                <Button size="sm" onClick={() => press("KEY", "DOUBLE")}>KEY · double</Button>
                <Button size="sm" onClick={() => press("KEY", "HOLD", 900)}>KEY · hold (talk)</Button>
                <Button size="sm" onClick={() => press("BOOT", "SHORT")}>BOOT · click</Button>
                <Button size="sm" onClick={() => press("BOOT", "HOLD", 1300)}>BOOT · hold (split)</Button>
              </div>
            ) : (
              <p className="text-sm text-muted">{linked ? "Use the real KEY and BOOT buttons on PIP." : "Connect PIP or start sim_rlcd to use the buttons."}</p>
            )}
            <p className="mt-3 text-xs text-muted">KEY click: start/pause · double: today's calendar · hold (or say the wake word): pick an activity and talk. BOOT click: done · hold 1.2 s: cut in half.</p>
          </Card>
        </div>
        <div className="space-y-5">
        <LinkSummaryCard />
        <DayEndCard />
        <Card aria-label="Telemetry">
          <CardTitle>Telemetry</CardTitle>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
            <dt className="text-muted">Link</dt><dd className="font-semibold">{linked ? "Tethered" : "Standalone / Disconnected"}</dd>
            <dt className="text-muted">Transport</dt><dd className="font-semibold">{health?.device_transport ?? "—"}</dd>
            <dt className="text-muted">Host revision</dt><dd className="tabular font-semibold">{state?.revision ?? "—"}</dd>
            <dt className="text-muted">PIP clock</dt><dd className="tabular font-semibold">
              {state?.device.heartbeat?.utc_epoch_s ? new Date(Number(state.device.heartbeat.utc_epoch_s) * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" }) : "—"}</dd>
            {FIELDS.map(([k, label]) => (
              <div key={k} className="contents"><dt className="text-muted">{label}</dt>
                <dd className="tabular font-semibold">{fmt(shown?.[k], k, Boolean(shown?.is_sim))}</dd></div>))}
          </dl>
        </Card>
        </div>
      </div>
    </>
  );
}
