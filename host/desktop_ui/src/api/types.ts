// Typed mirror of the host service JSON contracts (host/service/api/*).

export type UiState =
  | "IDLE_READY" | "LISTENING" | "TRANSCRIBING" | "THINKING" | "RUNNING" | "PAUSED" | "BREAK"
  | "STEP_DONE" | "ALARM_RINGING" | "NEEDS_CONFIRMATION" | "SLEEP" | "ERROR_RECOVERABLE";

export interface Step {
  id: string; task_id: string; position: number; title: string; duration_min: number;
  is_starter: number; remaining_sec: number; status: "PENDING" | "ACTIVE" | "COMPLETED"; completed_at: string | null;
}

export interface Tag { id: string; name: string; color: string }
export interface NoteBrief {
  id: string; title: string; folder_id: string | null; folder?: string | null; icon: string; cover: string;
  starred: number; updated_at: string;
  /** a page inside another page (ADR-054); app | pip (a voice note from the board) | dictation */
  parent_id?: string | null; source?: string; viewed_at?: string | null; created_at?: string;
}
/** One block of a Markdown page (ADR-054, host/service/notes/markdown.py). `body` is the block's text with inline
 *  Markdown; lists carry an indent, to-dos `checked`, code a `lang`, callouts a `tone`, toggles their hidden `inner`. */
export interface NoteBlock {
  id: string; kind: string; body: string; position?: number;
  indent?: number; checked?: boolean; lang?: string; tone?: string; inner?: string;
  /** item blocks (task, subtask, reminder, event): the PIP item's id, once it is made */
  ref?: string;
  /** a table's cells, the first row is the header */
  rows?: string[][];
  /** an image block's picture (/api/v1/notes/images/<name> or a web address); body = the caption */
  src?: string;
}
/** What an item block in a note shows now (GET /notes/items). */
export interface NoteItem {
  kind: "task" | "subtask" | "reminder" | "event"; id: string; gone?: boolean; title?: string; date?: string;
  hhmm?: string; minutes?: number; done?: boolean; priority?: number; folder?: string | null; recurring?: boolean;
  location?: string; task_id?: string; steps?: { id: string; title: string; done: boolean }[];
}
/** An event made in the app (calendar/events.py). */
export interface LocalEvent {
  id: string; title: string; date: string; hhmm: string; duration_min: number; location?: string | null;
  note?: string | null; tags?: Tag[];
}
export interface NoteBacklink { id: string; title: string; icon: string; context: string }
export interface NotePage extends NoteBrief {
  blocks: NoteBlock[]; tags?: Tag[]; body_md?: string; raw_transcript?: string | null; recording_seconds?: number | null; tag_hints?: string[];
  children?: NoteBrief[]; path?: { id: string; title: string; icon: string }[]; backlinks?: NoteBacklink[];
}
export interface NoteHit extends NoteBrief { snippet: string }
export interface NoteMention { kind: "task" | "reminder"; id: string; title: string; date: string }
export interface CalendarAccount {
  id: string; provider: "google" | "icloud" | "link" | string; label: string; export_enabled: number;
  last_sync_at: string | null; last_error: string | null;
  calendars: { remote_id: string; name: string; selected: number }[];
}
export interface Task {
  id: string; title: string; status: "ACTIVE" | "SCHEDULED" | "COMPLETED" | "ARCHIVED"; target_date: string;
  timezone: string; if_then_cue: string | null; priority: number; revision: number; steps: Step[];
  start_hhmm: string | null; note?: string | null; rrule_days?: string | null; tags?: Tag[];
  done_dates?: string[];
  /** where it came from: manual, brain_dump, meeting (source_ref = meeting id), note (note id), reminder */
  source?: string | null; source_ref?: string | null;
  /** the board column a user dragged it to (todo / doing); null = from its status */
  board?: "todo" | "doing" | null; folder_id?: string | null; block_min?: number | null; created_at?: string;
}

export interface Folder { id: string; name: string; counts: { notes: number; tasks: number; reminders: number; meetings: number } }
export interface FolderPage {
  folder: { id: string; name: string }; notes: NoteBrief[]; tasks: Task[]; reminders: (Reminder & { tags?: Tag[] })[];
  meetings: { id: string; title: string; started_at: string; duration_s: number; status: MeetingStatus }[];
}
/** GET /tasks/{id}/related: its meeting, linked notes first, then notes and tasks sharing a tag. */
export interface TaskRelated {
  meeting: { id: string; title: string; started_at: string } | null;
  notes: { id: string; title: string; updated_at: string; linked: boolean; shared?: number }[];
  tasks: { id: string; title: string; target_date: string; status: string; shared: number }[];
}

export interface Parked {
  id: string; title: string; source_text: string | null; status: string; created_at: string;
  task_id?: string | null; // a parked task that kept its steps (resumes where it stopped)
}

export type MeetingStatus = "RECORDING" | "QUEUED" | "TRANSCRIBING" | "READY" | "FAILED";
export interface Speaker { key: string; name: string; profile_id: string | null; auto: boolean; segments: number; talk_s: number }
export interface Segment { id: number; idx: number; start_s: number; end_s: number; text: string; speaker_key: string }
export type ActionStatus = "new" | "task" | "reminder" | "parked" | "dismissed";
/** What converting meeting action items made (POST /meetings/{id}/actions/convert). date/time: when it is due. */
export interface MadeItem { index: number; as: "task" | "reminder" | "park"; id: string; title: string;
  date: string | null; time: string | null }

export interface ActionItem {
  task: string; owner: string | null; due: string | null; said_at?: string | null; done?: boolean; parked?: boolean;
  due_date?: string | null; due_time?: string | null; due_exact?: boolean; due_user?: boolean;
  status?: ActionStatus; ref_id?: string | null; mine?: boolean;
}
export type ChangeArea = "schedule" | "scope" | "money" | "document" | "process" | "data" | "other";
/** A data / tracking / report change agreed or made in the meeting (careful summaries and long meetings). */
export interface MeetingChange { area: ChangeArea; change: string; said_at: string | null }
export interface MeetingSummary {
  title: string; summary: string; decisions: string[]; action_items: ActionItem[]; topics?: string[];
  key_points?: string[]; outcome?: string; changes?: MeetingChange[];
  template?: string; template_name?: string; sections?: SummarySection[]; template_error?: string;
}
export type SummaryStatus = "NONE" | "QUEUED" | "SUMMARIZING" | "READY" | "FAILED";
export interface Meeting {
  id: string; title: string; started_at: string; ended_at: string | null; duration_s: number; timezone: string;
  status: MeetingStatus; source: "DEVICE" | "IMPORT" | "PC" | "PHONE" | "APP"; progress: number; error: string | null; notes: string | null;
  gaps_s: number; summary_status: SummaryStatus; summary_engine: string | null; summary_error: string | null;
  vault_note: string | null; archived?: number; summary_template?: string | null; speech_model?: string | null;
  folder_id?: string | null; // the folder it is in (shared with notes, tasks and reminders, ADR-076)
  trimming?: boolean; // a trim is waiting for its turn or running
}
export interface MeetingListItem extends Meeting { has_summary: boolean; speaker_names: string[]; segment_count: number }
export interface MeetingList {
  meetings: MeetingListItem[];
  status: {
    stt: string; busy: string; busy_kind: string; queued: number; summaries_queued: number;
    summary_progress: Record<string, { part: number; parts: number }>; recording: { id: string; recorded_s: number }[];
  };
}
export interface MeetingDetail extends Meeting {
  speakers: Speaker[]; segments: Segment[]; summary: MeetingSummary | null;
  trimmed?: { start_s: number; end_s: number }; // audio a trim took off before / after the meeting (kept, can go back)
}
export interface MeetingHit {
  meeting_id: string; kind: string; start_s: number; speaker: string; text: string; snippet: string; title: string;
  date: string; at: string;
}
/** A place an answer about meetings cites: the meeting and, for a transcript line, the time in it. */
export interface MeetingSource { meeting_id: string; title: string; date: string; kind: string; start_s: number | null; at: string }
export interface MeetingAnswer {
  answer: string; engine: string; context_chars: number; prompt_tokens?: number; meetings_read?: number;
  sources: MeetingSource[];
  corrections?: AskCorrection[];
  scope?: AnswerScope | null;
  chat_id?: string;  // the chat under Recent this question was saved in
  fallback?: boolean;  // no word matched: the answer comes from the newest meetings' notes
  related?: number;    // meetings read because they are one link away (same series, shared topic)
}
/** Only the meetings of one topic, person or recurring series (picked in Meetings -> Graph), or of one folder. */
export interface AskScope { topic?: string; person?: string; series?: string; folder?: string }
/** What a question may @mention (GET /meetings/mentions, ADR-067). */
export interface MentionList {
  people: { name: string; meetings: number }[];
  meetings: { id: string; title: string; date: string; label: string }[];
  series: { title: string; meetings: number; last: string }[];
}
export type GraphNodeKind = "meeting" | "summary" | "person" | "topic" | "note";
export interface GraphNode {
  id: string; kind: GraphNodeKind; label: string;
  meeting_id?: string; archived?: boolean;
  // meeting
  started_at?: string; duration_s?: number; status?: MeetingStatus; summary_status?: SummaryStatus;
  // summary
  gist?: string; engine?: string | null; open_actions?: number;
  // person / topic: the meetings they appear in; a person can also be talked about in a meeting they missed
  meetings?: string[]; mentioned?: string[];
  // topic: other wordings joined into it ("Regression testing challenges" -> "Report regression testing")
  aliases?: string[];
  note_id?: string;
}
export type GraphEdgeKind = "summary" | "attended" | "topic" | "mentioned" | "related";
export interface MeetingGraph {
  nodes: GraphNode[]; edges: { source: string; target: string; kind: GraphEdgeKind }[];
  counts: Partial<Record<GraphNodeKind, number>>;
}
export interface MeetingActionRow extends ActionItem { index: number; meeting_id: string; meeting: string; started_at: string }
export type LocalModelFit = "gpu" | "mixed" | "cpu" | "too_big";
export interface LocalModel {
  name: string; family: string; params: string; size_gb: number; quality: number; note: string;
  installed: boolean; fit: LocalModelFit; in_use: boolean; recommended: boolean;
}
export interface LocalModels {
  catalog: LocalModel[]; other_installed: { name: string; size_gb: number; in_use: boolean; fit: LocalModelFit }[];
  recommended: string | null; current: string; running: boolean;
  hardware: { gpu: string; vram_gb: number; ram_gb: number };
  pull: { active: boolean; model: string; status: string; error: string; percent: number | null };
}
export interface MeetingSettings {
  local_ai: { running: boolean; url: string; model: string; model_ready: boolean; models: string[]; detail: string;
    pull: { active: boolean; model: string; status: string; error: string } };
  obsidian: { vault: string; folder: string; enabled: boolean; detected: string[] };
  summary_quality: "careful" | "fast"; my_name: string; my_name_set: boolean;
  speech_model: string; speech_model_active: string; speech_models: string[]; gpu_speech: boolean;
  transcript_cleanup: boolean; summary_template: string;
  recordings_dir: string; recordings_dir_default: string; recordings_dir_custom: boolean; can_pick_folder: boolean;
  search: { aliases: string[];
    vectors: { enabled: boolean; model: string; ready: boolean; meetings: number; passages: number } | null };
}
export interface VoiceProfile { id: string; name: string; samples: number; updated_at: string }
export interface Reminder { id: string; title: string; due_utc: string; timezone: string; done: number; if_then_cue?: string | null; folder_id?: string | null;
  note?: string | null; tags?: Tag[] }

export interface Alarm {
  id: string; task_id: string | null; title: string; schedule_kind: "ONCE" | "RECURRING"; fire_utc: string | null;
  rrule_days: string | null; local_hhmm: string; timezone: string; audio_mode: "WAV" | "TTS" | "CHIME";
  audio_path: string | null; tts_script: string | null; snooze_min: number; enabled: number;
  ack_state: string; last_fired_utc: string | null; voice: string | null;
}

export interface TimerInfo { state: "STOPPED" | "RUNNING" | "PAUSED"; remaining_ms: number; total_ms: number; started: boolean }

export interface FullState {
  revision: number; ui_state: UiState; page: "FOCUS" | "AGENDA"; active_task: Task | null;
  active_step_id: string | null; timer: TimerInfo; break_remaining_ms: number; tasks: Task[]; parked: Parked[];
  reminders: Reminder[]; alarms: Alarm[]; ringing: { id: string; title: string; hhmm: string; test?: boolean; expires_at_ms?: number | null } | null;
  pending_confirmation: { question: string; items: ScheduledItem[] } | null; done_title: string; timezone: string;
  device: { transport: string; linked: boolean; telemetry: Record<string, unknown>; heartbeat: Record<string, unknown> };
  voice: { status: string; transcript?: string; error?: string; planner_mode?: string };
  error: { title: string; text: string; at: string } | null;
  ack: { id: number; text: string } | null;
  thinking_stage?: string;
  weather: { out_temp_c10?: number; out_hum?: number; out_code?: number; place?: string; updated?: string };
}

export interface Health {
  status: string; device_transport: "SIMULATOR" | "USB_HARDWARE" | "WIFI" | "WIFI_AWAY" | "DISCONNECTED";
  link_state: "TETHERED" | "STANDALONE"; planner_mode: "KIMI" | "AI_NOT_CONFIGURED"; stt_mode: string; tts_mode: string;
  revision: number; device_known?: boolean;
}

export interface PlanStep { title: string; duration_min: number; is_starter: boolean }
export interface ScheduledItem {
  kind: "REMINDER" | "ALARM" | "TASK"; title: string; when_text: string; due_local: string | null; needs_confirmation: boolean;
}
export interface Plan {
  version: 1; intent: string;
  active_task: { title: string; steps: PlanStep[]; if_then_cue: string | null } | null;
  scheduled: ScheduledItem[]; parked: { title: string; source_text: string }[];
  control: { action: string } | null; clarification_question: string | null; needs_confirmation: boolean; summary: string;
}

export interface PlanResult {
  voice_session_id: string; transcript: string; planner_mode: string; plan: Plan; committed: unknown;
}

export interface CalItem {
  id: string; title: string; hhmm: string; kind: number; done: boolean; active: boolean;
  duration_min: number; recurring?: boolean; tags?: Tag[];
  priority?: number; note?: string;
  // kind 4: an event; external = from a synced calendar (read-only here), else made in the app (source "pip")
  external?: boolean; source?: string; location?: string;
  // kind 3: an undecided action item from a meeting
  meeting_id?: string; meeting?: string; index?: number; owner?: string | null; mine?: boolean; exact?: boolean;
}
export interface DayItems { date: string; items: CalItem[] }

export interface VoiceSession {
  id: string; status: string; transcript: string; planner_mode: string; raw_json: string;
  needs_confirmation: number; created_at: string;
}

export interface GpuPack {
  installed: boolean; state: "idle" | "downloading" | "unpacking" | "done" | "error"; done_mb: number; total_mb: number;
  error: string; folder: string; gpu: string; gpu_in_use: boolean; from_python_env: boolean; restart_needed: boolean;
  can_restart: boolean;
}

/** The optional voice (ADR-080): `wanted` = something is meant to be spoken, but there is no voice */
export interface VoicePack {
  installed: boolean; ready: boolean; wanted: boolean; supported: boolean; removable: boolean;
  state: "idle" | "downloading" | "unpacking" | "done" | "error"; done_mb: number; total_mb: number; error: string;
}

export interface Settings {
  planner_mode: string; kimi_model: string | null; stt: string; tts: string; timezone: string;
  transport_setting: string; host_port: number; privacy: string; missed_alarms: string[];
  api_key: { configured: boolean; source: "env" | "keyring" | "none"; hint: string; editable: boolean };
  stt_ready: boolean; stt_loading: boolean; tts_enabled: boolean; piper_voice: string | null; voices: string[];
  alarm_voice_female: string | null; alarm_voice_male: string | null;
  /** PIP's voice for everything it says: a Piper voice or "kokoro:<voice>" (kokoro_voices: when Kokoro is set up) */
  speech_voice: string | null; kokoro_voices: string[];
}

export interface AiUsageDay {
  date: string; calls: number; prompt_tokens: number; cached_tokens: number; completion_tokens: number; cost_usd: number;
}
export interface AiUsage {
  days: AiUsageDay[]; today: AiUsageDay; active_model: string | null;
  month: { calls: number; prompt_tokens: number; completion_tokens: number; cost_usd: number; by_model: { model: string; calls: number; cost: number }[] };
  cap_usd: number | null; cap_used: number | null; cap_state: "OK" | "WARN" | "REACHED";
  prices: Record<string, { input: number; cached: number; output: number }>;
}

export type AwayMode = "listen" | "relay";
export interface AwayInfo {
  enabled: boolean; host: string; port: number; listen_port: number; tls: boolean; available: boolean;
  mode: AwayMode; relay_hosts: string[]; relay_port: number; relay_key_set: boolean;
  listener: { listening?: boolean; port?: number; links?: number; rejected?: number; last_link_at?: number | null; last_peer?: string; error?: string;
    mode?: AwayMode; relay_connected?: boolean; relay_host?: string };
  device: { host?: string; port?: number; tls?: boolean; state?: string; dials?: number; links?: number };
}
/** GET /device/wifi/scan: networks this PC's Wi-Fi adapter sees (pick one instead of typing its name). */
export interface NearbyNetwork { ssid: string; signal: number; bands: string[]; secured: boolean; pip_ok: boolean }
export interface WifiScan { available: boolean; networks: NearbyNetwork[]; error: string }
/** PUT /device/away. relay_key: undefined keeps the stored key (ADR-065). */
export interface AwaySave {
  enabled: boolean; host: string; port: number; listen_port: number; tls: boolean;
  mode: AwayMode; relay_hosts: string[]; relay_port: number; relay_key?: string;
}
export interface NetworkInfo {
  linked: boolean; via: string; paired_on_pc: boolean; known_hosts: string[]; away: AwayInfo;
  wifi: { configured?: boolean; paired?: boolean; state?: string; ssid?: string; ip?: string; host?: string; rssi?: number; client?: boolean;
    via?: string; networks?: string[]; away?: AwayInfo["device"] };
}
export interface FirmwareImage { version?: string; project?: string; date?: string; time?: string; size?: number; error?: string }
export interface FirmwareInfo {
  device: { version: string | null; ota: { slot?: string; built?: string; last?: string; progress?: number } };
  linked: boolean; via: string; available: { build?: FirmwareImage; upload?: FirmwareImage };
  status: { state: "IDLE" | "SENDING" | "REBOOTING" | "DONE" | "FAILED"; progress: number; message: string };
}
export interface WakeInfo {
  enabled: boolean; word: string; words: Record<string, string>;
  device: { enabled?: boolean; ready?: boolean; word?: string; hits?: number; words?: string[] };
}

/** End of day on PIP: from `end` until `start` the next day PIP shows only what's coming up ("HH:MM"). */
export interface DayEndInfo { enabled: boolean; end: string; start: string }

export type Activity = "BRAIN_DUMP" | "CALENDAR" | "FOCUS" | "ALARMS";
export interface Place { name: string; admin1: string; country: string; latitude: number; longitude: number }
export interface WeatherInfo {
  out_temp_c10?: number; out_hum?: number; out_code?: number; place?: string; updated?: string;
  location: Partial<Place>; error: string;
}

// ---- summary formats, re-transcribe (meetings/templates.py) -------------------------------------------------------
export interface TemplateSection { title: string; instruction: string; format: "paragraph" | "list" }
export interface SummaryTemplate { id: string; name: string; description: string; sections: TemplateSection[]; builtin: boolean }
export interface SummarySection { title: string; format: "paragraph" | "list"; content: string | string[] }
export interface SpeechModelOption { id: string; name: string; languages: string }

// ---- recording on this PC / phones (capture/) ---------------------------------------------------------------------
export interface MicOption { id: string; name: string; default: boolean; bluetooth: boolean }
export interface PcRecording {
  active: boolean; kind?: "meeting" | "note"; meeting_id?: string; paused?: boolean; seconds?: number; warning?: string;
  mic?: { name: string; level: number; bluetooth: boolean; error: string };
  pc_sound?: { on: boolean; level: number; error: string };
}
export interface StreamRecording { active: boolean; meeting_id: string; name: string; seconds: number; paused: boolean; connected: boolean; error: string }
export interface RecordingNow { pc: PcRecording; streams: StreamRecording[]; pip: { id: string; title: string; recorded_s?: number }[] }
export interface RecordingSources {
  microphones: MicOption[]; pc_sound: { available: boolean; name: string; bluetooth: boolean }; error?: string;
  pip: { connected: boolean; how: string }; recording: RecordingNow;
  /** The app's microphone (prefs default_mic): "pip", a microphone id, or "" = the system default. */
  default_mic: string; default_now: AppMic;
}
/** What the app's default microphone means right now: PIP, one of this PC's, or nothing to record with. */
export interface AppMic { kind: "pip" | "pc" | "none"; id?: string; name: string }

// ---- connected apps (access/) ----------------------------------------------------------------------------------------
export interface ConnectedApp { id: string; name: string; kind: "app" | "phone"; prefix: string; scopes: string[];
  created_at: string; last_used_at: string | null; last_ip: string | null }
export interface Webhook { id: string; app_id: string | null; url: string; events: string[]; created_at: string;
  last_at: string | null; last_status: number | null; last_error: string | null; secret?: string }
export interface LanStatus { enabled: boolean; port: number; addresses: string[]; hostname: string; urls: string[]; error: string }
export interface AppsInfo { apps: ConnectedApp[]; scopes: Record<string, string>; phone_scopes: string[];
  events: Record<string, string>; webhooks: Webhook[]; lan: LanStatus }
export interface PairCode { code: string; expires_in: number; scopes: string[]; links: string[]; lan: LanStatus }
export interface McpConfig { url: string; stdio: { command: string; args: string[] }; claude_desktop: unknown;
  claude_code: string; generic_http: unknown }
export interface MicLevel { name: string; rms: number; peak: number; verdict: "silent" | "quiet" | "good"; bluetooth: boolean }
export interface SetupStatus {
  done: boolean; record_with: string[];
  pip: { connected: boolean; transport: string; wifi: boolean };
  local_ai: { running: boolean; model: string; model_ready: boolean; pull: { active: boolean; model: string; status: string; error: string } };
  kimi_key: boolean; my_name: string; apps: number;
}

/* The spoken day summary (host daily/, Today -> "Your day"). */
export interface DayQuestion {
  meeting_id: string; meeting: string; index: number; task: string; owner: string; mine: boolean;
  due: string; due_date: string | null; due_time: string | null;
}
export interface DayFacts {
  date: string; weekday: string;
  today: { done: { id: string; title: string; hhmm: string }[]; open: { id: string; title: string; hhmm: string }[];
    steps_done: number; reminders: { title: string; hhmm: string; done: boolean }[]; parked: string[] };
  meetings: { id: string; title: string; outcome: string; decisions: number; actions: number }[];
  tomorrow: { date: string; weekday: string; items: { title: string; hhmm: string; kind: number; recurring: boolean;
    meeting?: string | null }[] };
  questions: DayQuestion[];
}
export interface DaySession {
  status: "idle" | "speaking" | "listening" | "stopping" | "done" | "stopped" | "error";
  started_at?: string;
  output?: "pip" | "pc"; mic?: "pip" | "pc" | "wake" | null; source?: string; waiting: boolean; question?: number | null;
  questions?: DayQuestion[]; lines?: { who: "pip" | "you"; text: string }[];
  answers?: { index: number; action: string; date: string | null; time: string | null }[]; error?: string;
}
export interface DaySettings { voice: string; output: "auto" | "pip" | "pc"; time: string; ask_actions: boolean }
export interface DaySummaryInfo {
  session: DaySession; settings: DaySettings; preview?: { facts: DayFacts; script: string[] };
  history?: ChatSummary[];
}
/** A chat under Recent (host service/chats.py): an Ask PIP conversation or a spoken day readout. */
/** A typo the meeting search read as something else (ADR-068): a word, a person's name or a meeting title word. */
export interface AskCorrection { typed: string; used: string; kind: "word" | "person" | "meeting" }
/** The meetings an answer was limited to; `carried` = named earlier in the chat, not in this question (ADR-070). */
export interface AnswerScope { meetings: string[]; carried: boolean; detail: boolean }
export interface ChatLine {
  who: "pip" | "you"; text: string; engine?: string; sources?: MeetingSource[]; corrections?: AskCorrection[];
  scope?: AnswerScope | null;
}
/** kind "meeting": questions about meetings (their answers keep the places they cite). */
export interface ChatSummary { id: string; kind: "day" | "ask" | "meeting"; title: string; at: string; updated_at?: string; count?: number }
/** `folder`: the meeting folder the conversation's questions keep to. */
export interface ChatThread extends ChatSummary { lines: ChatLine[]; folder?: string | null }
export interface KokoroStatus {
  installed: boolean; files: boolean; ready: boolean; error: string; downloading: boolean; progress: number;
  voices: string[]; default: string; size_mb: number; loaded: boolean;
}
export interface VoicesInfo { piper: string[]; kokoro: KokoroStatus }

/** One row of the Plan tab's backlog (host review/plan.py, ADR-072). key: task:<id> | reminder:<id> | parked:<id> |
 *  action:<meeting>:<index>. state: overdue, parked, to_decide (a meeting item), not_for_me, planned, done. */
export interface PlanItem {
  key: string; type: "task" | "reminder" | "parked" | "action"; id: string; title: string;
  created: string | null; age_days: number; date: string | null; hhmm: string;
  state: "overdue" | "parked" | "to_decide" | "not_for_me" | "planned" | "done";
  accepted: boolean; important: boolean; owner: string | null; mine: boolean;
  source: { kind: string; label: string; meeting_id?: string };
  meeting_id?: string; index?: number; note?: string;
}
export interface PlanBacklog {
  today: string; week_start: string; next_week: string; scope: "week" | "14d" | "all";
  items: PlanItem[]; counts: Record<string, number>;
}
export interface PlanBurn {
  days: { date: string; added: number; finished: number }[];
  week: { added: number; finished: number }; open: number; oldest_days: number;
}
