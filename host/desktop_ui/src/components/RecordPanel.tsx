import { Bluetooth, Laptop, Loader2, Mic, Pause, Play, Smartphone, Square, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useLive, usePip } from "../api/live";
import type { MicLevel, RecordingSources } from "../api/types";
import { clock } from "../lib/meetingFormat";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";
import { Dialog } from "./ui/dialog";
import { Badge, Input, Label, Select } from "./ui/primitives";
import { Choice } from "./ui/wizard";
import { PhoneWizard } from "./wizards";
import { Checkbox } from "./ui/controls";
import { OS, PC, SOUND_SETTINGS } from "../lib/platform";

/* Recording a meeting: "New recording" asks where the sound comes from - this PC (any microphone, plus the PC's own
   sound for calls), PIP, or a phone - and the strip on top of Meetings shows a recording while it runs. Whatever
   records it, the PC transcribes and summarises. */

type Where = "pc" | "pip" | "phone";

export function Meter({ level, label }: { level: number; label: string }) {
  const pct = Math.min(100, Math.sqrt(Math.max(0, level)) * 260);
  return (
    <div className="flex items-center gap-2 text-xs text-muted">
      <span className="w-28 shrink-0">{label}</span>
      <div className="h-2 flex-1 overflow-hidden rounded-full bg-paper-2" role="meter" aria-label={`${label} level`}
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)}>
        <div className={cn("h-full rounded-full transition-[width] duration-150", pct > 92 ? "bg-danger" : "bg-ok")}
          style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

/** The recording on this PC (and phones streaming), shown above the meeting while it runs. */
export function RecordingStrip({ onOpen }: { onOpen: (id: string) => void }) {
  const { run, pcRec, streamsN } = useLive();
  const [busy, setBusy] = useState(false);
  const [streams, setStreams] = useState<RecordingSources["recording"]["streams"]>([]);
  useEffect(() => { void api.recording().then((r) => setStreams(r.streams)).catch(() => undefined); }, [streamsN]);
  const pcMeeting = pcRec.active && pcRec.kind !== "note"; // a voice note on this PC's mic shows on Notes
  if (!pcMeeting && streams.length === 0) return null;
  const stop = async () => {
    setBusy(true);
    const r = await run(() => api.stopRecording());
    setBusy(false);
    if (r) onOpen(r.meeting_id);
  };
  return (
    <div role="region" aria-label="Recording now" className="mb-3 space-y-2 rounded-2xl border border-danger-line bg-danger-soft px-4 py-3">
      {pcMeeting && <>
        <div className="flex flex-wrap items-center gap-4">
          <span className="flex items-center gap-2 text-sm font-semibold text-danger">
            <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-danger" aria-hidden />{pcRec.paused ? "Paused" : `Recording on this ${PC}`}</span>
          <span className="tabular text-2xl font-bold">{clock(pcRec.seconds ?? 0)}</span>
          <div className="min-w-56 flex-1 space-y-1">
            <Meter label="You (microphone)" level={pcRec.mic?.level ?? 0} />
            {pcRec.pc_sound?.on && <Meter label={`The call (${PC} sound)`} level={pcRec.pc_sound.level} />}
          </div>
          <div className="flex gap-2">
            <Button disabled={busy} onClick={() => void run(() => api.pauseRecording(!!pcRec.paused))}>
              {pcRec.paused ? <><Play size={16} aria-hidden /> Resume</> : <><Pause size={16} aria-hidden /> Pause</>}</Button>
            <Button variant="primary" disabled={busy} onClick={() => void stop()}>
              {busy ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Square size={16} aria-hidden />} Stop</Button>
          </div>
        </div>
        {pcRec.warning && <p role="alert" className="flex items-start gap-2 text-sm text-accent-ink">
          <TriangleAlert size={18} className="mt-0.5 shrink-0" aria-hidden /> {pcRec.warning}</p>}
        {pcRec.mic?.bluetooth && <p className="flex items-start gap-2 text-xs text-muted"><Bluetooth size={16} aria-hidden />
          A Bluetooth headset's microphone records at phone-call quality. The {PC}'s own microphone usually sounds better.</p>}
      </>}
      {streams.map((s) => (
        <p key={s.meeting_id} className="flex items-center gap-2 text-sm">
          <Smartphone size={16} aria-hidden /> <b>{s.name}</b> is recording · <span className="tabular">{clock(s.seconds)}</span>
          {s.paused && <Badge>paused</Badge>}{!s.connected && <Badge tone="accent">reconnecting</Badge>}
          <Button size="sm" variant="ghost" className="ml-auto" onClick={() => onOpen(s.meeting_id)}>Open</Button></p>))}
    </div>
  );
}

/** "New recording": choose where the sound comes from and start. */
export function NewRecordingDialog({ open, onOpenChange, onStarted, into }: {
  open: boolean; onOpenChange: (o: boolean) => void;
  onStarted?: (meetingId: string) => void; into?: string;  // the folder it goes into (its name)
}) {
  const { run } = useLive();
  const pip = usePip();
  const [where, setWhere] = useState<Where>("pc");
  const [src, setSrc] = useState<RecordingSources | null>(null);
  const [mic, setMic] = useState<string>("");
  const [pcSound, setPcSound] = useState(true);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState<MicLevel | "busy" | null>(null);
  const [phone, setPhone] = useState(false);
  const [savedMic, setSavedMic] = useState(false);
  const load = useCallback(() => {
    void api.recordingSources().then((s) => {
      setSrc(s);
      // start from the app's default microphone: PIP when it's the default and connected, else that PC mic
      if (s.default_now.kind === "pip") setWhere("pip");
      setMic((m) => m || (s.default_now.kind === "pc" ? s.default_now.id : "") || s.microphones.find((x) => x.default)?.id || "");
    }).catch(() => undefined);
  }, []);
  const saveDefault = async (value: string) => {
    const r = await run(() => api.setDefaultMic(value));
    if (!r) return;
    setSrc((s) => (s ? { ...s, default_mic: value } : s));
    setSavedMic(true);
    if (value === "pip") { if (src?.pip.connected) setWhere("pip"); }
    else { setWhere("pc"); if (value) setMic(value); }
  };
  const winDefault = src?.microphones.find((m) => m.default)?.name;
  useEffect(() => { if (open) load(); }, [open, load]);
  const chosen = src?.microphones.find((m) => m.id === mic);
  const start = async () => {
    setBusy(true);
    const r = await run(() => api.startRecording(mic || null, pcSound, title.trim()));
    setBusy(false);
    if (r) { if (r.meeting_id) onStarted?.(r.meeting_id); setTitle(""); setTest(null); onOpenChange(false); }
  };
  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange} title="New recording" description={`Whatever records it, this ${PC} transcribes and summarises it. Nothing leaves it. English only.`}>
        <div className="space-y-4">
          <div>
            <Label htmlFor="nr-default">Default microphone</Label>
            <Select id="nr-default" value={src?.default_mic ?? ""} disabled={!src}
              onChange={(e) => { setSavedMic(false); void saveDefault(e.target.value); }}>
              {pip.known && <option value="pip">PIP board{src && !src.pip.connected ? " (not connected now)" : ""}</option>}
              <option value="">{`${OS} default${winDefault ? ` (${winDefault})` : ""}`}</option>
              {(src?.microphones ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </Select>
            <p className="mt-1 text-xs text-muted" role={savedMic ? "status" : undefined}>
              {savedMic ? "Saved. " : ""}Notes' Record button and new recordings use it.
              {src?.default_mic === "pip" && ` When PIP isn't connected, ${winDefault ?? `this ${PC}'s microphone`} is used.`}</p>
          </div>
          <div role="radiogroup" aria-label="Record with" className="space-y-2">
            <Choice selected={where === "pc"} onClick={() => setWhere("pc")} icon={<Laptop size={22} />} title={`This ${PC}`}
              hint="Its microphone, a headset or a USB mic - and the sound of a call." />
            {pip.known && <Choice selected={where === "pip"} onClick={() => setWhere("pip")} icon={<Mic size={22} />} title="PIP board"
              hint={src?.pip.connected ? "Records the room on your desk." : "PIP isn't connected right now."} />}
            <Choice selected={where === "phone"} onClick={() => setWhere("phone")} icon={<Smartphone size={22} />} title="A phone"
              hint="iPhone or Android on the same Wi-Fi. No app needed." />
          </div>
          {where === "pc" && (src && src.microphones.length === 0
            ? <p className="text-sm text-danger">No microphone found. Plug one in, then <button className="underline" onClick={load}>look again</button>.</p>
            : <div className="space-y-3">
              <div><Label htmlFor="nr-mic">Microphone</Label>
                <div className="flex gap-2">
                  <Select id="nr-mic" value={mic} onChange={(e) => { setMic(e.target.value); setTest(null); }}>
                    {(src?.microphones ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}{m.default ? ` (${OS} default)` : ""}</option>)}</Select>
                  <Button onClick={async () => { setTest("busy"); const r = await run(() => api.micLevel(mic || null)); setTest(r ?? null); }}
                    disabled={test === "busy"} title="Listen for a moment">
                    {test === "busy" ? <Loader2 size={16} className="animate-spin" aria-hidden /> : <Mic size={16} aria-hidden />} Test</Button>
                </div>
                {test && test !== "busy" && <div className="mt-2 space-y-1"><Meter label="Sound level" level={test.rms} />
                  <p role="status" className={cn("text-xs", test.verdict === "good" ? "text-ok" : "text-danger")}>
                    {test.verdict === "good" ? "Sounds good." : test.verdict === "quiet" ? `Quiet - move closer or turn it up in ${SOUND_SETTINGS}.` : "Nothing heard. Is it muted?"}</p></div>}
                {chosen?.bluetooth && <p className="mt-1 text-xs text-muted">A Bluetooth headset's microphone records at phone-call quality.</p>}
              </div>
              <label className="flex items-start gap-2 text-sm">
                <Checkbox label={`Also record what this ${PC} plays`} checked={pcSound}
                  disabled={!src?.pc_sound.available} onChange={(checked: boolean) => setPcSound(checked)} />
                <span><b>Also record what this {PC} plays</b> - the other people on a Teams, Zoom or Meet call.</span></label>
              <div><Label htmlFor="nr-title">What is it? <span className="normal-case text-muted">(optional)</span></Label>
                <Input id="nr-title" value={title} placeholder="Named after your calendar if you leave it empty" onChange={(e) => setTitle(e.target.value)} /></div>
              {into && <p className="text-xs text-muted">It goes into the folder <b className="text-ink">{into}</b>, the one open on this page.</p>}
              <Button variant="primary" size="lg" className="w-full" disabled={busy || !src} onClick={() => void start()}>
                {busy ? <Loader2 size={18} className="animate-spin" aria-hidden /> : <span className="h-3 w-3 rounded-full bg-surface" />} Start recording</Button>
            </div>)}
          {where === "pip" && <p className="text-sm">On PIP: <b>hold KEY</b>, choose <b>Meeting</b>, then <b>hold KEY again</b> to start. Hold KEY once more to stop.
            The recording appears in the list.</p>}
          {where === "phone" && <div className="space-y-2 text-sm"><p>Connect your phone once - it takes about a minute.</p>
            <Button variant="primary" onClick={() => { onOpenChange(false); setPhone(true); }}><Smartphone size={16} aria-hidden /> Connect a phone</Button>
            <p className="text-xs text-muted">Already connected? Open the Pipsphere page on the phone and tap Start recording.</p></div>}
        </div>
      </Dialog>
      {phone && <PhoneWizard open onOpenChange={(o) => { if (!o) setPhone(false); }} />}
    </>
  );
}
