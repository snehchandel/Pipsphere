import type { DayEndInfo, DaySession, DaySettings, DaySummaryInfo, KokoroStatus, VoicesInfo, Activity, AiUsage, Alarm, AppsInfo, AwayInfo, ConnectedApp, FirmwareInfo, LanStatus, McpConfig, MicLevel, PairCode, PcRecording, RecordingNow, RecordingSources, SetupStatus, SpeechModelOption, SummaryTemplate, TemplateSection, Webhook, GpuPack, NetworkInfo, WakeInfo, DayItems, FullState, Health, MeetingActionRow, MeetingAnswer, MeetingDetail, MeetingGraph, MeetingHit, MeetingList, MeetingSettings, LocalModels, MeetingSummary, Place, Plan, PlanResult, Settings, Speaker, VoiceProfile, VoiceSession, WeatherInfo } from "./types";

const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(BASE + path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export type DayAnswer = { text?: string; action?: "reminder" | "task" | "park" | "dismiss" | "skip" | "stop";
  date?: string; time?: string };

export const api = {
  daySummary: (preview = true) => req<DaySummaryInfo>("GET", `/daily-summary?preview=${preview}`),
  startDaySummary: (output?: "pip" | "pc") => req<DaySession>("POST", "/daily-summary/start", { output }),
  stopDaySummary: () => req<DaySession>("POST", "/daily-summary/stop"),
  answerDaySummary: (a: DayAnswer) => req<{ ok: boolean }>("POST", "/daily-summary/answer", a),
  setDaySettings: (s: Partial<DaySettings>) => req<DaySettings>("PUT", "/settings/daily-summary", s),
  ttsVoices: () => req<VoicesInfo>("GET", "/settings/voices"),
  downloadKokoro: () => req<KokoroStatus>("POST", "/settings/kokoro/download"),
  sampleVoiceUrl: (voice: string) => `${BASE}/speech/sample.wav?voice=${encodeURIComponent(voice)}&t=${Date.now()}`,
  health: () => req<Health>("GET", "/health"),
  state: () => req<FullState>("GET", "/state"),
  plan: (text: string, auto_commit = false, activity: Activity = "BRAIN_DUMP") =>
    req<PlanResult>("POST", "/tasks/plan", { text, auto_commit, activity }),
  commit: (plan: Plan, source_text: string, voice_session_id?: string) =>
    req<unknown>("POST", "/tasks/commit", { plan, source_text, activate: true, voice_session_id }),
  createTask: (title: string, target_date: string, start_hhmm?: string | null) =>
    req<unknown>("POST", "/tasks", { title, target_date, start_hhmm: start_hhmm || null }),
  patchTask: (id: string, body: { title?: string; target_date?: string; status?: string; start_hhmm?: string; block_min?: number }) =>
    req<unknown>("PATCH", `/tasks/${id}`, body),
  parkTask: (id: string) => req<{ parked_id: string }>("POST", `/tasks/${id}/park`),
  agendaMove: (kind: "task" | "reminder" | "alarm", id: string, date: string) =>
    req<{ moved: boolean }>("POST", "/agenda/move", { kind, id, date }),
  agendaPark: (kind: "task" | "reminder" | "alarm", id: string) =>
    req<{ parked_id: string }>("POST", "/agenda/park", { kind, id }),
  deleteTask: (id: string) => req<unknown>("DELETE", `/tasks/${id}`),
  activateTask: (id: string) => req<FullState>("POST", `/tasks/${id}/activate`),
  completeStep: (id: string) => req<FullState>("POST", `/steps/${id}/complete`),
  redoStep: (id: string) => req<FullState>("POST", `/steps/${id}/redo`),
  splitStep: (id: string) => req<{ current_sec: number; next_sec: number }>("POST", `/steps/${id}/rescue-split`),
  reorderSteps: (task_id: string, step_ids: string[]) => req<unknown>("PATCH", "/steps/reorder", { task_id, step_ids }),
  timer: (action: "start" | "pause" | "resume" | "break" | "reset" | "end-break" | "next") =>
    req<FullState>("POST", `/timer/${action}`),
  alarms: () => req<Alarm[]>("GET", "/alarms"),
  createAlarm: (body: Record<string, unknown>) => req<Alarm>("POST", "/alarms", body),
  patchAlarm: (id: string, body: Record<string, unknown>) => req<Alarm>("PATCH", `/alarms/${id}`, body),
  deleteAlarm: (id: string) => req<unknown>("DELETE", `/alarms/${id}`),
  testAlarm: (id: string) => req<{ sent_to_device: boolean }>("POST", `/alarms/${id}/test`),
  ackAlarm: (snooze: boolean) => req<unknown>("POST", "/alarms/ack", { snooze }),
  addReminder: (title: string, due_local: string) => req<unknown>("POST", "/reminders", { title, due_local }),
  patchReminder: (id: string, body: { title?: string; due_local?: string; done?: boolean }) =>
    req<unknown>("PATCH", `/reminders/${id}`, body),
  deleteReminder: (id: string) => req<unknown>("DELETE", `/reminders/${id}`),
  promoteParked: (id: string) =>
    req<{ task_id: string; title?: string; steps?: number; resumed?: boolean }>("POST", `/parked/${id}/promote`),
  dismissParked: (id: string) => req<unknown>("DELETE", `/parked/${id}`),
  confirm: () => req<unknown>("POST", "/confirmation/confirm", {}),
  dismissConfirm: () => req<unknown>("POST", "/confirmation/dismiss"),
  calendar: (start: string, days: number, others = false) =>
    req<DayItems[]>("GET", `/calendar?start=${start}&days=${days}${others ? "&others=true" : ""}`),
  simulateButton: (button: "KEY" | "BOOT", gesture: "SHORT" | "DOUBLE" | "HOLD", hold_ms = 0) =>
    req<unknown>("POST", "/device/simulate-button", { button, gesture, hold_ms }),
  diagnostics: () => req<{ linked: boolean; transport: string; diag: Record<string, unknown> | null }>(
    "GET", "/device/diagnostics"),
  voiceSessions: () => req<VoiceSession[]>("GET", "/voice/sessions"),
  settings: () => req<Settings>("GET", "/settings"),
  aiUsage: () => req<AiUsage>("GET", "/ai/usage"),
  network: () => req<NetworkInfo>("GET", "/device/network"),
  setWifi: (ssid: string, password: string) => req<NetworkInfo>("PUT", "/device/wifi", { ssid, password }),
  forgetWifi: (ssid?: string) => req<NetworkInfo>("DELETE", ssid ? `/device/wifi?ssid=${encodeURIComponent(ssid)}` : "/device/wifi"),
  away: () => req<AwayInfo>("GET", "/device/away"),
  setAway: (enabled: boolean, host: string, port: number, listen_port: number, tls: boolean) =>
    req<AwayInfo>("PUT", "/device/away", { enabled, host, port, listen_port, tls }),
  wake: () => req<WakeInfo>("GET", "/device/wake"),
  setWake: (enabled: boolean, word: string) => req<WakeInfo>("PUT", "/device/wake", { enabled, word }),
  dayEnd: () => req<DayEndInfo>("GET", "/device/day"),
  setDayEnd: (enabled: boolean, end: string, start: string) => req<DayEndInfo>("PUT", "/device/day", { enabled, end, start }),
  testWake: () => req<{ word: string; phrase: string; detected: boolean }>("POST", "/device/wake/test"),
  firmware: () => req<FirmwareInfo>("GET", "/firmware"),
  updateFirmware: (source: "build" | "upload") => req<FirmwareInfo>("POST", "/firmware/update", { source }),
  uploadFirmware: async (file: File): Promise<FirmwareInfo> => {
    const res = await fetch(`${BASE}/firmware/upload`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail; } catch { /* non-JSON */ }
      throw new ApiError(res.status, String(detail));
    }
    return (await res.json()) as FirmwareInfo;
  },
  setAiBudget: (monthly_cap_usd: number | null) => req<AiUsage>("PUT", "/ai/budget", { monthly_cap_usd }),
  setAiPrice: (model: string, input: number, cached: number, output: number) =>
    req<AiUsage>("PUT", "/ai/prices", { model, input, cached, output }),
  saveApiKey: (key: string) => req<Settings>("PUT", "/settings/api-key", { key }),
  deleteApiKey: () => req<Settings>("DELETE", "/settings/api-key"),
  testApiKey: (key?: string) => req<{ ok: boolean; detail: string }>("POST", "/settings/api-key/test", { key: key || null }),
  setVoice: (piper_voice: string) => req<Settings>("PUT", "/settings/preferences", { piper_voice }),
  setSpeechVoice: (speech_voice: string) => req<Settings>("PUT", "/settings/preferences", { speech_voice }),
  setAlarmVoice: (style: "female" | "male", voice: string) =>
    req<Settings>("PUT", "/settings/preferences", { [`alarm_voice_${style}`]: voice }),
  wakeScript: (title: string, note = "") =>
    req<{ script: string; words: number; seconds: number }>("POST", "/alarms/script", { title, note }),
  preloadStt: () => req<Settings>("POST", "/speech/preload"),
  gpuPack: () => req<GpuPack>("GET", "/settings/gpu-pack"),
  installGpuPack: () => req<GpuPack>("POST", "/settings/gpu-pack"),
  removeGpuPack: () => req<GpuPack>("DELETE", "/settings/gpu-pack"),
  restartApp: () => req<{ restarting: boolean }>("POST", "/app/restart"),
  sayOnDevice: (text: string) => req<{ played_on_device: boolean }>("POST", "/speech/say", { text }),
  sayWavUrl: (text: string, voice?: string | null) =>
    `${BASE}/speech/say.wav?text=${encodeURIComponent(text)}${voice ? `&voice=${encodeURIComponent(voice)}` : ""}`,
  kimiModels: () => req<{ models: string[]; active: string | null; pinned: string | null }>("GET", "/settings/kimi-models"),
  setKimiModel: (model: string) => req<{ models: string[]; active: string | null; pinned: string | null }>("PUT", "/settings/kimi-model", { model }),
  weather: () => req<WeatherInfo>("GET", "/weather"),
  weatherSearch: (q: string) => req<Place[]>("GET", `/weather/search?q=${encodeURIComponent(q)}`),
  setWeatherLocation: (p: Place) => req<WeatherInfo>("PUT", "/weather/location", p),
  dismissError: () => req<unknown>("POST", "/error/dismiss"),
  // meetings
  meetings: () => req<MeetingList>("GET", "/meetings"),
  meeting: (id: string) => req<MeetingDetail>("GET", `/meetings/${id}`),
  patchMeeting: (id: string, body: { title?: string; notes?: string }) => req<unknown>("PATCH", `/meetings/${id}`, body),
  deleteMeeting: (id: string) => req<unknown>("DELETE", `/meetings/${id}`),
  renameSpeaker: (id: string, key: string, name: string, remember: boolean) =>
    req<unknown>("PUT", `/meetings/${id}/speakers/${key}`, { name, remember }),
  addSpeaker: (id: string, name?: string) => req<{ key: string }>("POST", `/meetings/${id}/speakers`, { name: name || null }),
  mergeSpeaker: (id: string, key: string, into: string) => req<unknown>("POST", `/meetings/${id}/speakers/${key}/merge`, { into }),
  patchSegment: (id: string, seg: number, body: { speaker_key?: string; text?: string }) =>
    req<unknown>("PATCH", `/meetings/${id}/segments/${seg}`, body),
  rediarize: (id: string, num_speakers: number | null) =>
    req<{ speakers: Speaker[] }>("POST", `/meetings/${id}/rediarize`, { num_speakers }),
  retryMeeting: (id: string) => req<unknown>("POST", `/meetings/${id}/retry`),
  summarizeMeeting: (id: string, engine: "local" | "kimi") =>
    req<MeetingSummary | { queued: boolean }>("POST", `/meetings/${id}/summarize?engine=${engine}`),
  searchMeetings: (q: string, meetingId?: string) => req<{ hits: MeetingHit[] }>("GET",
    `/meetings/search?q=${encodeURIComponent(q)}${meetingId ? `&meeting_id=${encodeURIComponent(meetingId)}` : ""}`),
  askMeetings: (question: string, engine: "local" | "kimi", meetingId?: string, history: { question: string; answer: string }[] = []) =>
    req<MeetingAnswer>("POST", "/meetings/ask", { question, engine, meeting_id: meetingId ?? null, history }),
  meetingGraph: (archived = false) => req<MeetingGraph>("GET", `/meetings/graph${archived ? "?archived=true" : ""}`),
  meetingActions: () => req<{ items: MeetingActionRow[] }>("GET", "/meetings/actions"),
  syncVault: () => req<{ written: number }>("POST", "/meetings/vault/sync"),
  cleanTranscripts: () => req<{ lines_changed: number; lines_removed: number }>("POST", "/meetings/clean-transcripts"),
  meetingSettings: () => req<MeetingSettings>("GET", "/settings/meetings"),
  setMeetingSettings: (body: { summary_mode?: string; local_ai_model?: string; obsidian_vault?: string; obsidian_folder?: string; summary_template?: string;
    recordings_dir?: string; move_existing?: boolean;
    summary_quality?: string; my_name?: string; speech_model?: string; transcript_cleanup?: boolean }) =>
    req<MeetingSettings>("PUT", "/settings/meetings", body),
  localModels: () => req<LocalModels>("GET", "/settings/local-ai/models"),
  pullLocalModel: (model: string, use: boolean) => req<LocalModels>("POST", "/settings/local-ai/pull", { model, use }),
  removeLocalModel: (name: string) => req<LocalModels>("DELETE", `/settings/local-ai/models?name=${encodeURIComponent(name)}`),
  parkMeetingActions: (id: string, indexes?: number[]) =>
    req<{ parked_ids: string[] }>("POST", `/meetings/${id}/park-actions`, indexes ? { indexes } : undefined),
  patchAction: (id: string, index: number, body: { task?: string; owner?: string; due_date?: string; due_time?: string;
    status?: "new" | "dismissed"; done?: boolean }) => req<unknown>("PATCH", `/meetings/${id}/actions/${index}`, body),
  convertActions: (id: string, items: { index: number; as: "task" | "reminder" | "park"; date?: string; time?: string }[]) =>
    req<{ made: { index: number; as: string; id: string }[] }>("POST", `/meetings/${id}/actions/convert`, { items }),
  archiveMeeting: (id: string, archived: boolean) => req<unknown>("POST", `/meetings/${id}/archive`, { archived }),
  meetingExportUrl: (id: string, format: "md" | "txt" | "srt" | "json" | "ai") => `${BASE}/meetings/${id}/export?format=${format}`,
  summaryPrompt: () => req<{ prompt: string }>("GET", "/meetings/summary-prompt"),
  uploadSummary: async (id: string, text: string, source: string): Promise<MeetingSummary> => {
    const res = await fetch(`${BASE}/meetings/${id}/summary/upload?source=${encodeURIComponent(source)}`,
      { method: "POST", headers: { "Content-Type": "text/markdown; charset=utf-8" }, body: text });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail; } catch { /* non-JSON */ }
      throw new ApiError(res.status, String(detail));
    }
    return (await res.json()) as MeetingSummary;
  },
  // `version` changes when the file does (a trim), so the player loads the new one instead of what it cached
  meetingAudioUrl: (id: string, download = false, version = "") =>
    `${BASE}/meetings/${id}/audio${download ? "?download=true" : version ? `?v=${encodeURIComponent(version)}` : ""}`,
  importMeeting: async (file: File, title: string): Promise<{ id: string }> => {
    const res = await fetch(`${BASE}/meetings/import?filename=${encodeURIComponent(file.name)}&title=${encodeURIComponent(title)}`,
      { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail; } catch { /* non-JSON */ }
      throw new ApiError(res.status, String(detail));
    }
    return (await res.json()) as { id: string };
  },
  voices: () => req<VoiceProfile[]>("GET", "/voices"),
  vocabulary: () => req<{ words: string[] }>("GET", "/settings/vocabulary"),
  setVocabulary: (words: string[]) => req<{ words: string[] }>("PUT", "/settings/vocabulary", { words }),
  forgetVoice: (id: string) => req<unknown>("DELETE", `/voices/${id}`),
  exportDiagnostics: () => req<Record<string, unknown>>("GET", "/diagnostics/export"),

  // summary formats + re-transcribe
  templates: () => req<{ templates: SummaryTemplate[]; default: string }>("GET", "/meetings/templates"),
  saveTemplate: (t: { name: string; description: string; sections: TemplateSection[] }) =>
    req<SummaryTemplate>("POST", "/meetings/templates", t),
  deleteTemplate: (id: string) => req<unknown>("DELETE", `/meetings/templates/${id}`),
  setMeetingTemplate: (id: string, template: string) =>
    req<{ template: string; queued: boolean }>("PUT", `/meetings/${id}/template`, { template }),
  speechModels: () => req<{ models: SpeechModelOption[]; current: string }>("GET", "/meetings/speech-models"),
  retranscribe: (id: string, model: string | null, speakers: number | null) =>
    req<{ queued: boolean; model: string }>("POST", `/meetings/${id}/retranscribe`, { model, speakers }),
  trimMeeting: (id: string, start_s: number, end_s: number | null) =>
    req<{ queued: boolean; start_s: number; end_s: number; cut_off_s: number }>("POST", `/meetings/${id}/trim`, { start_s, end_s }),
  untrimMeeting: (id: string) => req<{ queued: boolean }>("POST", `/meetings/${id}/untrim`),

  // recording on this PC
  recordingSources: () => req<RecordingSources>("GET", "/recording/sources"),
  recording: () => req<RecordingNow>("GET", "/recording"),
  startRecording: (mic: string | null, system_audio: boolean, title: string) =>
    req<PcRecording>("POST", "/recording/start", { source: "pc", mic, system_audio, title }),
  pauseRecording: (resume = false) => req<PcRecording>("POST", resume ? "/recording/resume" : "/recording/pause"),
  stopRecording: () => req<{ meeting_id: string }>("POST", "/recording/stop"),
  micLevel: (mic: string | null) => req<MicLevel>("GET", `/recording/level${mic ? `?mic=${encodeURIComponent(mic)}` : ""}`),

  // connected apps and phones
  apps: () => req<AppsInfo>("GET", "/apps"),
  addApp: (name: string, scopes: string[]) => req<{ app: ConnectedApp; key: string }>("POST", "/apps", { name, scopes }),
  setAppScopes: (id: string, scopes: string[]) => req<ConnectedApp>("PATCH", `/apps/${id}`, { scopes }),
  removeApp: (id: string) => req<unknown>("DELETE", `/apps/${id}`),
  pairCode: (name: string, kind: "phone" | "app", scopes?: string[]) =>
    req<PairCode>("POST", "/apps/pair-code", { name, kind, scopes: scopes ?? null }),
  setLan: (enabled: boolean) => req<LanStatus>("PUT", "/apps/lan", { enabled }),
  addWebhook: (url: string, events: string[], app_id: string | null) =>
    req<Webhook>("POST", "/apps/webhooks", { url, events, app_id }),
  removeWebhook: (id: string) => req<unknown>("DELETE", `/apps/webhooks/${id}`),
  mcpConfig: () => req<McpConfig>("GET", "/apps/mcp-config"),
  qrUrl: (text: string) => `${BASE}/apps/qr.svg?text=${encodeURIComponent(text)}`,
  setup: () => req<SetupStatus>("GET", "/setup"),
  pickFolder: (start = "") => req<{ path: string }>("POST", `/settings/pick-folder?start=${encodeURIComponent(start)}`),
  openFolder: (meetingId?: string) => req<{ opened: string }>("POST", `/app/open-folder${meetingId ? `?mid=${meetingId}` : ""}`),
  pairDevice: (code: string, host: string) => req<{ paired: boolean; host: string; mac: string }>("POST", "/device/pair", { code, host }),
  saveSetup: (done: boolean, record_with?: string[]) => req<{ done: boolean }>("PUT", "/setup", { done, record_with: record_with ?? null }),
};
