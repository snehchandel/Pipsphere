import { CalendarDays, Check, ChevronRight, Cpu, Laptop, Loader2, Mic, ShieldCheck, Smartphone, Sparkles } from "lucide-react";
import type { ReactNode } from "react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import { updatesApi } from "../api/updates";
import type { MicLevel, MicOption, SetupStatus } from "../api/types";
import { cn } from "../lib/utils";
import { CalendarWizard } from "./CalendarWizard";
import { VoiceOffer } from "./VoiceOffer";
import { PhoneWizard, PipWizard } from "./wizards";
import { PipMark } from "./PipMark";
import { Button } from "./ui/button";
import { Checkbox } from "./ui/controls";
import { Input, Label, Select } from "./ui/primitives";
import { IS_MAC, OS, PC, SOUND_SETTINGS, TRAY } from "../lib/platform";

/* First run (ADR-077): four short screens that get someone to their first recording, every one skippable. Whatever not
   everyone needs - a calendar, a phone, one's own PIP board - is a link on the last screen, never a step. */

const TOTAL = 4;

function Shell({ step, title, why, children, onBack, onNext, nextLabel = "Next", skip }: {
  step: number; title: string; why: string; children?: ReactNode; onBack?: () => void; onNext: () => void;
  nextLabel?: string; skip?: () => void;
}) {
  return (
    <div className="flex min-h-[420px] flex-col">
      <div className="mb-6 flex gap-1" role="img" aria-label={`Step ${step} of ${TOTAL}`}>
        {Array.from({ length: TOTAL }, (_, i) => <span key={i} className={cn("h-1.5 flex-1 rounded-full", i < step ? "bg-accent" : "bg-paper-2")} />)}
      </div>
      <h2 className="text-2xl font-bold">{title}</h2>
      <p className="mt-1 text-sm text-muted">{why}</p>
      <div className="mt-5 flex-1">{children}</div>
      <div className="mt-6 flex items-center gap-2">
        {onBack && <Button variant="ghost" onClick={onBack}>Back</Button>}
        {skip && <Button variant="ghost" className="ml-auto" onClick={skip}>Skip</Button>}
        <Button variant="primary" size="lg" className={skip ? "" : "ml-auto"} onClick={onNext}>{nextLabel}</Button>
      </div>
    </div>
  );
}

function Extra({ icon, title, hint, done, onClick }: { icon: ReactNode; title: string; hint: string; done?: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick}
      className="flex w-full items-center gap-3 rounded-row border border-line px-3 py-2 text-left hover:bg-paper-2">
      <span className="shrink-0" aria-hidden>{icon}</span>
      <span className="min-w-0 flex-1"><span className="block text-sm font-semibold">{title}</span>
        <span className="block text-xs text-muted">{hint}</span></span>
      {done ? <span className="flex items-center gap-1 text-xs font-semibold text-ok"><Check size={16} aria-hidden /> Connected</span>
        : <ChevronRight size={18} className="shrink-0 text-muted" aria-hidden />}
    </button>
  );
}

export function Onboarding({ onFinish }: { onFinish: () => void }) {
  const { run } = useLive();
  const [st, setSt] = useState<SetupStatus | null>(null);
  const [name, setName] = useState("");
  const [mics, setMics] = useState<MicOption[] | null>(null);
  const [mic, setMic] = useState("");
  const [level, setLevel] = useState<MicLevel | "busy" | null>(null);
  const [autoUpdate, setAutoUpdate] = useState(false);
  const [wiz, setWiz] = useState<"" | "calendar" | "phone" | "pip">("");
  const [i, setI] = useState(0);

  const load = useCallback(() => {
    void api.setup().then((s) => { setSt(s); setName((n) => n || s.my_name); }).catch(() => undefined);
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { // AI download progress, a phone or board that connects: fresh while the wizard is open
    const t = window.setInterval(load, 3000);
    return () => window.clearInterval(t);
  }, [load]);
  const findMics = useCallback(() => {
    void api.recordingSources().then((s) => { setMics(s.microphones); setMic(s.microphones.find((m) => m.default)?.id ?? s.microphones[0]?.id ?? ""); })
      .catch(() => setMics([]));
  }, []);
  useEffect(() => { findMics(); }, [findMics]);

  const next = () => setI((x) => x + 1);
  const back = () => setI((x) => x - 1);
  const phoneOn = (st?.apps ?? 0) > 0;
  const finish = async (chosen: boolean) => {
    if (chosen) await run(() => updatesApi.setPrefs({ check: true, auto: autoUpdate }));
    await run(() => api.saveSetup(true, ["pc", ...(phoneOn ? ["phone"] : []), ...(st?.pip.connected ? ["pip"] : [])]));
    onFinish();
  };
  const ai = st?.local_ai;

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-paper/95 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="Set up Pipsphere">
      <div className="mx-auto my-10 w-[min(94vw,640px)] rounded-2xl bg-surface p-8 shadow-2xl">
        {i === 0 && (
          <Shell step={1} title="Welcome to Pipsphere" why="A memory for your meetings, and one small step at a time for everything else."
            onNext={async () => { if (name.trim()) await run(() => api.setMeetingSettings({ my_name: name.trim() })); next(); }}
            skip={() => void finish(false)}>
            <div className="flex items-center gap-4"><PipMark size={64} />
              <ul className="space-y-2 text-sm">
                <li className="flex gap-2"><ShieldCheck size={20} className="shrink-0 text-ok" aria-hidden /> Meetings are recorded, written down and summarised on this {PC}. Nothing leaves it unless you choose to.</li>
                <li className="flex gap-2"><Mic size={20} className="shrink-0 text-ok" aria-hidden /> <span>Transcription understands <b>English only</b> for now.</span></li>
              </ul></div>
            <div className="mt-6">
              <Label htmlFor="ob-name">Your name, as people say it in meetings (optional)</Label>
              <Input id="ob-name" value={name} placeholder="e.g. Alex" onChange={(e) => setName(e.target.value)} />
              <p className="mt-1.5 text-xs text-muted">So Pipsphere knows which action items are yours.</p>
            </div>
          </Shell>)}

        {i === 1 && (
          <Shell step={2} title="Check your microphone" why={`Pick the one you'll use and say a few words. Calls in Teams, Zoom or Meet are recorded from this ${PC}'s sound.`}
            onBack={back} onNext={next}>
            {mics === null ? <Loader2 className="animate-spin" aria-hidden /> : mics.length === 0 ? (
              <div className="space-y-3 text-sm">
                <p className="text-danger">No microphone found. Plug one in{IS_MAC && <>, or allow Pipsphere in System Settings › Privacy &amp; Security › Microphone</>}. You can also do this later.</p>
                <Button size="sm" onClick={findMics}>Look again</Button>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="flex gap-2">
                  <Select aria-label="Microphone" value={mic} onChange={(e) => { setMic(e.target.value); setLevel(null); }}>
                    {mics.map((m) => <option key={m.id} value={m.id}>{m.name}{m.default ? ` (${OS} default)` : ""}</option>)}</Select>
                  <Button onClick={async () => { setLevel("busy"); const r = await run(() => api.micLevel(mic || null)); setLevel(r ?? null); }} disabled={level === "busy"}>
                    {level === "busy" ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Mic size={16} aria-hidden />} Test</Button>
                </div>
                {level === "busy" && <p className="text-sm text-muted">Listening - say something…</p>}
                {level && level !== "busy" && <p role="status" className={cn("text-sm", level.verdict === "good" ? "text-ok" : "text-danger")}>
                  {level.verdict === "good" ? "Sounds good." : level.verdict === "quiet" ? `A bit quiet - move closer or turn it up in ${SOUND_SETTINGS}.` : "Nothing heard. Is it muted? Try another one."}</p>}
                {mics.find((m) => m.id === mic)?.bluetooth && <p className="text-xs text-muted">This looks like a Bluetooth headset: its microphone records at phone-call quality. The {PC}'s own microphone usually sounds better.</p>}
              </div>)}
          </Shell>)}

        {i === 2 && (
          <Shell step={3} title="Meeting notes, written for you" why={`A free AI on this ${PC} writes the summary, decisions and action items. Nothing is sent away.`}
            onBack={back} onNext={next} nextLabel={ai?.model_ready || ai?.pull.active ? "Next" : "Do this later"}>
            {!ai ? <Loader2 className="animate-spin" aria-hidden /> : !ai.running ? (
              <div className="space-y-2 text-sm">
                <p>Pipsphere uses <b>Ollama</b> for this. It isn't running on this {PC} yet.</p>
                <ol className="list-decimal space-y-1 pl-5 text-muted">
                  <li>Download it from <a className="underline" href="https://ollama.com/download" target="_blank" rel="noreferrer">ollama.com/download</a> and install it.</li>
                  <li>Come back here - Pipsphere finds it by itself.</li>
                </ol>
                <p className="text-xs text-muted">Without it, meetings are still recorded and written down.</p>
              </div>
            ) : ai.model_ready ? (
              <p className="flex items-center gap-2 text-sm text-ok"><Check size={18} aria-hidden /> Ready: {ai.model}.</p>
            ) : ai.pull.active ? (
              <p className="flex items-center gap-2 text-sm"><Loader2 size={16} className="animate-spin" aria-hidden /> Downloading {ai.pull.model}… {ai.pull.status}
                <span className="text-muted">- you can go on, it carries on in the background.</span></p>
            ) : (
              <div className="space-y-2 text-sm">
                <p>Ollama is running. Pipsphere needs its summary model, <b>{ai.model}</b> (about 5 GB).</p>
                <Button variant="primary" onClick={() => void run(() => api.pullLocalModel(ai.model, true)).then(load)}><Cpu size={16} aria-hidden /> Download it</Button>
                {ai.pull.error && <p className="text-danger">{ai.pull.error}</p>}
              </div>
            )}
            <p className="mt-4 text-xs text-muted">The speech model that turns recordings into text (English) downloads once, with the first meeting.</p>
          </Shell>)}

        {i === 3 && (
          <Shell step={4} title="You're set" why="Here's how to start." onBack={back} onNext={() => void finish(true)} nextLabel="Open Pipsphere">
            <ul className="space-y-2 text-sm">
              <li className="flex gap-2"><Laptop size={18} className="mt-0.5 shrink-0" aria-hidden /> <span><b>Meetings › New recording</b>, or the Pipsphere icon in the {TRAY}.</span></li>
              <li className="flex gap-2"><Sparkles size={18} className="mt-0.5 shrink-0" aria-hidden /> <span>Afterwards it appears in <b>Meetings</b> with a searchable transcript. Press <b>Generate note</b> for the summary.</span></li>
            </ul>
            <p className="mb-2 mt-5 text-xs font-semibold text-ink">Optional: everything above works without these. Also in Settings, any time.</p>
            <div className="space-y-1.5">
              <Extra icon={<CalendarDays size={20} />} title="Show my calendar" hint="Google, Outlook or iCloud" onClick={() => setWiz("calendar")} />
              <Extra icon={<Smartphone size={20} />} title="Record with my phone" hint="Scan a QR code, no app to install" done={phoneOn} onClick={() => setWiz("phone")} />
              <VoiceOffer keep why="Pipsphere reads your day summary aloud. With a PIP board, alarms and reminders are spoken too; without a voice they chime." />
              <Extra icon={<Cpu size={20} />} title="I have a PIP board" hint="An ESP32-S3 desk display you built yourself" done={st?.pip.connected} onClick={() => setWiz("pip")} />
            </div>
            <label className="mt-4 flex items-start gap-2 text-sm">
              <Checkbox checked={autoUpdate} onChange={(checked: boolean) => setAutoUpdate(checked)} />
              <span>Install updates automatically <span className="text-muted">- signed versions only, never during a recording or a focus session. Otherwise Pipsphere asks first.</span></span></label>
          </Shell>)}
      </div>
      {wiz === "calendar" && <CalendarWizard open onOpenChange={(o) => { if (!o) setWiz(""); }} />}
      {wiz === "phone" && <PhoneWizard open onOpenChange={(o) => { if (!o) setWiz(""); }} onDone={load} />}
      {wiz === "pip" && <PipWizard open onOpenChange={(o) => { if (!o) setWiz(""); }} onDone={load} />}
    </div>
  );
}
