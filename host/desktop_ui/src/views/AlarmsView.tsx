import { AlarmClock, BellOff, BellRing, Clock, Plus, Sparkles, Trash2, Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useLive, usePip } from "../api/live";
import type { Alarm, Settings } from "../api/types";
import { VoiceOffer } from "../components/VoiceOffer";
import { useVoicePack } from "../lib/voicePack";
import { Button } from "../components/ui/button";
import { Badge, CardTitle, Empty, Input, Label, Select, Textarea } from "../components/ui/primitives";
import { ListRow } from "../components/ui/listrow";
import { Panel, PanelHeader, TopBar } from "../components/ui/shell";
import { deleteWithUndo, toast, usePendingDeletes } from "../lib/toast";
import { voiceLabel } from "../lib/voices";
import { firstAlarm } from "../lib/alarms";
import { formatTime } from "../lib/format";
import { Checkbox, DateInput, IconButton, TimeInput } from "../components/ui/controls";
import { PC } from "../lib/platform";

const DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];
interface Form { id?: string; title: string; local_hhmm: string; schedule_kind: "ONCE" | "RECURRING"; fire_date: string;
  days: string[]; audio_mode: "CHIME" | "TTS" | "WAV"; audio_path: string; tts_script: string; voice: string;
  snooze_min: number; task_id: string; enabled: boolean }
const EMPTY: Form = { title: "", local_hhmm: "09:00", schedule_kind: "ONCE", fire_date: "", days: ["MO", "TU", "WE", "TH", "FR"],
  audio_mode: "CHIME", audio_path: "", tts_script: "", voice: "", snooze_min: 5, task_id: "", enabled: true };

function fromAlarm(a: Alarm): Form {
  return { id: a.id, title: a.title, local_hhmm: a.local_hhmm, schedule_kind: a.schedule_kind, fire_date: "",
    days: (a.rrule_days ?? "").split(",").filter(Boolean), audio_mode: a.audio_mode, audio_path: a.audio_path ?? "",
    tts_script: a.tts_script ?? "", voice: a.voice ?? "", snooze_min: a.snooze_min, task_id: a.task_id ?? "",
    enabled: !!a.enabled };
}

function soundLabel(a: Alarm): string {
  if (a.audio_mode !== "TTS") return a.audio_mode.toLowerCase();
  return a.voice ? `spoken wake-up (${a.voice.split("-")[1] ?? a.voice})` : "spoken wake-up";
}

export default function AlarmsView() {
  const { state, run } = useLive();
  const pip = usePip();
  const [f, setF] = useState<Form>(EMPTY);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [writing, setWriting] = useState(false);
  const audio = useRef<HTMLAudioElement>(null);
  const voiceReady = useVoicePack().v?.ready;
  useEffect(() => { api.settings().then(setSettings).catch(() => undefined); }, [voiceReady]);
  // ?open=<id> (Today, the Calendar, search): that alarm in the editor
  const [params, setParams] = useSearchParams();
  const openId = params.get("open");
  const [taken, setTaken] = useState<string | null>(null);
  if (openId && state && taken !== openId) {  // read once, as the state arrives (no effect: React's own pattern)
    setTaken(openId);
    const a = state.alarms.find((x) => x.id === openId);
    if (a) setF(fromAlarm(a));
  }
  useEffect(() => { if (openId && taken === openId) setParams({}, { replace: true }); }, [openId, taken, setParams]);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const t = window.setInterval(() => setNow(new Date()), 30_000); return () => window.clearInterval(t); }, []);
  const pending = usePendingDeletes();
  const alarms = (state?.alarms ?? []).filter((a) => !pending.has(`alarm:${a.id}`));
  const next = state ? firstAlarm(alarms, now) : null;
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((x) => ({ ...x, [k]: v }));
  const words = f.tts_script.trim() ? f.tts_script.trim().split(/\s+/).length : 0;
  const writeScript = async () => {
    setWriting(true);
    const r = await run(() => api.wakeScript(f.title || "Wake up"));
    setWriting(false);
    if (r) set("tts_script", r.script);
  };
  const save = async () => {
    const body = { title: f.title, local_hhmm: f.local_hhmm, schedule_kind: f.schedule_kind,
      fire_date: f.schedule_kind === "ONCE" && f.fire_date ? f.fire_date : null,
      rrule_days: f.schedule_kind === "RECURRING" ? f.days.join(",") : null, audio_mode: f.audio_mode,
      audio_path: f.audio_path || null, tts_script: f.tts_script || null,
      voice: f.audio_mode === "TTS" ? f.voice || null : null, snooze_min: f.snooze_min,
      task_id: f.task_id || null, enabled: f.enabled };
    const r = await run(() => (f.id ? api.patchAlarm(f.id, body) : api.createAlarm(body)));
    if (r) { setF(EMPTY); toast("Saved.", { tone: "ok" }); }
  };
  const ttsFallback = f.audio_mode === "TTS" && voiceReady === false;
  return (
    <>
      <TopBar title="Alarms" meta={state?.timezone ?? undefined}
        tip={pip.known ? "Gentle alarms that also ring on PIP when it's offline." : "Alarms sound on a PIP board. Without one they show silently in Pipsphere's window."}
        primary={<Button variant="primary" onClick={() => { setF(EMPTY); window.setTimeout(() => document.getElementById("al-title")?.focus(), 20); }}>
          <Plus size={16} aria-hidden /> New alarm</Button>} />
      <div className="grid items-start gap-3 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <Panel list aria-label="Alarm list">
          <div>
            <PanelHeader title="Your alarms" count={alarms.length} />
            {!state || alarms.length === 0 ? <Empty>No alarms yet. Add one on the right.</Empty> : (
              <ul>
                {alarms.map((a) => (
                  <ListRow key={a.id} data-testid="alarm-row" selected={f.id === a.id} lit={next?.alarm.id === a.id && !!a.enabled}
                    done={!a.enabled} check={<AlarmClock size={18} aria-hidden className={a.enabled ? "shrink-0 text-kind-alarm" : "shrink-0 text-done"} />}
                    title={<span aria-label={`Edit ${a.title}`}>{a.title}<span className="ml-2 text-xs font-normal text-muted">{a.schedule_kind === "ONCE"
                      ? (a.fire_utc ? new Date(a.fire_utc).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" }) : "once")
                      : (a.rrule_days ?? "").split(",").map((d) => d[0] + d.slice(1).toLowerCase()).join(" ")} · {soundLabel(a)}</span></span>}
                    titleText={next?.alarm.id === a.id ? `${a.title} · rings next` : a.title}
                    onOpen={() => setF(fromAlarm(a))}
                    icons={[!a.enabled && { icon: BellOff, label: "Off" }, a.ack_state === "SNOOZED" && { icon: Clock, label: "Snoozed" }]}
                    time={formatTime(a.local_hhmm)}
                    actions={<>
                      <IconButton label={`Test ${a.title}`} title="Ring it now" onClick={async () => {
                        const r = await run(() => api.testAlarm(a.id));
                        if (r) toast(r.sent_to_device ? "Ringing on PIP now." : "Ringing here. PIP is not connected.");
                      }}><BellRing size={16} aria-hidden /></IconButton>
                      <IconButton label={`Delete ${a.title}`} onClick={() => {
                        if (f.id === a.id) setF(EMPTY);
                        deleteWithUndo(`alarm:${a.id}`, `Deleted “${a.title}”`, () => run(() => api.deleteAlarm(a.id)));
                      }}><Trash2 size={16} aria-hidden /></IconButton>
                    </>} />))}
              </ul>
            )}
          </div>
        </Panel>
        <Panel aria-label={f.id ? "Edit alarm" : "New alarm"} className="p-4">
          <CardTitle>{f.id ? "Edit alarm" : "New alarm"}</CardTitle>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); void save(); }}>
            <div><Label htmlFor="al-title">Title</Label><Input id="al-title" value={f.title} onChange={(e) => set("title", e.target.value)} required /></div>
            <div className="grid grid-cols-2 gap-3">
              <div><Label htmlFor="al-time">Time</Label><TimeInput id="al-time" value={f.local_hhmm} onChange={(e) => set("local_hhmm", e.target.value)} required /></div>
              <div><Label htmlFor="al-kind">Repeat</Label>
                <Select id="al-kind" value={f.schedule_kind} onChange={(e) => set("schedule_kind", e.target.value as Form["schedule_kind"])}>
                  <option value="ONCE">Once</option><option value="RECURRING">Weekly</option></Select></div>
            </div>
            {f.schedule_kind === "ONCE" ? (
              <div><Label htmlFor="al-date">Date (blank = next occurrence)</Label><DateInput id="al-date" value={f.fire_date} onChange={(e) => set("fire_date", e.target.value)} /></div>
            ) : (
              <fieldset><legend className="mb-1 text-xs font-semibold text-muted">Days</legend>
                <div className="flex flex-wrap gap-1">{DAYS.map((d) => (
                  <Button key={d} size="sm" variant={f.days.includes(d) ? "secondary" : "ghost"} aria-pressed={f.days.includes(d)}
                    onClick={() => set("days", f.days.includes(d) ? f.days.filter((x) => x !== d) : [...f.days, d])}>{d}</Button>))}</div>
              </fieldset>
            )}
            <div className="grid grid-cols-2 gap-3">
              <div><Label htmlFor="al-audio">Sound</Label>
                <Select id="al-audio" value={f.audio_mode} onChange={(e) => set("audio_mode", e.target.value as Form["audio_mode"])}>
                  <option value="CHIME">Chime</option><option value="TTS">Spoken wake-up, then chimes</option><option value="WAV">Local WAV</option></Select></div>
              <div><Label htmlFor="al-snooze">Snooze (min)</Label><Input id="al-snooze" type="number" min={1} max={60} value={f.snooze_min} onChange={(e) => set("snooze_min", Number(e.target.value))} /></div>
            </div>
            {f.audio_mode === "TTS" && (
              <div className="space-y-2 rounded-row bg-paper-2 p-3">
                <VoiceOffer className="bg-surface" why={`A spoken wake-up needs a voice${pip.known ? ". Until then this alarm chimes." : " and a PIP board to say it."}`} />
                <div><Label htmlFor="al-voice">Voice</Label>
                  <Select id="al-voice" value={f.voice} onChange={(e) => set("voice", e.target.value)}>
                    <option value="">Default wake-up voice ({settings?.alarm_voice_female ?? settings?.piper_voice ?? "none yet"})</option>
                    {settings?.voices.map((v) => <option key={v} value={v}>{voiceLabel(v)}</option>)}</Select></div>
                <div><Label htmlFor="al-tts">Wake-up script (~30 s, 70-90 words)</Label>
                  <Textarea id="al-tts" rows={5} value={f.tts_script} onChange={(e) => set("tts_script", e.target.value)} /></div>
                <p className="text-xs text-muted">{words} words, about {Math.round(words / 2.6)} s spoken. Then Pipsphere chimes for 1 minute until you dismiss.</p>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" disabled={writing} onClick={() => void writeScript()}>
                    <Sparkles size={16} aria-hidden /> {writing ? "Kimi is writing…" : "Write with Kimi"}</Button>
                  <Button size="sm" disabled={!f.tts_script.trim() || !settings?.tts_enabled} onClick={() => {
                    if (audio.current) {
                      audio.current.src = api.sayWavUrl(f.tts_script, f.voice || settings?.alarm_voice_female);
                      void audio.current.play();
                    } }}>
                    <Volume2 size={16} aria-hidden /> Preview on this {PC}</Button>
                </div>
                <audio ref={audio} className="hidden" />
              </div>)}
            {f.audio_mode === "WAV" && <div><Label htmlFor="al-wav">WAV file path</Label><Input id="al-wav" value={f.audio_path} onChange={(e) => set("audio_path", e.target.value)} /></div>}
            {!pip.known && <p className="text-sm text-muted">Alarms sound on a PIP board. Without one, Pipsphere shows them silently in its window.</p>}
            {ttsFallback && pip.known && <Badge tone="accent">No voice yet: a chime will play</Badge>}
            <div><Label htmlFor="al-task">Linked task</Label>
              <Select id="al-task" value={f.task_id} onChange={(e) => set("task_id", e.target.value)}>
                <option value="">None</option>{state?.tasks.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}</Select></div>
            <div className="flex items-center gap-2 text-sm">
              <Checkbox id="al-enabled" checked={f.enabled}
                onChange={(checked: boolean) => set("enabled", checked)} />
              <label htmlFor="al-enabled">Enabled</label>
            </div>
            <div className="flex gap-2">
              <Button type="submit" variant="secondary" disabled={!f.title.trim() || (f.schedule_kind === "RECURRING" && f.days.length === 0)
                || (f.audio_mode === "TTS" && !f.tts_script.trim())}>
                <Plus size={18} aria-hidden /> {f.id ? "Save changes" : "Add alarm"}</Button>
              {f.id && <Button onClick={() => setF(EMPTY)}>Cancel</Button>}
            </div>
          </form>
        </Panel>
      </div>
    </>
  );
}
