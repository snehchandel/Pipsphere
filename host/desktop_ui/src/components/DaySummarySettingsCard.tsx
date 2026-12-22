import { Download, Sunset, Volume2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useVoicePack } from "../lib/voicePack";
import { KOKORO_NAMES } from "../lib/voices";
import { useLive, usePip } from "../api/live";
import type { DaySettings, VoicesInfo } from "../api/types";
import { Button } from "./ui/button";
import { Badge, Card, CardTitle, Label, Select } from "./ui/primitives";
import { Checkbox, TimeInput } from "./ui/controls";
import { PC } from "../lib/platform";

/* Settings -> Speech: how the day summary sounds (PIP's voice by default; Piper recommended - it barely touches the
   local AI models, Kokoro slows them while it speaks), where it plays, and an optional time to read it every day.
   Kokoro is a one-time ~355 MB download. */


export function DaySummarySettingsCard() {
  const { run } = useLive();
  const pip = usePip();
  const [v, setV] = useState<VoicesInfo | null>(null);
  const [cfg, setCfg] = useState<DaySettings | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const load = useCallback(() => {
    void api.ttsVoices().then(setV).catch(() => undefined);
    void api.daySummary(false).then((d) => setCfg(d.settings)).catch(() => undefined);
  }, []);
  const voiceReady = useVoicePack().v?.ready;
  useEffect(load, [load, voiceReady]);
  const k = v?.kokoro;
  useEffect(() => {  // poll while Kokoro downloads
    if (!k?.downloading) return;
    const t = window.setInterval(() => void api.ttsVoices().then(setV).catch(() => undefined), 1200);
    return () => window.clearInterval(t);
  }, [k?.downloading]);
  if (!v || !cfg || !k) return null;
  const save = async (p: Partial<DaySettings>) => { const r = await run(() => api.setDaySettings(p)); if (r) setCfg(r); };
  const kokoroVoice = cfg.voice.startsWith("kokoro:");
  const playable = kokoroVoice ? k.ready : !!voiceReady && (cfg.voice === "" || v.piper.includes(cfg.voice));
  return (
    <Card aria-label="Day summary">
      <CardTitle aside={<Badge tone="neutral">{kokoroVoice ? "Kokoro" : "Piper"}</Badge>}>
        <span className="inline-flex items-center gap-2"><Sunset size={18} aria-hidden /> Day summary</span></CardTitle>
      <p className="mb-3 text-sm text-muted">Pipsphere reads your day and tomorrow out loud, then asks about each action item
        from today&apos;s meetings. Everything runs on this {PC}: the voice, the listening and the reminders.</p>
      <div className="mb-3 grid gap-3 sm:grid-cols-2">
        <div><Label htmlFor="day-voice">Voice</Label>
          <Select id="day-voice" value={cfg.voice} onChange={(e) => void save({ voice: e.target.value })}>
            <option value="">Same as Pipsphere&apos;s voice (recommended)</option>
            {v.piper.length > 0 && <optgroup label="Piper (light: doesn't slow the local AI)">
              {v.piper.map((n) => <option key={n} value={n}>{n}</option>)}</optgroup>}
            <optgroup label="Kokoro (more natural, slows the local AI while it speaks)">
              {k.voices.map((n) => <option key={n} value={`kokoro:${n}`}>{KOKORO_NAMES[n] ?? n}{k.ready ? "" : " - not downloaded"}</option>)}
            </optgroup>
          </Select>
          {kokoroVoice && <p className="mt-1 text-xs text-muted">While a meeting is transcribed or summarised, Piper
            reads instead, so the local AI keeps its full speed.</p>}</div>
        <div><Label htmlFor="day-out">Read it on</Label>
          <Select id="day-out" value={cfg.output} onChange={(e) => void save({ output: e.target.value as DaySettings["output"] })}>
            <option value="auto">PIP when it&apos;s connected, else this {PC}</option>
            {pip.known && <option value="pip">PIP (its speaker and microphone)</option>}
            <option value="pc">This {PC} (answers through its microphone)</option>
          </Select></div>
        <div><Label htmlFor="day-time">Every day at</Label>
          <TimeInput id="day-time" value={cfg.time} onChange={(e) => void save({ time: e.target.value })} />
          <p className="mt-1 text-xs text-muted">Leave empty to read it only when you ask (Today, or say “summarize my day”).</p></div>
        <div className="flex items-start gap-2 pt-6">
          <Checkbox id="day-ask" checked={cfg.ask_actions}
            onChange={(checked: boolean) => void save({ ask_actions: checked })} />
          <Label htmlFor="day-ask" className="mb-0">Ask about each meeting action item</Label></div>
      </div>
      {kokoroVoice && !k.ready && (
        <div className="mb-3 rounded-lg bg-paper-2 px-3 py-2 text-sm" role="status">
          {!k.installed ? <>Kokoro needs its Python package (<code>kokoro-onnx</code>); until then Piper speaks.</>
            : k.downloading ? <>Downloading Kokoro… {Math.round(k.progress * 100)}%</>
            : <>Kokoro&apos;s voice files are a one-time {k.size_mb} MB download (GitHub). Until then Piper speaks.
              <Button size="sm" variant="secondary" className="ml-2" onClick={async () => {
                const r = await run(() => api.downloadKokoro()); if (r) setV({ ...v, kokoro: r }); }}>
                <Download size={15} aria-hidden /> Download</Button></>}
          {k.error && <p role="alert" className="mt-1 text-danger">{k.error}</p>}
        </div>
      )}
      <Button size="sm" disabled={!playable} onClick={() => {
        if (audio.current) { audio.current.src = api.sampleVoiceUrl(cfg.voice); void audio.current.play(); } }}>
        <Volume2 size={16} aria-hidden /> Hear this voice</Button>
      <audio ref={audio} className="hidden" />
    </Card>
  );
}
