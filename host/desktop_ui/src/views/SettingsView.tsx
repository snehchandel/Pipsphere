import { Bot, Bug, Lightbulb, CalendarDays, Cpu, CloudSun, Download, Link2, Mic, Monitor, Moon, RefreshCw, Settings2, ShieldCheck, Sun, Users } from "lucide-react";
import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive, usePip } from "../api/live";
import type { Settings } from "../api/types";
import { AiUsageCard } from "../components/AiUsageCard";
import { DaySummarySettingsCard } from "../components/DaySummarySettingsCard";
import { ConnectionsPanel } from "../components/ConnectedApps";
import { AwayCard, ConnectionCard, FirmwareCard, WakeWordCard } from "../components/DeviceCards";
import { RecordingsFolderCard } from "../components/RecordingsFolderCard";
import { ApiKeyCard, GpuSpeechCard, MeetingAiCard, SpeechCard, VocabularyCard } from "../components/SettingsCards";
import { TemplatesCard } from "../components/TemplatesCard";
import { WeatherCard } from "../components/WeatherCard";
import { CalendarAccountsCard } from "../components/CalendarAccounts";
import { CalendarWizard } from "../components/CalendarWizard";
import { ErrorReportCard } from "../components/ErrorReport";
import { UpdatesCard } from "../components/UpdatesCard";
import { openErrorReport } from "../api/updates";
import { AwayWizard, PipWizard } from "../components/wizards";
import { Button } from "../components/ui/button";
import { Card, CardTitle } from "../components/ui/primitives";
import { useTheme } from "../lib/theme";
import type { ThemePref } from "../lib/theme";
import { cn } from "../lib/utils";
import { OS, PC } from "../lib/platform";

/* Settings, one topic at a time: a short list of sections on the left, that section's cards on the right. */

type Sec = "general" | "meetings" | "speech" | "ai" | "connections" | "calendars" | "pip" | "weather" | "updates";

const SECTIONS: { id: Sec; label: string; icon: typeof Users; hint: string }[] = [
  { id: "general", label: "General", icon: Settings2, hint: `Setup, privacy, this ${PC}` },
  { id: "meetings", label: "Meetings", icon: Users, hint: "Summaries, formats, where recordings go" },
  { id: "speech", label: "Voice & speech", icon: Mic, hint: "Speech-to-text, voices, your words" },
  { id: "ai", label: "AI planning", icon: Bot, hint: "Kimi key, usage and budget" },
  { id: "connections", label: "Apps & phones", icon: Link2, hint: "Record from a phone, connect apps and AI assistants" },
  { id: "calendars", label: "Calendars", icon: CalendarDays, hint: "Google, Outlook, iCloud or any calendar link" },
  { id: "pip", label: "PIP board", icon: Cpu, hint: "Wi-Fi, away from home, firmware, wake word" },
  { id: "weather", label: "Weather", icon: CloudSun, hint: "Your location" },
  { id: "updates", label: "Updates & help", icon: RefreshCw, hint: "New versions of Pipsphere, error reports" },
];

function Section({ title, hint, children }: { title: string; hint: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="min-w-0">
      <h1 className="page-title">{title}</h1>
      <p className="mb-5 mt-1 text-sm text-muted">{hint}</p>
      <div className="grid gap-5 xl:grid-cols-2">{children}</div>
    </section>
  );
}

const THEMES: { id: ThemePref; label: string; icon: typeof Users }[] = [
  { id: "system", label: `Like ${OS}`, icon: Monitor },
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
];

/* Light = Zinc + Indigo, dark = Zinc night (docs/BRAND.md). Kept on this PC only. */
function AppearanceCard() {
  const [pref, setPref] = useTheme();
  return (
    <Card aria-label="Appearance">
      <CardTitle>Appearance</CardTitle>
      <div role="radiogroup" aria-label="Colour theme" className="inline-flex rounded-control bg-paper-2 p-0.5">
        {THEMES.map((t) => (
          <button key={t.id} type="button" role="radio" aria-checked={pref === t.id} onClick={() => setPref(t.id)}
            className={cn("flex items-center gap-1.5 rounded-row px-3.5 py-1.5 text-sm font-semibold",
              pref === t.id ? "bg-surface text-ink" : "text-ink-2 hover:text-ink")}>
            <t.icon size={18} aria-hidden /> {t.label}</button>
        ))}
      </div>
      <p className="mt-3 text-sm text-muted">Light is a light sidebar and white panels with dark type. Dark turns both black with light type. Today keeps its red mark in both.</p>
    </Card>
  );
}

export default function SettingsView() {
  const { health, run, refresh } = useLive();
  const pip = usePip();
  const [params, setParams] = useSearchParams();
  const sec = (SECTIONS.some((x) => x.id === params.get("section")) ? params.get("section") : "general") as Sec;
  const [s, setS] = useState<Settings | null>(null);
  const [diag, setDiag] = useState<Record<string, unknown> | null>(null);
  const [wiz, setWiz] = useState<"" | "pip" | "away" | "cal">("");
  const [calKey, setCalKey] = useState(0);  // bumped when the calendar wizard closes: the list reloads
  useEffect(() => {
    void api.settings().then(setS).catch(() => undefined);
    if (pip.known) void api.diagnostics().then((d) => setDiag(d.diag)).catch(() => undefined);
  }, [health?.link_state, pip.known]);
  const update = (next: Settings) => { setS(next); void refresh(); };
  const exportJson = async () => {
    const data = await run(() => api.exportDiagnostics());
    if (!data) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `pip-diagnostics-${new Date().toISOString().slice(0, 19).replaceAll(":", "")}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };
  const cur = SECTIONS.find((x) => x.id === sec) ?? SECTIONS[0];
  return (
    <div className="grid gap-6 md:grid-cols-[210px_minmax(0,1fr)]">
      <nav aria-label="Settings sections" className="md:sticky md:top-5 md:self-start">
        <p className="mb-2 px-3 text-xs font-semibold text-muted">Settings</p>
        <ul className="flex gap-1 overflow-x-auto md:flex-col">
          {SECTIONS.filter((x) => x.id !== "pip" || pip.known || sec === "pip").map((x) => (
            <li key={x.id}><button type="button" aria-current={x.id === sec ? "page" : undefined}
              onClick={() => setParams(x.id === "general" ? {} : { section: x.id }, { replace: true })}
              className={cn("flex w-full shrink-0 items-center gap-2.5 rounded-xl px-3 py-2 text-left text-sm font-semibold",
                x.id === sec ? "bg-accent-soft text-accent-ink" : "text-ink-2 hover:bg-paper-2")}>
              <x.icon size={18} aria-hidden /> {x.label}</button></li>))}
        </ul>
      </nav>

      {!s ? <p className="text-sm text-muted">Loading…</p> : (
        <Section title={cur.label} hint={cur.hint}>
          {sec === "general" && <>
            <Card aria-label="System">
              <CardTitle>This {PC}</CardTitle>
              <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
                <dt className="text-muted">Timezone</dt><dd>{s.timezone}</dd>
                <dt className="text-muted">App address</dt><dd className="tabular">http://127.0.0.1:{s.host_port}</dd>
                {pip.known && <><dt className="text-muted">PIP board</dt><dd>{health?.device_transport === "USB_HARDWARE" ? "Connected by USB"
                  : health?.device_transport === "SIMULATOR" ? "Simulator" : health?.link_state === "TETHERED" ? "Connected over Wi-Fi" : "Not connected right now"}</dd></>}
              </dl>
              <div className="mt-4 flex items-start gap-2 rounded-xl bg-paper-2 p-3 text-sm">
                <ShieldCheck size={20} className="mt-0.5 shrink-0 text-ok" aria-hidden />
                <p><span className="font-semibold">Privacy: </span>{s.privacy} Transcripts are never written to logs.</p>
              </div>
              {s.missed_alarms.length > 0 && <p className="mt-3 text-sm text-muted">
                {s.missed_alarms.length} alarm(s) passed while the app was closed — they were not rung late.</p>}
              <Button size="sm" className="mt-3" onClick={async () => { await run(() => api.saveSetup(false)); window.dispatchEvent(new Event("pip:setup")); }}>
                Run the setup again</Button>
            </Card>
            <AppearanceCard />
            {!pip.known && <Card aria-label="PIP board">
              <CardTitle>Have a PIP board?</CardTitle>
              <p className="text-sm text-muted">Optional: a small desk display and room microphone you build yourself from an ESP32-S3 board.
                Everything in Pipsphere works without it.</p>
              <Button size="sm" className="mt-3" onClick={() => setWiz("pip")}><Cpu size={16} aria-hidden /> Connect a PIP board</Button>
            </Card>}
            <Card aria-label="Help">
              <CardTitle>Getting help</CardTitle>
              <p className="text-sm text-muted">Something not working? Export a report and send it with a description of what happened.
                It contains settings and logs, never your transcripts or keys.</p>
              <div className="mt-3 flex flex-wrap gap-2">
                <Button size="sm" variant="secondary" onClick={() => openErrorReport()}><Bug size={16} aria-hidden /> Send error report</Button>
                <Button size="sm" onClick={() => openErrorReport("", "idea")}><Lightbulb size={16} aria-hidden /> Suggest an idea</Button>
                <Button size="sm" onClick={() => void exportJson()}><Download size={16} aria-hidden /> Export a report</Button>
              </div>
            </Card>
          </>}
          {sec === "meetings" && <><MeetingAiCard /><TemplatesCard /><RecordingsFolderCard /><VocabularyCard /></>}
          {sec === "speech" && <><SpeechCard s={s} onChange={update} /><DaySummarySettingsCard /><GpuSpeechCard /></>}
          {sec === "ai" && <><ApiKeyCard s={s} onChange={update} /><AiUsageCard /></>}
          {sec === "connections" && <div className="xl:col-span-2"><ConnectionsPanel /></div>}
          {sec === "calendars" && <CalendarAccountsCard onConnect={() => setWiz("cal")} reloadKey={calKey} />}
          {sec === "pip" && (pip.known ? <>
            <ConnectionCard />
            <AwayCard onGuide={() => setWiz("away")} />
            <FirmwareCard />
            <WakeWordCard />
            <Card aria-label="Device diagnostics">
              <CardTitle aside={<Button size="sm" onClick={() => void exportJson()}><Download size={16} aria-hidden /> Export JSON</Button>}>
                Device report</CardTitle>
              <details className="text-sm"><summary className="cursor-pointer text-muted">For troubleshooting: everything PIP reports</summary>
                <pre className="mt-2 max-h-80 overflow-auto rounded-xl bg-ink p-3 text-xs leading-relaxed text-paper">
                  {diag ? JSON.stringify(diag, null, 2) : "No device report yet — PIP is not connected."}</pre></details>
            </Card>
          </> : (
            <Card aria-label="Connect a PIP" className="xl:col-span-2">
              <CardTitle>No PIP connected yet</CardTitle>
              <p className="text-sm text-muted">PIP is an optional desk companion you build yourself from an ESP32-S3 board: one focus step at a time on its screen, a room microphone for
                meetings, alarms that ring even when the {PC} is off. Everything else in this app works without it.</p>
              <Button variant="secondary" className="mt-3" onClick={() => setWiz("pip")}><Cpu size={16} aria-hidden /> Connect a PIP</Button>
            </Card>))}
          {sec === "weather" && <WeatherCard />}
          {sec === "updates" && <><UpdatesCard /><ErrorReportCard /></>}
        </Section>
      )}
      {wiz === "pip" && <PipWizard open onOpenChange={(o) => { if (!o) setWiz(""); }} onDone={() => void refresh()} />}
      {wiz === "away" && <AwayWizard open onOpenChange={(o) => { if (!o) setWiz(""); }} />}
      {wiz === "cal" && <CalendarWizard open onOpenChange={(o) => { if (!o) { setWiz(""); setCalKey((k) => k + 1); } }} />}
    </div>
  );
}
