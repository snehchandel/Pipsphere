import { Check, Cpu, Laptop, Loader2, Mic, RefreshCw, ShieldCheck, Smartphone, Sparkles } from "lucide-react";
import type { ReactNode } from "react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive } from "../api/live";
import { updatesApi } from "../api/updates";
import type { MicLevel, MicOption, SetupStatus } from "../api/types";
import { cn } from "../lib/utils";
import { ConnectionCard } from "./DeviceCards";
import { PhoneWizard, PipWizard } from "./wizards";
import { PipMark } from "./PipMark";
import { Button } from "./ui/button";
import { Input, Label, Select } from "./ui/primitives";

/* First run: a few short steps, each one sentence of why plus one thing to do, every one skippable. Big downloads
   run in the background. It can be run again from Settings. */

type StepId = "welcome" | "how" | "name" | "mic" | "ai" | "pip" | "phone" | "kimi" | "updates" | "done";

function Shell({ step, total, title, why, children, onBack, onNext, nextLabel = "Next", nextDisabled, skip }: {
  step: number; total: number; title: string; why: string; children?: ReactNode; onBack?: () => void; onNext: () => void;
  nextLabel?: string; nextDisabled?: boolean; skip?: () => void;
}) {
  return (
    <div className="flex min-h-[460px] flex-col">
      <div className="mb-6 flex gap-1" aria-label={`Step ${step} of ${total}`}>
        {Array.from({ length: total }, (_, i) => <span key={i} className={cn("h-1.5 flex-1 rounded-full", i < step ? "bg-accent" : "bg-paper-2")} />)}
      </div>
      <h2 className="text-2xl font-bold">{title}</h2>
      <p className="mt-1 text-sm text-muted">{why}</p>
      <div className="mt-5 flex-1">{children}</div>
      <div className="mt-6 flex items-center gap-2">
        {onBack && <Button variant="ghost" onClick={onBack}>Back</Button>}
        {skip && <Button variant="ghost" className="ml-auto" onClick={skip}>Skip</Button>}
        <Button variant="primary" size="lg" className={skip ? "" : "ml-auto"} disabled={nextDisabled} onClick={onNext}>{nextLabel}</Button>
      </div>
    </div>
  );
}

export function Onboarding({ onFinish }: { onFinish: () => void }) {
  const { run } = useLive();
  const [st, setSt] = useState<SetupStatus | null>(null);
  const [with_, setWith] = useState<string[]>(["pc"]);
  const [name, setName] = useState("");
  const [mics, setMics] = useState<MicOption[]>([]);
  const [mic, setMic] = useState("");
  const [level, setLevel] = useState<MicLevel | "busy" | null>(null);
  const [phone, setPhone] = useState(false);
  const [pipWiz, setPipWiz] = useState(false);
  const [i, setI] = useState(0);

  const load = useCallback(() => {
    void api.setup().then((s) => {
      setSt(s);
      setName((n) => n || s.my_name);
      if (s.record_with.length) setWith((w) => (w.length === 1 && w[0] === "pc" ? s.record_with : w));
    }).catch(() => undefined);
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { // AI download progress, PIP plugged in: keep the status fresh while the wizard is open
    const t = window.setInterval(load, 3000);
    return () => window.clearInterval(t);
  }, [load]);
  useEffect(() => {
    void api.recordingSources().then((s) => { setMics(s.microphones); setMic(s.microphones.find((m) => m.default)?.id ?? ""); }).catch(() => undefined);
  }, []);

  const steps: StepId[] = ["welcome", "how", "name", ...(with_.includes("pc") ? ["mic" as const] : []), "ai",
    ...(with_.includes("pip") ? ["pip" as const] : []), ...(with_.includes("phone") ? ["phone" as const] : []), "kimi", "updates", "done"];
  const id = steps[Math.min(i, steps.length - 1)];
  const next = () => setI((x) => Math.min(steps.length - 1, x + 1));
  const back = i > 0 ? () => setI((x) => x - 1) : undefined;
  const finish = async () => { await run(() => api.saveSetup(true, with_)); onFinish(); };
  const common = { step: i + 1, total: steps.length, onBack: back };
  const toggle = (k: string) => setWith((w) => (w.includes(k) ? w.filter((x) => x !== k) : [...w, k]));
  const ai = st?.local_ai;

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-paper/95 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="Set up PIP">
      <div className="mx-auto my-10 w-[min(94vw,640px)] rounded-2xl bg-surface p-8 shadow-2xl">
        {id === "welcome" && (
          <Shell {...common} title="Welcome to PIP" why="Your desk companion: one step at a time for focus, and a memory for your meetings."
            onNext={next} nextLabel="Let's set it up" skip={() => void finish()}>
            <div className="flex items-center gap-4"><PipMark size={64} />
              <ul className="space-y-2 text-sm">
                <li className="flex gap-2"><ShieldCheck size={18} className="shrink-0 text-ok" aria-hidden /> Meetings are recorded, transcribed and summarised on this PC. Nothing leaves it unless you choose to.</li>
                <li className="flex gap-2"><Mic size={18} className="shrink-0 text-ok" aria-hidden /> Record with the PIP board, this PC's microphone, or your phone.</li>
                <li className="flex gap-2"><Sparkles size={18} className="shrink-0 text-ok" aria-hidden /> Get the summary, decisions and your action items - ready for your calendar.</li>
              </ul></div>
            <p className="mt-6 text-xs text-muted">About 3 minutes. Every step can be skipped and changed later in Settings.</p>
          </Shell>)}

        {id === "how" && (
          <Shell {...common} title="How will you record meetings?" why="Pick all that apply. You can always use the others too." onNext={next} nextDisabled={with_.length === 0}>
            <div className="grid gap-2">
              {([["pc", "This PC", Laptop, "Its microphone, a headset or a USB microphone - and the sound of calls (Teams, Zoom, Meet)."],
                ["pip", "The PIP board", Mic, "PIP on your desk records the room. Plug it in with the USB cable once."],
                ["phone", "My phone", Smartphone, "iPhone or Android, on the same Wi-Fi. No app to install."]] as const).map(([k, label, Icon, hint]) => (
                <button key={k} type="button" role="checkbox" aria-checked={with_.includes(k)} onClick={() => toggle(k)}
                  className={cn("flex items-start gap-3 rounded-2xl border px-4 py-3 text-left", with_.includes(k) ? "border-ink bg-surface" : "border-line bg-surface/50 hover:bg-surface")}>
                  <Icon size={20} className="mt-0.5 shrink-0" aria-hidden />
                  <span className="flex-1"><span className="block font-semibold">{label}</span><span className="text-sm text-muted">{hint}</span></span>
                  <span className={cn("mt-1 flex h-5 w-5 items-center justify-center rounded-md border", with_.includes(k) ? "border-accent bg-accent text-on-accent" : "border-line")}>
                    {with_.includes(k) && <Check size={14} />}</span>
                </button>))}
            </div>
          </Shell>)}

        {id === "name" && (
          <Shell {...common} title="What's your name?" why="So PIP knows which action items in a meeting are yours (it puts those first and on your calendar)."
            onNext={async () => { if (name.trim()) await run(() => api.setMeetingSettings({ my_name: name.trim() })); next(); }} skip={next}>
            <Label htmlFor="ob-name">Your name, as people say it in meetings</Label>
            <Input id="ob-name" value={name} placeholder="e.g. Alex" onChange={(e) => setName(e.target.value)} autoFocus />
          </Shell>)}

        {id === "mic" && (
          <Shell {...common} title="Check your microphone" why="Pick the one you'll use in meetings and say a few words." onNext={next} skip={next}>
            {mics.length === 0 ? <p className="text-sm text-danger">Windows doesn't list a microphone. Plug one in - you can do this later.</p> : (
              <div className="space-y-3">
                <div className="flex gap-2">
                  <Select aria-label="Microphone" value={mic} onChange={(e) => { setMic(e.target.value); setLevel(null); }}>
                    {mics.map((m) => <option key={m.id} value={m.id}>{m.name}{m.default ? " (Windows default)" : ""}</option>)}</Select>
                  <Button onClick={async () => { setLevel("busy"); const r = await run(() => api.micLevel(mic || null)); setLevel(r ?? null); }} disabled={level === "busy"}>
                    {level === "busy" ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Mic size={14} aria-hidden />} Test</Button>
                </div>
                {level === "busy" && <p className="text-sm text-muted">Listening - say something…</p>}
                {level && level !== "busy" && <p role="status" className={cn("text-sm", level.verdict === "good" ? "text-ok" : "text-danger")}>
                  {level.verdict === "good" ? "Sounds good." : level.verdict === "quiet" ? "A bit quiet - move closer or turn it up in Windows › Sound." : "Nothing heard. Is it muted? Try another one."}</p>}
                {mics.find((m) => m.id === mic)?.bluetooth && <p className="text-xs text-muted">This looks like a Bluetooth headset: its microphone records at phone-call quality. The PC's own microphone usually sounds better.</p>}
              </div>)}
          </Shell>)}

        {id === "ai" && (
          <Shell {...common} title="The AI on this PC" why="It writes your meeting summaries without sending anything away. It's free and runs on your graphics card."
            onNext={next} skip={next}>
            {!ai ? <Loader2 className="animate-spin" aria-hidden /> : !ai.running ? (
              <div className="space-y-2 text-sm">
                <p>PIP uses <b>Ollama</b> for this. It isn't running on this PC yet.</p>
                <ol className="list-decimal space-y-1 pl-5 text-muted">
                  <li>Download it from <a className="underline" href="https://ollama.com/download" target="_blank" rel="noreferrer">ollama.com/download</a> and install it.</li>
                  <li>Come back here - PIP finds it by itself.</li>
                </ol>
                <p className="text-xs text-muted">Without it, meetings are still recorded and transcribed. Summaries can use Kimi instead (Settings › Meetings).</p>
              </div>
            ) : ai.model_ready ? (
              <p className="flex items-center gap-2 text-sm text-ok"><Check size={16} aria-hidden /> Ready: {ai.model}.</p>
            ) : ai.pull.active ? (
              <p className="flex items-center gap-2 text-sm"><Loader2 size={14} className="animate-spin" aria-hidden /> Downloading {ai.pull.model}… {ai.pull.status}
                <span className="text-muted">- you can go on, it carries on in the background.</span></p>
            ) : (
              <div className="space-y-2 text-sm">
                <p>Ollama is running. PIP needs its summary model, <b>{ai.model}</b> (about 5 GB).</p>
                <Button variant="primary" onClick={() => void run(() => api.pullLocalModel(ai.model, true)).then(load)}><Cpu size={14} aria-hidden /> Download it</Button>
                {ai.pull.error && <p className="text-danger">{ai.pull.error}</p>}
              </div>
            )}
            <p className="mt-4 text-xs text-muted">The speech model that turns recordings into text downloads once, with the first meeting (a few minutes).</p>
          </Shell>)}

        {id === "pip" && (
          <Shell {...common} title="Connect the PIP board" why="Plug PIP into this PC with the USB cable once - that pairs it. Then it can use Wi-Fi."
            onNext={next} skip={next}>
            <p className={cn("mb-3 flex items-center gap-2 text-sm", st?.pip.connected ? "text-ok" : "text-muted")}>
              {st?.pip.connected ? <><Check size={16} aria-hidden /> PIP is connected ({st.pip.transport === "USB_HARDWARE" ? "USB cable" : st.pip.transport.toLowerCase()}).</>
                : <><Loader2 size={14} className="animate-spin" aria-hidden /> Waiting for PIP… plug it in with a USB-C data cable.</>}</p>
            {st?.pip.connected && <ConnectionCard />}
            <p className="mt-3 text-sm text-muted">No cable at hand? <button className="font-semibold text-ink underline" onClick={() => setPipWiz(true)}>Connect
              PIP over Wi-Fi step by step</button> (with your phone, the router's WPS button, or a code).</p>
            {pipWiz && <PipWizard open onOpenChange={setPipWiz} onDone={load} />}
          </Shell>)}

        {id === "phone" && (
          <Shell {...common} title="Connect your phone" why="Scan a QR code with the phone's camera. Your phone and this PC need to be on the same Wi-Fi."
            onNext={next} skip={next}>
            <Button variant="primary" onClick={() => setPhone(true)}><Smartphone size={14} aria-hidden /> Show the QR code</Button>
            {(st?.apps ?? 0) > 0 && <p className="mt-3 flex items-center gap-2 text-sm text-ok"><Check size={16} aria-hidden /> A phone or app is connected.</p>}
            {phone && <PhoneWizard open onOpenChange={setPhone} onDone={load} />}
          </Shell>)}

        {id === "kimi" && (
          <Shell {...common} title="Planning with Kimi (optional)" why="For brain dumps: Kimi turns what you say into one focus task with small steps. It needs a Moonshot API key."
            onNext={next} skip={next}>
            {st?.kimi_key ? <p className="flex items-center gap-2 text-sm text-ok"><Check size={16} aria-hidden /> A Kimi key is set.</p> : (
              <p className="text-sm text-muted">Add your key later in <b>Settings › Kimi</b> (it's stored in Windows' credential manager). Meetings work without it.</p>)}
          </Shell>)}

        {id === "updates" && (
          <Shell {...common} title="Keep PIP up to date?" why="New versions fix problems and add features. PIP can install them by itself."
            onNext={async () => { await run(() => updatesApi.setPrefs({ check: true, auto: true })); next(); }} nextLabel="Yes, install updates"
            skip={async () => { await run(() => updatesApi.setPrefs({ check: true, auto: false })); next(); }}>
            <ul className="space-y-2 text-sm">
              <li className="flex gap-2"><RefreshCw size={16} className="mt-0.5 shrink-0" aria-hidden /> Only when nothing is going on: never during a recording, a focus session or a transcription.</li>
              <li className="flex gap-2"><ShieldCheck size={16} className="mt-0.5 shrink-0 text-ok" aria-hidden /> Only versions signed by PIP's makers, checked before they run. Your data stays as it is.</li>
            </ul>
            <p className="mt-4 text-xs text-muted">Skip, and PIP tells you about new versions and asks first. Change it any time in Settings › Updates &amp; help.</p>
          </Shell>)}

        {id === "done" && (
          <Shell {...common} title="You're set" why="Here's how to start." onNext={() => void finish()} nextLabel="Open PIP">
            <ul className="space-y-2 text-sm">
              {with_.includes("pc") && <li className="flex gap-2"><Laptop size={16} className="mt-0.5 shrink-0" aria-hidden /> <span><b>Meetings › Record a meeting</b> - or the PIP icon in the tray: <i>Record a meeting</i>.</span></li>}
              {with_.includes("pip") && <li className="flex gap-2"><Mic size={16} className="mt-0.5 shrink-0" aria-hidden /> <span>On PIP: <b>hold KEY</b>, pick <b>Meeting</b>, hold KEY again to start.</span></li>}
              {with_.includes("phone") && <li className="flex gap-2"><Smartphone size={16} className="mt-0.5 shrink-0" aria-hidden /> <span>On your phone: open the PIP page you connected and tap <b>Start recording</b>.</span></li>}
              <li className="flex gap-2"><Sparkles size={16} className="mt-0.5 shrink-0" aria-hidden /> <span>Afterwards: the meeting appears in <b>Meetings</b> with its summary, action items and a searchable transcript.</span></li>
            </ul>
          </Shell>)}
      </div>
    </div>
  );
}
