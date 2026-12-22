# AGENTS.md — working on Pipsphere

Read this before changing anything. It is the map of the project for an AI coding agent (or a new developer):
what PIP is, how the pieces fit, how to build/test/flash, the rules that must not be broken, and the lessons
already paid for. Deeper references: `docs/decisions.md` (ADRs), `debugging_log.md` (BUG-xxx post-mortems; local only, like `development_journal.md`),
`docs/USER_MANUAL.md` (user-facing behaviour), `docs/BRAND.md` (brand: colours, type, shapes, voice; read before UI work), `esp32-s3-rlcd-development-plan-v6.md` (original spec; local only, not in the repository).

---

## 1. What PIP is

**Names (ADR-077):** the app is **Pipsphere**; **PIP** is the robot and the optional ESP32 board. Most users have no board: the
app hides it until one connects. Prompts and defaults stay generic (a teacher or a lawyer), speech is English only.

PIP, the board, is an ADHD-friendly desk companion. Hardware: **Waveshare ESP32-S3-RLCD-4.2** (ESP32-S3-WROOM-1-N16R8:
16 MB flash, 8 MB octal PSRAM) with a **400×300 1-bit reflective LCD**, two buttons (KEY, BOOT), an ES7210 mic +
ES8311 speaker codec, PCF85063 RTC, SHTC3 temperature/humidity sensor and a Li-ion battery. A Windows PC runs the
**host service** (Python/FastAPI) and the **companion app** (React, served by the host), packaged together as
**Pipsphere.exe** (installer, own WebView2 window + tray, ADR-034) or run from the repository by `tools/pip_tray.pyw`.

Meetings can be recorded on PIP, on the PC (any microphone + the PC's own sound) or with a phone, and other
people's apps and AI assistants can connect through a keyed API and MCP (ADR-042/043). The user brain-dumps by voice or text → **Kimi** (Moonshot API) turns it into one focus task of small steps,
parked tangents, alarms and reminders → PIP shows one step at a time with a timer, an animated robot mascot,
today's calendar, weather and alarms (including spoken wake-up alarms).

```
 PIP board (C, ESP-IDF 5.5.5)                PC host service (Python 3.11+, FastAPI)        Companion app (React 19)
 ui_core · mascot rig · gestures ·  ◄─USB─►  device link · state manager (canonical) ·  ◄──►  REST + WebSocket
 timer · protocol (portable C99)     or      Kimi planner · cost meter · STT (whisper) ·         http://127.0.0.1:18421
 + ESP adapters: display, audio,   ─Wi-Fi─►  TTS (Piper) · alarms · weather · SQLite             (served from dist/)
   RTC, battery, USB, Wi-Fi, OTA,  (TCP+HMAC)
   wake word (ESP-SR)
 firmware/sim/sim_rlcd  ◄── same protocol over TCP ──►  (simulator for tests/demos; same portable C core)
```

**The host owns the canonical state** (`host/service/state/manager.py`). The device acts locally first (timer,
alarms it already knows, offline event log) and reconciles idempotently when the link returns.

---

## 2. Rules that must never be broken

1. **Flashing over USB** only via `tools/flash_board.py`, only with `PIP_ALLOW_AUTO_FLASH=1` set *for that one
   command*, and only to a port verified by VID 0x303A / PID 0x1001. Stop the tray app first (it holds COM3).
   Prefer the **in-app updater** (§7) for normal firmware changes; USB flashing is for bootloader/partition-table
   changes and recovery. A factory image backup lives in `backups/` (gitignored) — never delete it.
2. **Secrets:** never print, log, commit or send the Kimi API key (Windows Credential Manager via `keyring`,
   service `pip-companion`). Same for the Wi-Fi link token (`PIP_LINK_TOKEN` in keyring) and the user's Wi-Fi
   password (relayed to PIP once, never stored on the PC). Never overwrite `.env`. Tests set
   `pip_use_keyring=False` so they never touch the real credential store.
3. **Kimi is the only planner** (ADR-013). If it fails, the device shows "AI has left the device" and the words
   are parked — never silently fall back to the local rule engine. Auto model choice must skip
   `highspeed`/`turbo` variants (ADR-018, cost). The monthly AI cap must stop planning when reached.
4. **Git:** commit locally with clear messages; **never push** unless the user asks.
5. **No mocks in production code** (`tools/check_guardrails.py` scans for them). Test doubles live in
   `tests/support/` (e.g. `fake_kimi.py`, a local fake Moonshot server).
6. **Every protocol frame type needs a test** (guardrail) and must exist identically in
   `firmware/components/usb_protocol/include/pip_protocol.h` and `host/service/protocol/frames.py`.
7. **Keep `APP_FW_VERSION` (firmware/main/app_controller.h) and `PROJECT_VER` (firmware/CMakeLists.txt) equal**;
   bump both for every firmware you ship so the app can tell builds apart.
8. No per-file line limit (ADR-012). Match the surrounding style instead.
9. **The repository is public: no personal data.** `git config core.hooksPath .githooks` must be set (pre-commit +
   pre-push run `tools/check_private.py`). Never bypass it with `--no-verify`; if it blocks, remove the data or ask
   the user. Examples, tests and ADRs use fictional people and tasks, never words from the user's meetings or tasks.

---

## 3. Repository map

| Path | What lives there |
|---|---|
| `host/service/meetings/` | Meeting recorder/transcriber + the one worker that also runs summaries (`service.py`), speaker detection + remembered voices (`diarize.py`: neural voiceprints clustered by NME-SC, MFCC fallback) and the voiceprint model (`voice_embed.py`: CAM++ via onnxruntime, numpy front-ends, ADR-038), storage + FTS5 search index (`store.py`), exports md/txt/srt/json (`export.py`), local AI client for Ollama (`local_ai.py`) + the model catalog matched to the PC's GPU/RAM (`models.py`), summaries (`summarize.py`: one pass up to ~1 h; careful mode = think + scan + check + write-up), summaries by another AI agent (`handoff.py`: transcript + prompt out, Markdown reply parsed back in, ADR-036), deadline words -> dates (`due.py`), action-item triage + calendar items (`actions.py`), Obsidian vault writer (`obsidian.py`), questions across all meetings (`ask.py`, ADR-053: local AI gets notes-first routing + transcript passages inside a budget sized to its 8k context, KV-cache-friendly order, cited `[Meeting @ mm:ss]`; Kimi gets the relevant meetings whole; ADR-064: the user's own short forms `aliases.py` (no built-in list, ADR-077), search by meaning `vectors.py` (Ollama `nomic-embed-text`, float32 BLOBs + numpy, fused with FTS5 by RRF, embedded by the meetings worker at the lowest priority), the newest-notes fallback, series/subjects/neighbours/replaced items `links.py`, scope by topic/person/series; ADR-066: "the last meeting", a title or a written date pins the meetings, a named speaker's own lines rank first, unknown words are spelling-fixed from the FTS5 vocabulary, long turns are cut around the match; ADR-067: `@Name` / `@Title` / `@Title (date)` mentions are exact, listed by `GET /meetings/mentions` and picked in the Ask box, `components/MentionMenu.tsx` + `lib/mentions.ts`; ADR-070: a meeting a chat named stays its subject until another is named or the question widens (`chat_scope`, `WIDEN`), detail words get `ASK_PROMPT_DETAIL`, wider passages and a longer answer; ADR-075: local AI reads one meeting per call (`READ_PROMPT` → noted facts → `FACTS_PROMPT`), vectors carry title + date, scored with `tools/eval_ask.py`; ADR-076: `folder` keeps search, links, mentions, graph and saved chats inside one folder, `folder_ids` raises for a folder that is gone). Change log (`changes`) in careful summaries; vault topic + series hubs. Recordings: `data/meetings/<id>.wav`. |
| `host/service/updates/`, `host/service/reports/` | Auto-update and error reports (ADR-056): the signed release manifest (`manifest.py`: format 2, per-platform assets, Ed25519, `TRUSTED_KEYS`), the updater (`updater.py`: check every 6 h, background download, SHA-256 checks, `QuietState` gate, `WindowsInstaller` / `MacInstaller`), the report scrubber (`scrub.py`) and the report bundle + GitHub issue link + opt-in problem list + ideas and sending to the developer's Google Sheet (`report.py`, ADR-078: `tools/feedback_sheet.gs` receives, redeploy it by hand after a change; tests blank `pip_feedback_url`). Version: `service/version.py`. Routes: `api/routes_updates.py`. UI: `components/UpdatesCard.tsx`, `components/ErrorReport.tsx`, `api/updates.ts`. Release: `tools/sign_release.py`, `tools/release.ps1`. |
| `host/service/access/` | Connected apps (ADR-042): keys + permissions + pairing codes (`apps.py`), one ASGI guard for every route (`guard.py`: local Host/Origin checks, key scopes, other machines key-only), the HTTPS home-network listener with a name-constrained local CA (`lan.py`, port 18424), signed webhooks (`webhooks.py`). Routes: `api/routes_apps.py`. MCP server: `mcp_server.py` (tools call the REST API; `/mcp` + stdio via `mcp_stdio.py` / `Pipsphere.exe --mcp` / `tools/pip_mcp.py`). Guide for app builders: `docs/API.md`. |
| `host/service/capture/` | Recording without the board (ADR-043): `pc.py` (any Windows mic + WASAPI loopback; on a Mac CoreAudio mics + a BlackHole-type loopback device, ADR-060; wall-clock mixer, `<id>.tracks.raw` keeps room and call apart for speaker detection), `stream.py` (phones/apps over `WS /ws/record`: PCM16 or WebM/Ogg/MP4 via PyAV). Routes: `api/routes_recording.py`. Phone page: `host/phone/` (served at `/phone`). Wi-Fi pairing client: `device/pair.py` (ADR-045). |
| `host/service/speech/voice_pack.py`, `piper_engine.py`, `piper_launch.py` | The optional voice (ADR-080): Piper is GPL, so it is **never imported or bundled**; it is downloaded on a click (pinned, `pack.py` is shared with `gpu_pack.py`) and runs as its own process (`pip_app.py --piper`). The dev venv's `piper-tts` (requirements.txt) serves development and tests the same way. UI: `components/VoiceOffer.tsx` + `lib/voicePack.ts`; tests use `tests/support/fake_piper.py`. |
| `host/service/notes/` | Notes (ADR-054): Markdown is the source of truth (`notes.body_md`); `markdown.py` parses/writes blocks (headings, lists with indents, to-dos, quotes, callouts `> [!tone]`, dividers, code, toggles), `[[links]]` and `[@mentions](pip:task/<id>)`; `store.py` (folders, nested pages, favourites, recently viewed, backlinks via `note_links`, rename rewrites links, mentions -> `item_links`, FTS5 search); `tagging.py` (tag suggestions, offered not applied); `voice.py` (voice notes: local AI tidy part by part + faithfulness check, rules fallback, never Kimi); `recording.py` (NOTE streams to disk with no limit, 2-minute transcription pieces, crash recovery; started from the app by LISTEN activity 7 + stopped by RECORD_STOP, firmware 1.13+; `import_file` = an uploaded audio file (`POST /notes/import`, raw body) the same way, plus a local-AI summary on top, `voice.py` `summarize` + `summary_ok`). Routes in `api/routes_desk.py`; UI `views/NotesView.tsx` + `components/notes/` (own block editor) + `api/notes.ts`; E2E `tools/e2e_notes.py`. |
| `host/service/daily/` | The spoken day summary (ADR-050): facts + script + answer rules (`summary.py`, no AI), the session that reads it on PIP or the PC and asks about each of today's meeting action items (`session.py`), PC speaker/microphone (`pc_audio.py`). Routes: `api/routes_daily.py`. Optional Kokoro-82M voice: `speech/kokoro.py` (voices named `kokoro:<name>`, CPU only; prefs `speech_voice` = PIP's voice for everything it says). Speech must not slow the local AI: `speech/light.py`. |
| `host/service/meetings/templates.py` | Summary formats: PIP standard (default) + 8 built-ins + the user's own (`<data>/templates/*.json`); a template step adds sections after the standard pipeline. Re-transcribe: `MeetingService.retranscribe` (model per meeting, names carried over). |
| `firmware/main/` | ESP-IDF app. `app_main.c` = FreeRTOS wiring (tasks, adapters, link routing). `app_controller.c/.h`, `app_gestures.c`, `app_frames.c`, `app_report.c` = **portable** state coordinator (also compiled into the simulator and C tests). `dev_config.c` (NVS settings), `net_link.c` (Wi-Fi + TCP server + mDNS + HMAC auth), `dev_ota.c` (firmware updates), `dev_wake.c` (wake word), `dev_portal.c` (setup hotspot page + DNS, ADR-045) are ESP-only. |
| `firmware/components/ui_core/` | 1-bit renderer: primitives (`ui_draw*.c`), fonts (`fonts_gen.c`, generated), icons, header/bar chrome (`ui_chrome.c`), screens (`ui_screens_a/b/c/d.c`; `d` = setup + QR codes via vendored `qrcodegen.c`), PIP rig drawing (`ui_mascot.c`), props (`ui_props.c`), slide transitions (`ui_slide.c`), animated weather icons (`ui_weather.c`), layout constants (`include/ui_layout.h`), the UI model (`include/ui_model.h`). |
| `firmware/components/mascot_renderer/` | PIP rig geometry + scene engine (`mascot.c`) and choreography (`mascot_acts.c`): per-screen act libraries, 2-hour no-repeat history, reactions. Pure C, no drawing. |
| `firmware/components/usb_protocol/` | Wire protocol v1 (framing, CRC, parser, payload structs) + `json_mini` (tiny JSON reader with escape decoding). |
| other components | `usb_transport` (USB Serial/JTAG), `rlcd_display`, `audio_codec`, `rtc_calendar` (PCF85063 + SHTC3), `battery_monitor`, `button_gestures`, `local_timer`, `board_pins`. |
| `firmware/sim/` | `sim_rlcd`: host-native simulator (`--tcp`), batch renderer (`--render-all`), act contact sheets (`--render-acts`), slide frames (`--render-slides`). |
| `firmware/partitions.csv`, `sdkconfig.defaults` | 16 MB layout: nvs, otadata, ota_0/ota_1 (3.75 MB each), `model` (ESP-SR wake words), storage, coredump. `sdkconfig` is generated — edit the defaults and delete `sdkconfig` to regenerate. |
| `host/service/` | FastAPI app (`main.py`), DI container (`services.py`), config (`config.py`, prefs in `data/settings.json`), `api/` routes, `state/` (manager, actions, reconcile, timer), `planner/` (Kimi, schema, local rules library), `speech/` (STT, TTS, voice pipeline), `alarms/` (scheduler, spoken wake-up audio), `calendar/`, `storage/` (SQLite + numbered migrations), `device/` (link, voice out, firmware updater), `transport/` (USB, Wi-Fi, auto, simulator), `ai_cost.py`, `weather.py`, `errors.py`. |
| `host/desktop_ui/` | React 19 + Vite + Tailwind v4. Views: Today, Calendar (Outlook-style), Voice (brain dump), Focus, Plan (ADR-072: waiting items onto this week's days, `review/plan.py` + `/api/v1/plan`), Alarms, Device, Settings. `npm run build` → `dist/` served by the host. Design v3 (`docs/BRAND.md`, ADR-069, polished by ADR-071: bigger type, kind colours, lit keys, clickable meeting source pills on every list): 64 px rail, one `TopBar` per view with one primary, `Panel`/`PanelHeader`/`ListRow` and the controls in `components/ui/`, tokens only from `src/index.css` (no hex, no `rounded-[Npx]`, no native selects/date inputs/checkboxes), single deletes with Undo (`lib/toast.ts`), gradients only G1–G5. |
| `tests/` | `unit/` (pytest), `unit/c/` (C tests via CTest), `integration/` (host ↔ sim over TCP), `protocol/`, `golden/rlcd/` (pixel baselines), `support/` (test doubles). |
| `tools/` | `idf.ps1` (ESP-IDF env), `flash_board.py`, `capture_rlcd.py`, `verify_rlcd.py` (pixel/layout gate), `verify_desktop_ui.py` (Playwright E2E, 15 views), `e2e_stack.py`, `check_guardrails.py`, `generate_fonts.py`, `act_sheet.py`, `pip_tray.pyw` (the desktop app from the repo), `install_windows.ps1` ("Pipsphere (dev)" shortcuts), `build_exe.ps1` + `pip.spec` + `installer/pip.iss` + `smoke_exe.py` (packaged app, ADR-034), `zcc.cmd` + `host-toolchain.cmake` (zig cc for host C builds). |
| `data/` (gitignored) | `pip.db`, `settings.json` (prefs), `logs/pip.log`, `logs/errors.log`, `voices/` (Piper `.onnx`), `alarm_audio/` (pre-rendered wake-up speech), `firmware/upload.bin`. |
| `artifacts/` | Rendered screens (`rlcd/raw`), hardware captures (`rlcd/hardware`), previews, act contact sheets (`rlcd_acts/sheet_*.png`), desktop E2E screenshots. |

---

## 4. Firmware architecture

**Tasks (FreeRTOS)** — core 0: `usb_rx` (6 KB), `net_srv` (6 KB), `audio` (mic capture, speaker playback, wake-word
feeding, silence detection), `wake` (WakeNet detector). Core 1: `ui` (buttons, timer, RTC/battery/SHTC3, mascot
step + render + display flush at ≤20 FPS). One mutex (`s_lock`) guards `s_app`; flash writes (OTA) and socket I/O
happen outside it.

**Portable core** (`app_*.c`, `ui_core`, `mascot_renderer`, protocol, gestures, timer) has **zero ESP-IDF
dependencies** — it is compiled into `sim_rlcd` and the C tests with `-Wall -Wextra -Werror -Wconversion`
(zig cc). Device-only behaviour plugs in through `app_io_t` callbacks (send, chime, capture, diag, play) and the
device-frame interceptor in `app_main.c` (`device_frame()` handles DEVICE_CONFIG / OTA_* / WAKE_TEST).

**Screens** (`ui_render.c` → `ui_screen_for()`): idle "Let's Focus", listening, thinking, focus running, paused,
break, step done, today's calendar, alarm, confirm time, sleep, voice picker, error, meeting, setup (15 in all). Focus and
paused draw a shrinking time pie in the stage corner; the device chimes "5 minutes left" / "Time to wrap up" itself. Layout: header 0–34 px
(24 px bold clock, alarm, indoor and animated outdoor weather; **no link status in the header** — it is in the
bottom bar), PIP stage column x 4–147 (home spot `STAGE_CX/STAGE_FY`, a plain floor line — no isometric tile),
text column x 154–392, inverted bottom bar y 264–299. **The idle screen is PIP's world** (ADR-021, ADR-022): a small
space station (porthole, wall terminal, airlock pillar PIP fetches props from, hazard-striped deck). PIP may use the
whole width (`UI_STAGE_WORLD`), the text sits on a holo-monitor (`BOARD_*` in `ui_layout.h`, x 150–393, y 40–226,
on short legs so the panel gets the most room) and `pose.behind` draws PIP behind the board (only its feet show). Screen
changes **slide** (`ui_slide.c`, driven by `app_render_if_dirty()`): forward in the flow (idle → voice → plan →
focus → done, calendar furthest right) pushes left, back pushes right, alarm/error/sleep drop in from the top;
header and bar switch at once. **PIP does not slide:** pages render without it (`ui_mascot_hide`) and the one PIP
is drawn on top, so it never appears twice. Slide buffers + the shown model (~48 KB) are one heap block (PSRAM on the
device), allocated on first render; without it screens switch instantly.
The board lists TODAY's open items, then **COMING UP** (open items of the next 7 days, from CALENDAR_SYNC
`upcoming`: day, hhmm, title, kind; drawn inverted, white on a chamfered black band, so it never reads as today),
then the date if there is room. **End of day** (ADR-051): from CALENDAR_SYNC `day_end` until `day_start`
(`app_day_over` by PIP's own clock → `ui_model_t.day_over`) the board drops TODAY and the calendar page lists COMING UP. Fonts: DejaVu 11/12/12B/14/14B/16/16B/20B/24B/32B/64 (regenerate with
`tools/generate_fonts.py`; only Latin-1 + `· — … °` are mapped — avoid other UTF-8 in device strings).

**PIP mascot** (ADR-017): `mascot_pose_t` → `mascot_rig()` (cylinder model: yaw reveals profile/back, arms open
into a V when raised) → `ui_draw_mascot()` (clipped to the stage). Scene engine: `mascot_set_mode()` per screen,
acts are pure functions of time in `mascot_acts.c` (tables `IDLE[]`, `FOCUS[]`, ...). A performance is
(mode, act, variant, dir, mood); the idle library offers 480 and none repeats within 2 h (C test simulates 2 h).
**Props never pop:** when the next performance carries different props (or starts far away) the engine plays a
*prop trip* first (`mascot_trip_pose`, state `trip_*` in `mascot_anim_t`): PIP picks up what lies on the floor,
carries everything off the nearest screen edge, swaps it off-screen and walks back in with the new props, setting
floor props down where the act expects them. Acts must therefore leave their props where they end (the ball is
dropped beside PIP, not teleported home); `test_ui` runs 2 h of mode changes and fails on any jump or prop pop.
**PIP acts out the task at hand** (ADR-024): the host classifies each step (`planner/activity.py`, keyword rules,
earliest keyword wins) into an activity - general, write, computer, read, call, clean, exercise, cook, garden, music,
fix, plan, errand, rest - and sends `activity` / `next_activity` / `done_activity` in UI_UPDATE. The app turns the
screen + activity into *scene tags* (`app_scene_tags` → `mascot_set_scene`); every act carries a tag mask
(`ACT_T`/`KITS` in the tables) and only matching acts play: focus = the activity's own acts, pause/done/idle preview =
one "kit" act per activity (`GEAR[]` props), listening = the picked voice activity, thinking = transcribing then
planning, break = its cue in order (stretch, sip water, look far away). Idle stays free play; with a step lined up
every third act previews it. A tag change mid-screen restarts the performance (props via a trip).
**Hands on objects:** `pose.grip` makes the rig put the hands where the object needs them (laptop keyboard deck,
guitar neck + strings; the guitar is strapped to the body) and draws the arms in front; a gripped laptop is drawn
under the arms. The laptop is one 3/4-view model (`mascot_laptop()` in `mascot.c`, used by the rig and `ui_props.c`):
it stands on the floor beside PIP (`LAPTOP_DX`), keyboard toward PIP, screen turned toward you, lid shut while
carried. Book and calendar are always held by their edges (`pip_rig_t.held_c`; a pencil writes on the page). **Easter eggs** (ADR-025): acts tagged `PIP_TAG_EGG` only come from a rare roll in `start_perf`
(idle ~1 in 24, error screen 1 in 3, never twice in 2 h, never while focusing): PIP's relatives "PIP Mk.0" (tin toy)
and "PIP-1960" (mainframe) swap in behind a smoke `puff` via `pose.form`, and an upset PIP hurls its potato battery (monocle + bow tie, no face). All
original designs - do not draw film/game characters.
Idle acts may roam the world (`PIP_BOARD_DX`, `PIP_WORLD_L/R`, `PIP_OFFSCREEN` in `mascot.h`): they may only flip
`behind` while PIP is clear of the board or off-screen, and must start and end at home — `test_ui` checks both.
To add an act: write `static void a_xxx(mascot_pose_t *p, float t, float D, int v, float s, int mood)`, start and
end near the home pose, add it to a table with duration and variant count, run `test_ui` (smoothness + no-repeat)
and look at it: `build/host/sim_rlcd --render-acts artifacts/rlcd_acts && python tools/act_sheet.py`.

**Voice:** KEY hold (or the wake word) → voice picker ("What's it about?": Calendar / Brain dump / Focus / Alarms /
Meeting / Note) → KEY hold records (release ends, 10 min max) **or** saying the wake word again records hands-free (WebRTC
VAD ends it after a 3.5 s pause - 5 s once 20 s were spoken -, 6 s with no speech, 10 min max; a KEY click sends
at once; `APP_QUIET_END_*` in `app_controller.h`). **Meeting**
(ADR-026) records in `UI_STATE_MEETING` until KEY is held again, with no limit; the host stores and transcribes it.
The first wake word now listens at once (AUDIO_START activity 5 = AUTO, `voice_auto`): the host transcribes the first
seconds, `speech/spoken_activity.py` finds a leading activity name, and UI_UPDATE `voice_stream`/`voice_activity`
tells PIP (a MEETING stream is handed to the meeting recorder in place, a NOTE stream to `NoteRecorder`: firmware
1.15+ then records it like a meeting, no pause cut-off). 3 s of silence -> AUDIO_END reason 2 (cancelled) +
the picker (ADR-028). Acknowledgements: the CONFIRM (wake word) and START (activity heard) chimes play *over the live
mic* (the only exception to half-duplex, `audio_write_mono_duplex`), plus a "Got it: <Activity> - go ahead" toast.
BOOT double-click parks the task in progress (ADR-027). KEY double-click on the Paused screen restarts the step at full time and BOOT hold on the calendar page reads the day out loud (ADR-057, `docs/device_sync.md`). Audio: 16 kHz mono PCM16 in 20 ms frames
(AUDIO_START/DATA/END); the activity id rides in AUDIO_START's former reserved u16.

**Wake word** (`dev_wake.c`, ADR-019): ESP-SR WakeNet9 stock models ("Hi ESP" default, "Jarvis", "Computer",
"Hi Joy") in the `model` partition. The mic feeds the detector only while PIP is silent (no self-triggering).
A custom "Hey PIP" is not possible without Espressif's paid training — the user chose stock words.

**Wi-Fi** (`net_link.c`, ADR-019, ADR-035): STA mode, up to 5 saved networks in NVS namespace `pip` (strongest
in range wins, `dev_settings.c`), mDNS `pip-xxxx.local`
(`_pip._tcp`), one TCP client on port 18422. Every connection starts with AUTH_CHALLENGE (16-byte nonce + MAC);
the PC must answer HMAC-SHA256(link token, nonce) within 5 s. The token is delivered **only over USB**
(DEVICE_CONFIG on every USB link-up), so only a PC that was once cabled to PIP can drive it. Replies go back over
whichever link the PC last spoke on (`s_src`).
**Away link** (ADR-035): on another network PIP dials OUT to the PC's public address (`remote` in DEVICE_CONFIG;
Tailscale Funnel with TLS, or a router port forward) after 10 s with no cable and no LAN client. Both sides prove the
token, then every frame is an AES-256-GCM record; the PC listens on 18423 (`transport/away.py`, kind `WIFI_AWAY`).
mbedtls allocates in PSRAM (TLS buffers).
**Relay** (ADR-065): instead, PIP and the PC can both dial a relay the user hosts (`tools/pip_relay.py`, stdlib, one
port); the PC parks a connection there with a relay key (`AwayListener` relay mode, prefs `away_mode=relay`) and the
relay joins PIP's dial to it. The handshake and records above run through it unchanged; no firmware change.

**OTA** (`dev_ota.c`): OTA_BEGIN (size + SHA-256 + version) → OTA_DATA (offset + ≤4000 B, ACK each) → OTA_END
(hash check, `esp_ota_end`, switch boot slot, reboot after 0.8 s). `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE`: the
new image is marked valid after 20 s of healthy running; a crash before that rolls back automatically.

---

## 5. Wire protocol v1 (`pip_protocol.h` ⇄ `protocol/frames.py`)

Frame: `AA 55 | ver(1) | type(1) | flags(1) | seq(u16) | len(u16) | payload | CRC16-CCITT-FALSE(u16)`, little
endian, payload ≤ 4096. Flags: 0x01 ACK required, 0x04 simulator. Parser resyncs byte-wise on bad sync/len/CRC and
on 20 ms idle with a partial frame.

| Type | Dir | Payload / meaning |
|---|---|---|
| 0x00 HEARTBEAT | ⇄ | proto, link mode, flags, uptime, epoch, revision |
| 0x01–0x03 AUDIO_START/DATA/END | dev→host | mic stream (activity in START: 0 brain dump, 1 calendar, 2 focus, 3 alarms, 4 meeting, 5 auto = named after the wake word, 6 answer = asked for by LISTEN, 7 note = a voice note (ADR-054); max_sec 600, 0 = meeting/no limit; END reason 2 = cancelled) |
| 0x04 BTN_EVENT | dev→host | gesture (idempotent by boot id + seq) |
| 0x05 OFFLINE_EVENTS | dev→host | JSON list of offline actions to reconcile |
| 0x06 AUTH_CHALLENGE | dev→host | Wi-Fi only: nonce(16) + MAC(6) |
| 0x07 WAKE_EVENT | dev→host | source (0 mic, 1 test), listening flag |
| 0x10 UI_UPDATE | host→dev | JSON snapshot (`manager.snapshot()`, ≤2 KB): step, timer, toast, error, weather, `activity`/`next_activity`/`done_activity`, `important`, `toast_detail`… |
| 0x11–0x13 AUDIO_*_OUT | host→dev | Piper speech to the speaker; END with flag byte 1 = abort |
| 0x14 PLAY_CHIME, 0x15 ALARM_TRIGGER, 0x16 CALENDAR_SYNC | host→dev | chime id / alarm JSON / today's agenda (8 items, `imp`, kinds 0 task 1 reminder 2 alarm 3 meeting item 4 event) + `today_done`/`today_total` + `upcoming` + alarms + `day_end`/`day_start` ("HH:MM", "" = off) |
| 0x17 DEVICE_CONFIG | host→dev | JSON `{"wifi":{"ssid","password"},"wifi_forget","wifi_clear","token":"hex64","wake":{"enabled","word"},"remote":{"host","port","tls"}}` |
| 0x18 AUTH_RESPONSE | ⇄ | HMAC-SHA256(token, nonce); away link: + PC nonce (48 B), then PIP's proof back (32 B) |
| 0x19–0x1C PAIR_REQUEST/CHALLENGE/CONFIRM/RESULT | ⇄ | Wi-Fi pairing with the code on PIP's setup screen (ADR-045): X25519 + code-keyed HMAC tags, token under AES-GCM; before authentication, only while PIP shows a code |
| 0x20–0x22 OTA_BEGIN/DATA/END | host→dev | firmware update (ACK each) |
| 0x23 WAKE_TEST | host→dev | PCM fed straight into the wake detector (self-test) |
| 0x24 LISTEN | host→dev | open the mic (u16 max_s, quiet_ms, no_speech_ms, activity): activity 0 = a short spoken answer, recorded as AUDIO_START activity 6 = ANSWER (day summary, ADR-050); activity 7 = a voice note on the meeting screen labelled "Note", no pause cut-off, `max_s` an optional cap (0 = none), until KEY hold or RECORD_STOP (1.13+, ADR-054); ACK OK / DENIED when busy |
| 0x25 RECORD_STOP | host→dev | u32 stream id (0 = whatever records): end the recording in progress as a KEY hold would (AUDIO_END reason 0, then transcribed); a meeting started on PIP too; ACK OK / DENIED when nothing records or the id differs (1.13+) |
| 0xE0 SIM_INPUT | host→sim | simulator-only button injection |
| 0xF0 ACK | ⇄ | ref seq, status (0 OK … 5 UNKNOWN_TYPE, 6 FAILED, 7 DENIED) |
| 0xFD DIAG_REPORT | ⇄ | request / JSON report incl. `wifi`, `ota`, `wake` objects |
| 0xFE DUMP_FB | ⇄ | request / framebuffer in 4 chunks (screenshots) |

---

## 6. Host service

- **Startup:** `service/desktop.py` - the desktop app: host service in-process, WebView2 window (closing hides it),
  tray (Open / Start with Windows / Quit), one instance per port (named mutex; a second start shows the window),
  `POST /app/restart`. Runs as **Pipsphere.exe** (packaged) or `tools/pip_tray.pyw` (repo); `python -m uvicorn` via
  `service.main:create_app` for a console. Port 18421.
- **Files** (`service/paths.py`, ADR-034): bundled resources (UI, migrations, icon, firmware image) vs user data.
  User data = `data/` from the repo, `%LOCALAPPDATA%\PIP` when packaged, `PIP_DATA_DIR` overrides. Never build a
  path from `__file__` for user data; use `paths`. The packaged app keeps Whisper models in `<data>/models` and the
  GPU speech add-on (`speech/gpu_pack.py`: pinned + checksummed NVIDIA wheels from PyPI, DLLs only) in `<data>/gpu`.
  Logs: `data/logs/pip.log`; errors + stuck-state reports: `data/logs/errors.log` and the `event_log` table.
- **State:** `DeviceStateManager` (+ `ActionsMixin`, `ReconcileMixin`) — every change calls `changed(kind, …)`,
  which bumps the revision and fans out to the WebSocket hub and the device link (pushes UI_UPDATE + CALENDAR_SYNC).
  A 1 Hz tick runs timers, test-ring expiry, ack expiry and the stuck-state watchdog.
- **Planning:** `speech/pipeline.py` (voice) and `/tasks/plan` (text) → `Services.planner()` (checks the AI budget,
  resolves the model) → `KimiPlanner.plan()` (strict JSON schema `planner/schema.py`, one repair retry) →
  `manager.commit_plan()` (tasks, parked notes, alarms incl. spoken wake-ups, reminders, confirmation toast).
- **Cost meter** (`ai_cost.py`): every Kimi call's `usage` is priced (editable per-model prices, defaults
  k3.1-pro $2 / $0.20 cached / $10 per M tokens) into `ai_usage`; optional monthly cap → `BudgetExceeded`
  → device error "AI budget reached".
- **Meetings** (ADR-026): activity-4 streams go to `MeetingService` (WAV on disk, gap fill, crash recovery, own
  faster-whisper instance `pip_meeting_model`, 10-min windows, numpy speaker detection, remembered voices, optional
  summary). API under `/meetings` + `/voices`; WebSocket event `meeting_updated` (status, progress,
  summary_status, summary_part/parts).
- **Meeting summaries, Obsidian, questions** (ADR-031): a summary is made only when the user asks (Generate note,
  `POST /meetings/{id}/summarize`; never after a transcription or trim by itself, ADR-062), **on this PC** by default
  (Ollama, `meetings/local_ai.py` + `summarize.py`, default model `gemma4:e4b` (ADR-041); prefs `local_ai_model`;
  `PIP_LOCAL_AI_URL`). The meetings worker runs transcriptions first; summaries go part by part
  and yield between parts to a new transcription or a voice command (overlay LISTENING/TRANSCRIBING). A failed
  local summary never falls back to Kimi. Each meeting is written to the Obsidian vault (prefs `obsidian_vault`,
  `obsidian_folder`): note + transcript + index + action items; user text under the marker and ticks survive.
  Careful mode (default), action-item triage and archive: ADR-032. Action items: `PATCH /meetings/{id}/actions/{i}`,
  `POST /meetings/{id}/actions/convert` (task/reminder/park), `POST /meetings/{id}/archive`; `/calendar` adds undecided
  dated items as kind 3 (`others=true` for other people's). Ollama needs `OLLAMA_FLASH_ATTENTION=1` and
  `OLLAMA_KV_CACHE_TYPE=q8_0` (user env; on a Mac `launchctl setenv`, ADR-060) for the 16k context on the 8 GB GPU. Meeting speech: NVIDIA Parakeet-TDT-0.6B v3 on the
  GPU, CPU as fallback (`speech/parakeet.py`, onnx-asr + onnxruntime-gpu 1.24.4 = CUDA 12, 2.5 GB pinned download, Whisper
  fallback, vocabulary phrase boosting in `speech/boost.py`; ADR-039/040; VAD pieces joined into <= 20 s chunks so the
  model has context, lines still break at pauses, ADR-046); Whisper `large-v3-turbo` on
  the GPU stays selectable (CUDA wheels `nvidia-cublas-cu12`/`nvidia-cudnn-cu12`, DLL path set in `speech/stt.py`).
  Model downloads go through `webclient.download_client()` (the OS certificate store: Windows, or the macOS Keychain).
  Another AI agent (ADR-036): `GET /meetings/{id}/export?format=ai` (prompt + transcript), `GET /meetings/summary-prompt`,
  `POST /meetings/{id}/summary/upload?source=` (Markdown reply -> the summary, engine `upload/<source>`).
  `GET /meetings/search` (FTS5, no AI), `POST /meetings/ask` (one scope, every meeting; local: retrieval within `prompt_budget(8192)`, never a whole transcript; Kimi: whole relevant meetings; `save`/`chat_id` keep it as a chat of kind `meeting`, ADR-053), `GET /meetings/graph`
  (`meetings/graph.py`: meeting/summary/person/topic nodes, the Obsidian links; a person's name is never a topic
  ("mentioned" edge), near-identical topics merge, related topics link, `topic_catalog()` feeds the summarizers -
  ADR-037; drawn by the Meetings -> Graph tab,
  `components/MeetingGraph.tsx` + `lib/forceLayout.ts`, no graph library), `GET /meetings/actions`,
  Settings `GET/PUT /settings/meetings`, `POST /settings/local-ai/pull`. Tests use `tests/support/fake_ollama.py`
  and conftest points `PIP_LOCAL_AI_URL` at a closed port so a real Ollama is never touched.
- **Nudges** (`alarms/nudges.py`, ADR-029): due reminders and task start times -> toast + chime + speech.
  Personal vocabulary (prefs `vocabulary`) feeds Whisper `hotwords` and the Kimi request.
- **Speech:** faster-whisper `small.en` for voice (CUDA float16 when the cuBLAS/cuDNN wheels load, else CPU int8),
  beam 5 on the GPU / greedy on the CPU, silence phantoms dropped; transcripts and voice commands are cleaned of
  fillers and stutters (`speech/cleanup.py`, ADR-033; raw meeting text kept in `meeting_segments.raw_text`).
  Migration comments must not contain `;` (the runner splits statements on it). Piper voices in `data/voices`. Spoken alarms
  are pre-rendered to `data/alarm_audio/` at creation; ring sequence = device chime → script → chimes every
  2.5 s for 60 s, aborted the moment the alarm is dismissed.
- **Device link** (`device/link.py`): `make_transport()` → `AutoTransport` (USB when plugged in, else PIP's away
  link if it dialed in (`AwayListener`, prefs `away_*`, `GET/PUT /device/away`), else Wi-Fi to the last reported IP /
  mDNS name, hops back to USB within 5 s of plugging in), `SimTcpTransport`, `WifiTransport`.
  `link.request()` sends with ACK and awaits it by sequence number. On link-up `Services._on_link_up` sends
  DEVICE_CONFIG (token only over USB); `_on_diag` remembers PIP's Wi-Fi address.
- **Firmware updater** (`device/firmware.py`): validates the image (`esp_app_desc_t` project must be
  `pip_firmware`), streams OTA frames, detects completion by a new `boot_id` (USB reconnects too fast to see a
  drop). Sources: `firmware/build/pip_firmware.bin` (latest local build) or an uploaded `.bin`.
- **API** (all under `/api/v1`): health, state, tasks/steps/timer/plan/commit, calendar, reminders, parked,
  confirmation, alarms (+ test, ack, script), voice sessions, speech (preload, say, say.wav), settings (API key,
  Kimi model, preferences), ai (usage, budget, prices), weather, device (diagnostics, framebuffer.png, network,
  wifi, wake, wake/test, day (end of day, ADR-051), simulate-button), firmware (status, upload, update), error/dismiss, diagnostics/export, updates (status, settings, check, install,
  dismiss), reports (settings, problems, preview, `{id}`/save, reveal; ADR-056).
  WebSocket: `/ws/events`.
- **Lists and chats are one source each:** every page that lists a day's items reads the host's `/calendar` day items
  (`desktop_ui/src/lib/agenda.ts`: tasks, reminders, alarms, meeting items to decide, synced events); the full state
  carries open overdue tasks too. Ask PIP conversations, questions about meetings (kind `meeting`, opened on their own page `/meetings/ask/<id>`, answers keep their sources) and spoken day readouts are one chat list in SQLite
  (`service/chats.py`, `/api/v1/chats`, event `chats_updated`; closed to connected apps' keys) shown under Recent.
- **DB:** SQLite WAL, migrations `storage/migrations/NNN_*.sql` applied in order (current: 001–026). Add a new
  numbered file; never edit an applied one.

---

## 7. Build, test, flash, verify (Windows PowerShell, repo root)

```powershell
# Python + tests
.venv\Scripts\python -m pytest tests -q
.venv\Scripts\python -m ruff check host/service tests
# Host C build (portable core, simulator, C tests) - cmake/ninja from the ESP-IDF tools dir
$b="$env:USERPROFILE\.espressif\tools\cmake\3.30.2\bin"; $env:PATH="$b;$env:USERPROFILE\.espressif\tools\ninja\1.12.1;$env:PATH"
cmake --build build/host; ctest --test-dir build/host
# Screens: render all 15, then the pixel/layout gate (update goldens only after looking at the renders)
build\host\sim_rlcd.exe --render-all artifacts/rlcd; .venv\Scripts\python tools\verify_rlcd.py --strict
# Desktop app
cd host/desktop_ui; npx tsc --noEmit -p tsconfig.app.json; npx eslint src; npm run build; cd ../..  # `-p .` checks nothing (references only)
.venv\Scripts\python tools\verify_desktop_ui.py     # 18 views + end-to-end flows against the simulator (setup wizard pre-dismissed)
.venv\Scripts\python tools\check_guardrails.py --skip-builds
# Firmware (ESP-IDF 5.5.5 at C:\esp\esp-idf-v5.5.5). NOTE: idf.ps1 changes the current directory - use absolute paths after it.
.\tools\idf.ps1 build
```

**Packaged app (Pipsphere.exe + installer, ADR-034):** bump `version` in `host/pyproject.toml`, then
```powershell
powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1   # UI -> PyInstaller -> smoke test -> Inno Setup
```
Output: `build/app/dist/Pipsphere/` (~350 MB) and `build/app/Pipsphere-Setup-<version>.exe` (~110 MB). Rebuild after building new
firmware (the image is bundled for the updater). `tools/smoke_exe.py <exe> --gpu` also checks CUDA with the add-on.
Runtime dependencies belong in `host/requirements-runtime.txt` (what gets bundled); a new lazily imported module
or data file may need an entry in `tools/pip.spec`. Install over the old version to update; data is kept.

**Releasing an update (ADR-056):** bump `version` in `host/pyproject.toml`, write the release notes to a file, then
```powershell
powershell -ExecutionPolicy Bypass -File tools\release.ps1 -NotesFile notes.md   # build, sign, DRAFT release (gh)
```
The manifest points at a second copy named `PIP-Setup-<version>.exe`, the only name 1.4 accepts (ADR-077); upload both.
It never publishes or pushes: review the draft on GitHub, then publish it with the `gh release edit` line it prints
(only then do installed copies see it). `-DryRun` builds and signs without touching GitHub. The signing key lives in
the OS credential store (`tools/sign_release.py new-key`, service `pip-release`) or `PIP_RELEASE_KEY`; never in the
repository. Back it up once with `sign_release.py backup-key <file>` and keep the file offline. Mac: add the `.dmg`
with `sign_release.py sign --merge PIP-update.json --asset macos=build/app/PIP-<version>.dmg` and re-upload the manifest.

**macOS app (Pipsphere.app + .dmg, ADR-060):** on a Mac with `.venv` on Python 3.11+ and Node.js 20.19+:
```bash
tools/build_mac.sh          # UI -> PyInstaller (same pip.spec) -> sign -> smoke test -> build/app/Pipsphere-<version>.dmg
tools/build_mac.sh --release   # refuses to finish without Developer ID signing + notarization (a published .dmg)
.venv/bin/python tools/pip_tray.pyw   # or run it from the repository (window + menu bar icon)
```
Output: `build/app/dist/Pipsphere.app` (~230 MB) and the `.dmg` (~100 MB). Data: `~/Library/Application Support/PIP`.
The script also leaves a copy named `PIP-<version>.dmg`: 1.4's updater accepts only that name (ADR-077; Intel builds
get `-x86_64` and are not release assets). Signing (ADR-060 part 2): `PIP_SIGN_IDENTITY` = the *Developer ID
Application* certificate → every Mach-O file, then the app, signed inside-out with the hardened runtime and
`tools/macos/entitlements.plist`; `PIP_NOTARY_PROFILE` (or `PIP_NOTARY_KEY`/`_KEY_ID`/`_ISSUER` in CI) → the `.dmg`
is notarized and stapled. Without them: ad-hoc, for this Mac only. CI for both systems: `.github/workflows/build.yml`,
manual trigger only (the owner decides about push/PR triggers and the signing secrets).
Mac code paths read `sys.platform` when called, so `tests/unit/test_platform_mac.py` covers them on Windows too; what
only a real Mac can verify is listed at the end of ADR-060.
A `host/desktop_ui/node_modules` installed on Windows (e.g. a copied folder) lacks the Mac's native build tools
("Cannot find native binding"): delete it and run `npm ci` on the Mac; the lockfile has every platform.

**Updating firmware on the board:** bump the version (rule 7), build, then either
- app: Device → Firmware → *Update PIP* (or `POST /api/v1/firmware/update {"source":"build"}`), ~25 s over USB; or
- USB flash (partition/bootloader changes, recovery): stop the tray app (packaged: `Stop-Process -Name Pipsphere`; repo:
  `Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | ? CommandLine -match pip_tray | % { Stop-Process -Id $_.ProcessId }`),
  `$env:PIP_ALLOW_AUTO_FLASH="1"; .venv\Scripts\python tools\flash_board.py; Remove-Item Env:PIP_ALLOW_AUTO_FLASH`,
  then relaunch: `Start-Process .venv\Scripts\pythonw.exe -ArgumentList '"tools\pip_tray.pyw"','--background'`.

**Looking at the real screen:** `GET /api/v1/device/framebuffer.png` while the host runs (or
`tools/capture_rlcd.py --prefer-hardware` when the host is stopped). **After a crash:** stop the tray app and run
`.\tools\idf.ps1 -p COM3 coredump-info` (core dumps are stored in flash). Uptime and `reset_reason` are in
`GET /api/v1/device/diagnostics`.

**Hardware verification checklist for firmware changes:** board links (health `link_state` TETHERED), uptime keeps
growing for ≥ 90 s with `reset_reason` POWERON/USB/SW (never PANIC/WDT), free internal heap stays > 30 KB, a
framebuffer capture looks right, `dropped_audio_chunks` stays 0 after `/speech/say`.

---

## 8. Lessons already learned (read before you repeat them)

- **Stack sizes:** the DIAG report grew to ~1.4 KB and overflowed the 4 KB `usb_rx` stack, corrupting the USB
  driver's mutex → PANIC loop (fixed: static buffers, 6 KB stacks, stack canary on). Anything big in code reached
  from the link rx tasks must be static or heap.
- **Internal RAM is tight** with Wi-Fi + WakeNet (~38 KB free): `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=4096` and
  Wi-Fi/LWIP in PSRAM. Check `free_heap_b` after changes.
- **Encoding:** shell heredocs mangled `\x..` escapes and inserted control characters (BUG-007). Write patch
  scripts to files, or use an editor tool; grep the result for stray bytes. Device strings must stay ASCII or the
  mapped Latin-1 glyphs.
- **Sync FastAPI routes run in a thread pool** — anything that creates asyncio tasks must be `async def`.
- **USB reconnects in < 1 s** after a reboot: detect device restarts by `boot_id`, not by waiting for a link drop.
- **A rebooted PIP is blank until the host re-sends everything** (UTC clock, no weather/alarm/agenda). USB reconnects
  inside the link grace period, so there is no link-down/up after an OTA or watchdog reset. `DeviceLink` resyncs when
  the heartbeat uptime goes backwards or the device's `state_rev` lags the host's for 3 s (BUG-016).
- **The SHTC3 failed about every other read** in its wake/measure/sleep cycle on the shared I2C bus, and one miss
  hid the header's indoor reading for 30 s (BUG-017). The sensor now stays awake, reads retry 3x, a miss is retried
  after 2 s, and the app keeps the last good value for 5 min. `env.ok`/`env.fail` in DIAG count reads since boot.
- **Windows occasionally drops PIP's COM port for a moment** ("ClearCommError ... device does not recognize the
  command", seen even before Wi-Fi existed). Never treat that as "unplugged": `AutoTransport` re-opens USB while
  the port is enumerated, uses Wi-Fi only when the cable is gone (or the port is unusable for 10 s), and moves back
  to USB in place. The device answers over USB whenever the PC spoke over USB in the last 3 s (BUG-015).
- **Only the transport's reader thread closes and reopens the link** (BUG-023): a sender that closed the serial port
  on a write timeout (PIP rebooting after OTA) killed the reader mid-read, and nothing ever reconnected. Senders only
  mark the link down; `_run` catches every exception. Never open PIP's port with pyserial defaults (DTR/RTS reset
  the board) - use `open_serial()`.
- **Kimi:** k3 models reject `temperature`, sometimes wrap JSON in a list or code fence (`extract_json`), count
  hidden reasoning tokens as output (budget accordingly), and planning takes 18–38 s (watchdogs: host 150 s for
  THINKING, device 180 s).
- **Golden images** change whenever the UI does: render, *look at the PNGs*, then
  `verify_rlcd.py --strict --update-golden` (delete stale baselines first).
- `sdkconfig` keeps old values: after editing `sdkconfig.defaults`, delete `firmware/sdkconfig` before building.
- **Heredocs again:** a `\b` inside a bash heredoc'd Python patch landed in a regex as a literal backspace byte (the
  BUG-007 class). Patch scripts with backslashes go in files written by the editor tool, then scan for control bytes.
- **faster-whisper's `decode_audio` breaks with PyAV 19** (`metadata_errors` kwarg). The meeting importer decodes
  itself (`decode_to_pcm16`: `wave` for WAV, PyAV resampler otherwise); always pass numpy audio to Whisper.
- **Local AI context:** a 4.2-characters-a-token estimate let an hour of transcript ("This meeting") overflow
  Ollama's 16k context (HTTP 400 "prompt is longer than the context length"): names, times and short words tokenize
  nearer 3.3. Questions now estimate 3 characters a token, use one fixed `num_ctx` (a new size reloads the model)
  and retry once at half the room (ADR-053). Never send a whole transcript to the local model.
- **A transcript word that is wrong everywhere is usually clean-up, not the speech model** (ADR-063): one-letter
  near-misses turned "call"/"case" into a vocabulary acronym in every meeting. Check `raw_text` first; near-misses are
  for names only. Anything that rewrites a transcript must carry `raw_text` along.
- **Speaker features are noise-sensitive:** never normalise per meeting (one voice got split into 8); use the fixed
  within-speaker scale in `diarize.py` and re-run the Piper-voice tests in `tests/unit/test_meetings.py` after changes.
- **MFCC voiceprints split one person into several speakers** on real meetings (28 % same/other EER across
  meetings). Neural voiceprints fixed the features, but a fixed cosine merge distance still over-split short noisy
  lines into dozens of speakers: count speakers with NME-SC (eigengap), not a threshold (ADR-038). Score speaker
  changes on AMI (true labels), not only on the user's meetings - their saved labels began as the old method's
  output, so they flatter it.

---

## 9. Status and known gaps (keep this section current)

- Verified on hardware: display/animations, buttons, voice capture → Whisper → Kimi, Piper speech, spoken alarms,
  toasts, in-app OTA over USB (both slots) **and over Wi-Fi** (~30 s, PIP rejoins Wi-Fi ~9 s after reboot),
  the Wi-Fi link end-to-end (mDNS, HMAC handshake, wrong token rejected, screen capture, speech streaming,
  wake test), cable preference (8 min with both links up: zero link changes), wake-word detection ("Hi ESP",
  "Jarvis" via WAKE_TEST; live "Hi ESP" by the user), cost meter against the real Moonshot API.
- Cable pulled: the host moved to Wi-Fi 0.1 s later without a visible disconnect; PIP kept working on battery
  (screen, speech with 0 dropped chunks, link stable).
- Firmware 1.3.2 (space-station room, prop trips, short-legged board with COMING UP, one PIP during slides) on
  hardware via in-app OTA; after the reboot the host resynced on its own (header: local time, alarm, weather; board:
  today + coming up + date; `artifacts/rlcd/hardware/hw_idle_world_v132.png`).
- Firmware 1.4.0 (task-specific acts) on hardware: with the step "Put the tools or files…" (→ computer) PIP
  played free acts and, every third act, fetched the laptop and pointed at "Next: …" on the board
  (`artifacts/rlcd/hardware/hw_next_up_v140.png`).
- Firmware 1.5.1 (1.5.0 + potato battery): indoor reading steady (48/48 samples over 4 min, `env` 9 ok / 0 fail; before: 24/46 missing),
  hands on laptop keys and guitar, easter eggs; 254 s uptime, heap 36 KB.
- Firmware 1.7.0 (1.6.0 meeting recording, 10-min messages, time pie + cues, BOOT 2x park; 1.7.0 activity named
  after the wake word): see the hardware notes below. Host: meetings verified end-to-end with real faster-whisper on synthetic voices
  (12/12 lines attributed) and in the Playwright flow; a real-room meeting with real people is not yet tested.
- Firmware 1.7.2 (wake-word acknowledgement chimes over the live mic + "Got it" toast, 3.5 s / 5 s end-of-speech
  pause, KEY click sends, BUG-019) on hardware via in-app OTA over USB (ota_1): 150 s uptime, reset SW, heap 34 KB,
  0 dropped chunks after `/speech/say`, screen correct. The chimes over a live mic and the 3.5 s pause still need a
  real spoken wake-word test.
- Firmware 1.7.1 (laptop redrawn in 3/4 view with a visible screen; book/calendar held by their edges, BUG-018):
  on hardware (it was running before 1.7.2 replaced it).
- **Not yet verified on hardware:** an actual rollback (needs a deliberately broken image), hands-free recording
  end-of-speech timing in a real room, a slide transition and a full prop trip watched on the panel (needs a
  real button press / a minute of idle play; `simulate-button` is simulator-only).
- Packaged app (ADR-034) 1.0.0: `smoke_exe.py` passes (also `--gpu`: Whisper on cuda/float16 with the add-on DLLs),
  window + in-app restart, silent install/uninstall. **Not yet:** the installed PIP.exe linked to the board (the
  dev tray holds COM3; needs the switch-over with `--import-data`), the real 1.3 GB GPU pack download from PyPI.
- Local meeting summaries / Obsidian / questions (ADR-031/032): unit tests + Playwright against a fake Ollama, and
  tuned on two real meetings with Ollama 0.40 + qwen3:8b on the RTX 3070 (careful ~2 min per meeting). Quality is
  close to Kimi's but varies run to run (ADR-032). Default model since ADR-041: `gemma4:e4b`, compared with qwen3:8b
  on all 7 real meetings: ~1.5 min per meeting, no invented deadlines, fewer but cleaner action items. `test_voices_are_told_apart[voices2]` fails about 1 run in 4:
  Piper synthesis is random (noise sampling), not a diarization change.
- To exercise the app over Wi-Fi while the cable stays plugged in, start the host with `PIP_TRANSPORT=wifi`.
- Firmware 1.8.0 (ADR-035: several saved networks, away link with TLS) on hardware via in-app OTA: the 1.7 home
  network carried over into the saved list; 95 s uptime, reset SW, heap 35.6 KB (link buffers moved to PSRAM;
  1.7.2 had 33.7 KB). Away link on hardware (plain TCP, PC's LAN address, tray stopped): PIP dialed in 9.2 s after
  USB went quiet, DIAG + a 15 KB framebuffer through the sealed records, 40 s with 0 disconnects. The first 1.8.0
  build panicked at boot (DIAG over USB before `net_link_init` made its lock) and rolled back by itself.
  **Not yet on hardware:** choosing between two networks in range, a dial from a really foreign network, and TLS
  through a real Tailscale Funnel.
- Speaker detection (ADR-038): CAM++ voiceprints + NME-SC verified on AMI and on a copy of the user's database
  (upgrade of 7 meetings in 68 s, right count in 6 of 7). **Not yet:** a new real meeting recorded and checked by
  ear. Transcription: Parakeet-TDT-0.6B v3 (AMI far-field 34.8 vs Whisper's 46.3 % WER) is the meeting default
  (ADR-039), on the GPU since ADR-040 (28-min meeting in 36 s), with vocabulary boosting. **Not yet:** the packaged
  PIP.exe rebuilt (onnx-asr, onnxruntime-gpu, the bigger GPU pack), the planned fine-tune on corrected meetings.
- Firmware 1.8.1 adds frame timing to DIAG (`ui`: frames/fps10, render/lock/convert/spi µs as [avg,max], `overlap`
  = flushes that began while the previous SPI transfer still ran; reset on every report). Idle world on hardware:
  ~18 FPS, render 26 ms, convert 10 ms, SPI 12 ms at 10 MHz, app lock held up to 27 ms, overlap 0.
- Firmware 1.8.2: shapes fill as byte-wise row spans (`fb_span`), glyphs blit by byte shifts, the panel conversion
  works on bytes (`ui_core/rlcd_convert.c`, checked against the per-pixel mapping in `test_ui`). Same pixels:
  `sim_rlcd --bench 120` hashes 33,600 frames, unchanged (`6569ba8a04e18f56`). Idle on hardware: ~19.4 FPS,
  render 8.6 ms, convert 2.7 ms, lock max 10 ms (UI CPU ~22 % of core 1, was ~65 %). Next: SPI 12 ms is now the
  largest part (20 MHz untested), then a cached page (PIP alone is ~20 % of the idle render).
- Firmware 1.9.1 (ADR-045: Set up PIP menu, Wi-Fi hotspot + QR + captive page, WPS, pairing a PC over Wi-Fi)
  on hardware via in-app OTA over USB (1.9.0 on ota_0, then 1.9.1 on ota_1): reset SW, Wi-Fi up, ~19 FPS, 0 dropped
  audio chunks, idle heap 33.8 KB (1.9.0 with static portal buffers: 29.9 KB, under the line). **Not yet on
  hardware:** the hotspot page from a real phone, WPS with a real router, pairing a second PC - they need button
  presses on the board. The setup QR decodes to the hotspot credentials (OpenCV on the render).
- Connected apps / MCP / phones / PC recording (ADR-042/043): unit tests (keys, guard, pairing, webhooks, MCP tools,
  PC capture with a test source, phone stream PCM + WebM), real capture checked on this PC (built-in mic + loopback,
  2.7 s in 3 s, both tracks). **Not yet:** a real iPhone/Android recording through the phone page (needs the
  certificate installed on a phone), a real Teams call through loopback, the packaged PIP.exe rebuilt with
  mcp/soundcard (spec updated).
- Long-meeting summaries: part-by-part notes beat map-reduce on 5 real meetings (ADR-044).
- Day summary (ADR-050): unit tests (answer rules, script, a whole session over the API, PIP's mic via LISTEN incl.
  the old-firmware fallback; C tests for LISTEN) and a real run on this PC (Piper through the speakers, the
  microphone listening and timing out, a reminder made). LISTEN shipped in firmware 1.11.x (on the board, but a
  spoken answer through PIP's mic is **not yet tested**). Kokoro on this PC: full-precision model on the CPU
  (~2x real time on 2 threads, no VRAM; int8 was slower than real time). Piper is the recommended voice: speech
  runs on 2 threads at the lowest priority and Kokoro steps aside while local AI works (`speech/light.py`, ADR-050).
- Firmware 1.11.0 (COMING UP inverted, end of day ADR-051, + LISTEN) on hardware via in-app OTA over USB (ota_0):
  233 s uptime, reset SW, heap 33.8 KB, 0 dropped chunks after `/speech/say`, ~19 FPS; end of day switched the
  board both ways on PIP's own clock. 1.11.1 (wider day/time gap on the end-of-day calendar page) on hardware via
  OTA (ota_1): 125 s, heap 33.8 KB, 0 dropped chunks, ~20 FPS; its update exposed BUG-023 (host never reconnected),
  fixed in the transport. **Not yet on hardware:** the end-of-day calendar page itself (needs a real KEY double press).
- Wake word: stock Espressif words only; a custom "Hey PIP" needs a trained model (paid service) or a PC-side
  detector (rejected by the user in favour of on-device privacy).
- macOS (ADR-060): PIP.app 1.3.0 built on Apple silicon (macOS 27); `smoke_exe.py` passes (service, UI, MCP,
  4 CoreAudio microphones, Whisper small.en on cpu/int8, second start hands over). From the repository: window +
  menu bar icon, in-app restart in 3 s; 298 unit/protocol tests pass. **Not yet:** the board over USB/Wi-Fi to a
  Mac, Piper voices on the Mac, a Developer ID signature + notarization, a universal build.
  Production pass (ADR-060 part 2, written on Windows, not yet run on a Mac): signing + notarization in
  `build_mac.sh`, BlackHole as the PC-sound track, Apple-silicon memory in the local-AI model advice, speech at QoS
  "utility", Finder reveal, login item via Launch Services, CI workflow (manual). Unit tests pass on Windows.
- Notes editor + voice notes (ADR-054): unit tests (Markdown round trip, links/backlinks/rename, mentions, search,
  tag suggestions, voice notes through the fake Ollama incl. the faithfulness check and rules fallback, NOTE
  routing) and the desktop E2E (`tools/e2e_notes.py`: `/` commands, `[[` link, `@` mention, drag, backlinks, a voice
  note on the simulator). **Not yet on hardware:** the Note row on PIP's picker (firmware 1.12.0, not flashed) and
  a voice note spoken into PIP's mic with the real local AI tidying it.
- Firmware 1.12.0 (ADR-057, `docs/device_sync.md`: calendar page with a lit date band, done count, day meter and
  the next item as hero; `!` for important items; event and meeting-item marks; reminder notes under the toast;
  KEY 2x on Paused = Restart; BOOT hold on the calendar = read my day; the Note picker row, activity 7) on hardware
  via in-app OTA over USB (ota_0): 117 s uptime with no reboot (reset SW), heap 33.7 KB, 0 dropped chunks after
  `/speech/say`, ~19 FPS, the board shows "TODAY 0/3". **Not yet on hardware:** Restart, read my day and the Note
  row chosen with real button presses, and a reminder note on the panel.
- Firmware 1.13.0 (LISTEN activity 7 = a voice note from the app until stopped, RECORD_STOP 0x25; ADR-054): C tests
  (`test_app`: note on the meeting screen, no pause cut-off, bumps ignored, wrong stream / nothing recording denied,
  cap, KEY hold, a meeting and a voice message stopped too, old answers unchanged; `test_protocol`), the simulator
  over TCP (LISTEN note -> AUDIO_START activity 7, `--mic` audio, RECORD_STOP -> AUDIO_END with the sample count).
  Built, **not yet on the board** (the update is the user's call).
- Updates and error reports (ADR-056, app 1.4.0): unit tests (manifest signatures and tampering, versions, the quiet
  gate, the download/install flow with a fake installer, the scrubber on a fixture full of fictional personal data)
  and the desktop E2E. **Not yet:** a real update from one published release to the next (needs the first signed
  release; the release key was made in this PC's credential store, id `fd75acb9`, and must be backed up), the Mac
  install path on a Mac, an Authenticode certificate for the Windows installer.
- Firmware 1.14.0 (ADR-061: Step done screen leads with UP NEXT in a framed module; the finished step is one line):
  rendered and golden updated, built, **not yet on the board** (the update is the user's call). App: +5 min, Up next
  on Focus, Notes folder colours / Tutorial folder / sticky sidebar; checked in the browser against the simulator.
- Firmware 1.15.0: wake word + "Note" turns the same stream into a voice note like "Meeting" does (meeting screen
  labelled Note, no pause cut-off, no limit, KEY hold / RECORD_STOP ends it; the host hands the stream to
  `NoteRecorder`, which with older firmware still saves a note when PIP's pause rule ends it). Before, a 5 s thinking
  pause ended a spoken note mid-sentence. C test + `test_wake_activity.py`; built, **not yet on the board**.
- Ask AI search + links (ADR-064): unit tests with the fake Ollama (aliases, newest-notes fallback, vectors + RRF,
  worker indexing, series/neighbours/replaced items, scope, series context, change log through the check, vault
  hubs). **Not yet on real meetings:** the 0.45 cosine floor with the real `nomic-embed-text`, how often word overlap
  marks a decision as replaced wrongly, and whether the small model reports discussed-only changes.
- 1.5.0 (ADR-077): the app is called Pipsphere everywhere, generic prompts, no built-in short forms, the computer's own time zone,
  calendars by private link (`calendar_sync/link.py`, `ics.py` `expand()`), a 4-screen setup, the board opt-in, PolyForm Shield
  licence (ADR-079). Unit tests, desktop E2E, packaged Windows build. **Not yet:** a real Google/Outlook link, an update from an installed 1.4
  (shortcut + `PIP.exe` carry-over), the renamed Mac build.
- Ask quality (ADR-075): 27 of 56 private questions fully right before, 41 after, ~13 s each; some answers are still incomplete or wrong. `tools/eval_ask.py` needs the private `data/eval/questions.json` and a copy of
  the database; never commit either.
- Meeting folders (ADR-076): unit tests (nothing of another folder reaches the model) and the desktop E2E.
- Alarms on the PC without a board (ADR-081): unit tests + a real ring through this PC's speakers. Reminders without a board stay a silent toast on purpose. **Not yet:** a Mac.
- Optional voice (ADR-080): unit tests, desktop E2E, the real download (97 MB) and speech on this PC, also from the packaged app. **Not yet:** a real Mac, PIP's speaker with the packaged app.
- PIP relay (ADR-065): unit tests + this PC through a real relay on a home server over the LAN. **Not yet:** PIP
  itself through the relay from a phone hotspot, the PC parked from outside the home network.
- Four old ruff findings in tests (SIM117 ×2, RUF015, RUF059) are pre-existing and harmless.
- Prices in `ai_cost.py` are list prices from Nov 2026 web sources (the highspeed cached rate is an assumption);
  the user can edit them in Settings.
