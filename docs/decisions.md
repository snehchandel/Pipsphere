# Architecture Decision Records & Logged Assumptions

## Capability matrix (probed 2026-11-23)

| Capability | Result |
|---|---|
| Physical board | **Attached** — Waveshare ESP32-S3-RLCD-4.2 on COM3, USB VID 0x303A / PID 0x1001, ESP32-S3 (QFN56) rev v0.2, 16 MB flash, 8 MB embedded PSRAM, MAC xx:xx:xx:xx:xx:xx |
| ESP-IDF | **v5.5.5** cloned + installed at `C:\esp\esp-idf-v5.5.5` (xtensa-esp-elf esp-14.2.0) |
| Host C compiler | No MSVC/MinGW present → **zig cc 0.17.1** (pip `ziglang`) via `tools/zcc.cmd` + `tools/host-toolchain.cmake` |
| CMake / Ninja | pip `cmake` 4.4.5, `ninja` in project `.venv` |
| Python | 3.13.3 (venv at `.venv/`) |
| Node / npm | v22.15.0 / 10.9.2 |
| GPU | NVIDIA RTX 3070 Laptop → faster-whisper may use CUDA |

## ADR-001 — Repository root is the working folder
The spec names the root `pip-companion/`; the existing working folder `PIP ESP/` is used as the repo root unchanged.

## ADR-002 — Host toolchain is zig cc
No system C compiler is installed. `zig cc` (clang-based, shipped as a pip wheel) builds the portable C core
and `sim_rlcd` with `-Wall -Wextra -Werror -Wconversion -Wshadow`, keeping the dual-track build reproducible
from `pip install` alone.

## ADR-003 — Mascot stage ground line
Spec 4.2 places the stage at `y 72..191` (ground `y=186`) while 4.3 says `y 52..171` (ground `y=174`).
4.3 + the verifier (9.1 step 6) are authoritative: stage at `(16,52)`, 120×120. Sprite art is shifted so
the stabilizer pads rest on a ground line at `y=164` (inside the stage), state pill at `y=180..200`.

## ADR-004 — Battery divider ratio is 3.0 (spec said 2.0)
Waveshare's own `adc_bsp.cpp` computes `vol = 0.001 * mV * 3`. Verified on hardware: 4164 mV on USB power.
`BAT_DIVIDER_NUM/DEN = 3/1` in `board_pins.h`.

## ADR-005 — Display SPI host
Vendor examples use `SPI3_HOST`; spec says SPI2. SPI2 is used (both are free on this board). Init sequence,
10 MHz pclk and the landscape RAM mapping are copied from the vendor driver and verified on the panel.

## ADR-006 — Simulator-only `0xE0 SIM_INPUT` frame
`POST /device/simulate-button` must exercise the real gesture FSM. The simulator accepts `0xE0 SIM_INPUT`
(`btn, action(short/double/hold), hold_ms`) and replays raw press/release edges in real time into the
same `button_gestures` recognizer. Firmware ignores the type (no ACK).

## ADR-007 — Short click accepted for any release < 450 ms
Spec 6 lists "Short click: release < 300 ms". A 300–449 ms press would then be a dead click, violating
the "zero dead clicks" goal of D7. Any KEY release before the 450 ms PTT threshold counts as a click.

## ADR-008 — Confirmation screen button semantics
`10_needs_confirmation` shows `(✓) Confirm · (→) Dismiss`. Icons consistently mean ✓ = BOOT, → = KEY, so
BOOT short = confirm, KEY short = dismiss on that screen (the device reports the gesture; the host decides).

## ADR-009 — Fonts
Open DejaVu fonts (Bitstream Vera licence, redistributable) are rasterised with FreeType mono hinting into
1-bit tables at 14/16/16B/24B/32B px and a 64 px tabular mono digit set — zero antialiasing.

## ADR-010 — Timer completion
When a running step reaches 0:00 the device shows `STEP_DONE` immediately (offline: logs `STEP_COMPLETE`).
While tethered the host runs the same countdown and remains authoritative via `UI_UPDATE`.

## ADR-012 — No per-file line limit
The spec's ≤300-line-per-file rule (§0.1, §10.1 gate 1) is withdrawn at the user's request
(2026-11-23). `check_guardrails.py` no longer enforces or warns on file length. Existing splits stay.

## ADR-011 — Factory firmware backup before first flash
Before the first flash, the full 16 MB flash was read to `backups/factory_flash_backup_16MB.bin`
(gitignored). Restore: `python -m esptool --port COM3 write-flash 0 backups/factory_flash_backup_16MB.bin`.

## ADR-013 — Kimi is the only planner (no silent offline fallback)
User decision (2026-11-24): task breakdown is always done by Kimi. If Kimi can't be reached (no key, HTTP error,
timeout, invalid output twice) the device flashes **"AI has left the device"** until dismissed, the failure is
written to `data/logs/errors.log` + event_log, and the spoken/typed words are kept as a parked note.
The model is auto-selected from the account's `/models` list (newest preferred, pinnable in Settings) because the
configured `kimi-k2-0905-preview` returned 404; the k3 family rejects `temperature != 1`, so none is sent.
`LocalRulePlanner` remains only as a library (time parsing, templates, test double backing `tests/support/fake_kimi.py`).

## ADR-014 — Smaller task text, live eyes, no mascot stage
Task/step text moved to 14 px (user request). PIP's eyes are drawn procedurally over eyeless sprites so it can
blink, glance at the text, hop and breathe at up to 20 FPS; the ground line and state pill were removed and PIP is
centred against the text column. verify_rlcd's ink floor lowered 8% -> 6% to accommodate the smaller text.

## ADR-015 — Voice activity picker
Holding KEY opens a device-local picker (Calendar / Brain dump / Focus / Alarms); holding KEY again records.
The activity travels in AUDIO_START's former reserved u16 and selects Kimi's instructions on the host.

## ADR-016 — Spoken wake-up alarms and scheduling confirmation
Voice alarms (`audio_mode=TTS`) store a Piper voice and a ~30 s script (Kimi via `use_voice`/`script` in the plan,
or `POST /alarms/script`; a missing/short script triggers a dedicated Kimi call, then a built-in fallback, so an
alarm is never lost). Speech is pre-rendered at creation (`data/alarm_audio/`) so it starts instantly. Ring order:
device chime -> script on PIP's speaker -> CHIME_ALARM every 2.5 s for 60 s, all stopped the moment the alarm is
dismissed: the host aborts the stream (AUDIO_END_OUT flag byte 1) and the device drops its buffer on any local
dismiss or host `alarm_ringing=false`. Offline the device repeats the chime itself for 60 s. Every scheduled item
yields a toast (`toast`/`toast_id` in UI_UPDATE, ids unique across host restarts, each shown once for 6 s), a
confirm chime and a spoken sentence.

## ADR-017 — Procedural PIP rig, act libraries and a 2-hour no-repeat rule
The 8 fixed sprites could not turn, hold props or move their bodies. PIP is now a procedural rig (head/visor on a
cylinder so yaw reveals ears, profile and back panel; body, arms, legs, sitting, scale) drawn on an isometric floor
in a clipped stage column, with ~23 props and 13 animated emotes. A scene engine plays per-screen act libraries
(28 idle, 10 focus, others 1-6) with 450 ms cross-fades, blinks, breathing and full-body button reactions.
"No animation repeats within 2 hours" is enforced on the performance = (act, variant, direction, mood): idle offers
420 distinct performances (~18 s each, ~390 per 2 h); a history check rejects anything seen in the last 2 h and an
activity type sits out at least half the library before returning. A C test simulates 2 h: 388 performances,
0 repeats, no activity within 6 of itself. Header grew to 34 px (24 px bold clock); body text moved to 11-14 px.
Weather codes gained day/night and partly-cloudy/drizzle variants (WMO + Open-Meteo is_day).

## ADR-018 — Standard Kimi models only
Auto model selection skips "highspeed"/"turbo" variants (several times the price); kimi-k3.1-pro is now chosen.
A user can still pin any model explicitly in Settings.

## ADR-019 — Wi-Fi link, in-app firmware updates and an on-device wake word
- **Wi-Fi:** PIP joins the home network and serves the unchanged protocol v1 over one TCP connection (port 18422,
  mDNS `pip-xxxx.local`). Each connection must answer an HMAC-SHA256 challenge with a 32-byte link token that the
  PC delivers **only over USB** (DEVICE_CONFIG on every USB link-up) — physical pairing, no passwords on the LAN.
  The host's `AutoTransport` prefers USB, falls back to Wi-Fi, and returns to USB within 5 s of plugging in.
  The Wi-Fi password is relayed to PIP once and never stored on the PC.
- **Firmware updates:** partition table moved from one factory slot to ota_0/ota_1 (+ otadata, `model`).
  Updates are protocol frames (OTA_BEGIN/DATA/END, SHA-256 checked) over whichever link is up, so USB and Wi-Fi
  share one path and esptool is no longer needed. Rollback is enabled: a new image is confirmed only after 20 s of
  healthy running. Images are validated on the PC (`esp_app_desc_t.project_name == pip_firmware`).
- **Wake word:** ESP-SR WakeNet9 stock models on the device (user choice: privacy, works without the PC busy);
  "Hey PIP" would need a paid custom model. The mic feeds the detector only while PIP is silent. Saying the word
  opens the activity picker (user request, same as holding KEY); saying it again records hands-free and WebRTC
  VAD ends the recording on silence.

## ADR-020 — Kimi cost meter and monthly cap
Every API response's `usage` is priced and stored (`ai_usage`, migration 005) with per-model prices editable in
Settings. An optional monthly cap warns at 80 % and stops planning at 100 % with an "AI budget reached" screen —
words are parked, never lost. Reasoning tokens count as output, so k3.1-pro calls cost more than the visible text
suggests (~$0.006 for an 83-word wake-up script).

## ADR-021 — The idle screen is PIP's world; screens slide
User request (with a lab-scene reference): on "Let's Focus" PIP should be able to use the whole screen, the
isometric floor tile goes, and moving between screens should be smooth.
- **World, not column:** the idle screen draws a room (floor with perspective planks, a window) across the full
  width; PIP's clip is the whole world (`UI_STAGE_WORLD`). The text moves onto a free-standing message board so it
  stays readable *and* becomes something to play with. The board has a fixed size (x 150–393, y 40–194): PIP's
  body and legs show under it when it walks behind (`pose.behind`, drawn before the board), so "hiding" reads as a
  joke instead of PIP vanishing. Agenda rows are capped at 3 with a "+N more" hint; the date fills spare room.
- **New idle acts:** behind the board (peeks out of its edge), lean on the board, present the board, kick a ball
  across the room (rolls under the board, off the far wall and back), lap of the room (exits right behind the
  board, re-enters from the left). Hide-and-seek now leaves through the left screen edge; the paper plane loops
  over the board; the balloon lifts higher. Emotes switch to PIP's left side next to the board so they never cover
  text. Depth may only flip while PIP is clear of the board or off-screen (tested), so cross-fades never pop.
- **Other screens** keep PIP in the left column (it must not cover a timer or a question) on a plain floor line.
  The feet line is the same everywhere (y 236) so PIP stays put between screens.
- **Slides:** on a screen change `app_render_if_dirty()` snapshots the panel and composes old/new for 420 ms
  (360 ms vertical) with an ease-out at <= 25 FPS; header and bar switch immediately. Direction follows the flow
  (rank table in `ui_slide.c`); pause/resume switches instantly (same layout). Each output row is a 400-px window
  into the two source rows side by side, so a frame costs a few thousand byte shifts plus one normal render. The
  two frame buffers are heap-allocated on first use (PSRAM on the device: allocations > 4 KB go there); if
  allocation fails the screen simply switches. Firmware 1.2.0.

## ADR-022 — Futuristic room, seamless prop trips
User request: make the idle room more futuristic; PIP's switch from one animation to the next must be seamless —
a prop must never "magically appear": PIP should fetch it from the edge of the screen. The message board should
have small legs so the text gets the maximum area.
- **Look:** line art only, so text stays loudest. Porthole with twinkling stars, a shooting star and a ringed
  planet; a wall terminal with blinking status lights and a live oscilloscope trace; a conduit; deck plates in
  perspective with rivets and a hazard-striped edge; an airlock pillar at the left edge (drawn over PIP, its lamp
  blinks while PIP is at the hatch). The message board is a chamfered holo-monitor with a status tab and a blinking
  cursor after the headline. Header rule and bottom bar got HUD-style notches and chamfered corners; the other
  screens' floor line became a riveted deck plate. All animated parts key off `anim_ms`.
- **Board:** panel y 40–226 on two short piston legs (the deck lip is at y 240), so 5 agenda rows plus the date fit
  (was 3). Behind the board only PIP's feet show.
- **Prop trips:** `start_perf()` computes the first pose of the next act; if its props differ from PIP's current
  ones (`mascot_same_props`) or PIP is > 12 px from where the act starts, a trip runs before the act: face the
  exit, pick up the floor prop (crouch, carry it in both arms), walk off the nearest screen edge (left, or right
  when the prop/PIP is right of the board - behind the board), swap props off-screen, walk back in carrying the
  next act's props, set the floor prop down, walk to the start pose. Flying props are carried in a free hand
  (balloon stays on its string). Trips take 2-5 s; the act's own clock starts when PIP is back, so acts are
  unchanged. Ball acts now drop the ball beside PIP / leave it where it was trapped, and the next trip picks it up.
- **Test:** two simulated hours of idle play with a random screen change every 6.7 s: 800+ trips, 0 jumps, 0 prop
  pops. Firmware 1.3.0.

## ADR-023 — Board shows what's coming up; host resyncs a rebooted PIP; one PIP during slides
User report after 1.3.0: the Let's Focus board was "missing future tasks" and the header was wrong.
- **Root cause (BUG-016):** after the OTA reboot USB reconnected inside `RECONNECT_GRACE_S`, so the host never saw a
  link-down/up and never re-sent UI_UPDATE / CALENDAR_SYNC / DEVICE_CONFIG. PIP ran blank: clock in UTC (no
  `tz_offset_min`), no next alarm, no outdoor weather, empty agenda. Any quick USB-side reboot did the same.
  Fix: `DeviceLink` resyncs when the heartbeat `uptime_s` goes backwards (restart: also re-sends DEVICE_CONFIG) or
  the heartbeat `state_rev` lags the host revision for 3 s; at most once per 3 s. Verified live: "device restarted:
  resyncing state" 3 s after an OTA, screen complete without any manual step.
- **Future tasks:** CALENDAR_SYNC gains `upcoming` (open items of the next 7 days, soonest first, max 6:
  `day`/`hhmm`/`title`/`kind`), separate from `upcoming_alarms` (offline ringing). The board shows TODAY's open items,
  then COMING UP (at least one row whenever there is something), "+N more" per section, the date if room is left.
  Older firmware ignores the new key.
- **Seamless slides:** a sliding page used to carry its own PIP, so mid-slide two PIPs could show. Pages now render
  without PIP and the single animated PIP is drawn on top at its home spot (the same on every screen).
- **Flying props from the hand:** a kite, a tossed ball or a kicked ball used to appear in the air / on PIP's head at
  the first frame of an act although the prop trip had delivered it in PIP's hand. They now leave from the real
  hand position (`from_hand`, via the rig) and return to it; `test_ui` checks every act's first and last frame.
  Firmware 1.3.2.

## ADR-024 — PIP acts out the task at hand
User request: animations on the activity (focus) and other screens must be specific to the task at hand rather than
random picks from a library.
- **Classification on the PC, not by Kimi:** `planner/activity.py` maps a step title (then its task title) to one
  of 14 activities with keyword rules; the *earliest* keyword wins because step titles lead with their verb ("Create a
  task for going to bed" is planning, not sleep). Free, instant, offline, works for steps planned before this change.
  UI_UPDATE carries `activity` (step in progress), `next_activity` (so an offline step advance keeps it right) and
  `done_activity` (the step-done screen shows what was finished; at STEP_DONE the host's active step is already the
  next one). Unknown names fall back to "general".
- **Scene tags:** acts got a tag mask; `mascot_set_scene(mode, tags)` filters the library. Focus: each activity has
  its own acts (writing notes / typing, reading, on the phone, sweeping, workout / stretch, cooking, watering, guitar /
  dancing, wrench / building, calendar, errands with a shopping bag, winding down; general = the old cheer-you-on
  acts). Pause, done and the idle "next up" preview are one parameterised act each (`k_wait`, `k_done`, `k_ready`)
  using the activity's props (`GEAR[]`). Listening follows the voice picker (calendar, notes, ear, alarm clock);
  thinking is transcribing (headphones at the laptop) then planning; the break plays its own on-screen cue in order.
  Agenda, alarm, confirm, sleep and error were already specific.
- **New props:** phone, frying pan (pancake flip / stirring with steam), shopping bag.
- **Continuity:** an activity change restarts the act and the prop trip fetches the new things; when only the
  mirror side differs PIP keeps its props where they are (the engine flips the act's direction instead of moving them).
- **Tests:** every activity gets only its own acts for 30 min on focus, pause and done; switching activity switches
  at once; listen/think/break/idle-preview rules; UI_UPDATE parsing; classifier table (pytest). Firmware 1.4.0.

## ADR-025 — Easter eggs, hands that touch what they use
- **Easter eggs:** the user asked for homages to well-known film/game robots and a game's potato. We do not draw
  other works' characters, even simplified, so the eggs are PIP's own family instead: "PIP Mk.0" (a wind-up tin toy
  with a turning key, accordion arms and a grille mouth) and "PIP-1960" (a cabinet computer with tape reels, status
  lamps and a printer that hands you "HI!"), swapped in behind a smoke puff (`pose.form`, `pose.puff`); and when PIP
  is upset on the error screen it sometimes hurls a potato off the screen and dusts off its hands. The potato is a
  science-fair potato battery (copper + zinc electrode, wire, tiny bulb) worn with a monocle on a chain and a bow
  tie - a posh spud with no face: the bulb flickers, PIP shakes it, the bulb flares and dies, the spud goes flying
  (1.5.1). Rarity: a
  roll in `start_perf` (idle ~1 in 24, error 1 in 3), never twice within 2 h, never on the focus screen. The potato is
  fetched from the edge by a prop trip like every other prop.
- **Grip:** the rig used to swing arms only outward, so the hands floated beside the laptop and the guitar.
  `pose.grip` now pulls the hands onto the object (keyboard deck with alternating taps, guitar neck + strings with a
  strum), arms drawn in front, a gripped laptop drawn under the arms; the guitar is strapped to the body instead of
  hanging between the hands. Tests check the hand positions. Firmware 1.5.0.
- **Laptop + held props (1.7.1, BUG-018):** the laptop stands beside PIP in a 3/4 view with its screen turned toward
  you (`mascot_laptop()`, shared by rig and renderer); book and calendar are held by their edges (`held_c`).

## ADR-026 — Meeting recordings with speakers, transcribed on the PC
- **Device:** a 5th voice-picker option "Meeting" (AUDIO_START activity 4, `max_sec` 0 = no limit) puts PIP in
  `UI_STATE_MEETING` / screen `14_meeting` (REC dot, h:mm:ss, level). Only a KEY hold ends it (clicks just explain
  how), the host's UI_UPDATE never changes the state, a running focus timer is paused, sleep and the stuck watchdog
  don't apply, and a PC link drop keeps it recording for 2 min before it stops itself. No new frame types.
- **Host:** `meetings/service.py` appends every chunk to `data/meetings/<id>.wav` (nothing held in RAM; chunk-seq
  gaps from link drops are filled with silence so timestamps stay true; a host crash is repaired at startup).
  A worker thread with its **own** faster-whisper instance (voice commands never queue behind a meeting; unloaded
  when idle) transcribes in 10-min windows cut at the quietest moment, VAD splitting at 0.5 s pauses so segments
  follow turns. Date/time/duration are stored; the title comes from the calendar item around the start time.
- **Speakers:** pyannote/speechbrain need torch, a token and a model download, so `meetings/diarize.py` uses numpy
  only: per segment MFCC mean/std + delta std + pitch median/IQR, scaled by a fixed per-feature within-speaker
  spread (floored at 0.1 so noise-driven high cepstra don't dominate), average-linkage clustering stopped at RMS
  distance 1.75, tiny groups (<2 lines/3 s and <8 s) absorbed. Tuned on synthetic meetings from the 4 Piper voices:
  1-4 speakers counted right in 29-30 of 30; real faster-whisper on a 3-voice meeting attributed 12/12 lines.
  Naming a speaker (with "remember") stores the raw feature centroid as a voice profile; later meetings label the
  closest cluster within distance 1.45. Similar real voices can still merge: the app allows per-line reassignment,
  merge, add, rename and re-detection with a known speaker count. A neural embedding model could replace the
  features later behind the same interface.
- **Kimi:** optional "Summarize" (title, summary, decisions, action items; metered) and "Park action items".

## ADR-027 — Longer voice messages, time cues, parking, sharper steps, calendar drag
- **10-minute messages:** PTT watchdog 60 s -> 10 min, hands-free limit 25 s -> 10 min with a 2.5 s end pause after
  20 s of speech, host buffer 600 s; watchdogs: device LISTENING 11 min, TRANSCRIBING/THINKING 7 min; host
  LISTENING 660 s, TRANSCRIBING 420 s, THINKING 300 s; Kimi HTTP timeout 120 s (a 90 s ReadTimeout had parked a
  brain dump).
- **Time cues:** focus/paused screens draw a shrinking pie in the stage corner; device-local chimes 7 (soft, "5
  minutes left", steps >= 8 min) and 8 ("Time to wrap up" at 1 min, steps >= 3 min), played at lower volume, with a
  toast and PIP turning to the user. Offline-safe because the device decides.
- **Parking:** BOOT now has a double-click (its click waits out the 300 ms window like KEY's). BOOT 2x / "Park for
  later" archives the task, keeps its steps and remaining time, and creates a parked note pointing at it
  (`parked_tasks.task_id`); promoting that note resumes the same task. A parked *thought* is now broken into steps by
  Kimi (activity "TASK") instead of the generic templates that produced "Put the tools or files for ..." steps;
  if Kimi fails the note stays parked (HTTP 502). Calendar quick-adds keep instant placeholder steps that Kimi
  replaces in the background while the task is untouched.
- **Sharper steps:** the prompt makes Kimi work out where the task happens and what is involved, include travel for
  errands, use the user's own nouns, and pick a per-step `activity` (stored in `steps.activity`, preferred over the
  keyword classifier for what PIP acts out). Generic filler steps fail validation (one repair retry).
- **Calendar:** tasks and reminders drag to another time/day; tasks resize from either edge (15-min snap,
  `tasks.block_min` overrides the steps' total). Firmware 1.6.0.

## ADR-028 — Name the activity after the wake word (recognised on the laptop)
- **Ask:** "Hi ESP… Meeting" should start a meeting without touching a button. Options: ESP-SR MultiNet on the
  device (instant, offline, but another model in flash and RAM we don't have: ~36 KB internal free) or Whisper on
  the PC. The user chose the PC: only the seconds after the wake word go there, which already receives every voice
  message, so privacy is unchanged.
- **Flow:** the first wake word starts a hands-free stream at once with activity 5 (AUTO). The host transcribes the
  first <= 4 s at 1.6 s and every 0.5 s after; `spoken_activity.parse` accepts a name only at the start and standing
  alone (followed by punctuation = a pause, or end of text with a quiet tail) so "Meeting with Bob at 3" stays a
  brain dump. Talking 3+ words / 3.5 s without a name = brain dump. The decision goes to PIP in UI_UPDATE
  (`voice_stream`, `voice_activity`); PIP shows the activity, restarts its end-of-speech clock, and for MEETING
  turns the same stream into the meeting (the host moves the audio heard so far into the recording, so nothing is
  lost). The name is stripped from the message before Kimi sees it.
- **Silence:** no speech for 3 s after the wake word -> PIP cancels the stream (AUDIO_END reason 2, host discards
  it) and shows the picker, where the wake word again works as before. While undecided PIP waits 4 s of silence
  before sending (the decision normally arrives ~1 s after the name). No new frame types. Firmware 1.7.0.
- **Acknowledgement + longer pause (1.7.2, BUG-019):** the user got no sign the activity was heard or that PIP was
  recording, and a short pause ended the message. Chimes queued during capture used to wait until the mic closed;
  now the audio task plays the "heard you" (CONFIRM, on the wake word) and "go ahead" (START, when the activity is
  decided) chimes *over the live mic*, 20 ms at a time between mic reads (`audio_chime_fill` +
  `audio_write_mono_duplex`), so no speech is lost; the VAD ignores those frames plus ~200 ms of echo. Other chimes
  still wait. The decision also shows "Got it: <Activity> - go ahead" for 4 s. Hands-free messages now end after a
  3.5 s pause (5 s once 20 s were spoken; undecided 5 s), and a KEY click sends at once (bar: "Pause or press KEY
  to send"). Configurable pause length was left for later.

## ADR-029 — Repair step lengths, start times with nudges, reminders that ping, personal vocabulary
- **Seen on hardware:** "Hi ESP, focus… in the next 10 minutes, the OCLC reading scores for Priya" failed twice in
  validation: Kimi treated "next 10 minutes" as a time budget and made 4-minute steps, which the 5-25 min rule
  rejected -> "AI has left the device" for a good plan. Whisper also got the acronym wrong.
- **Repair, don't reject:** `ActiveTask` keeps the strict structural checks (3-6 steps, concrete starter, no
  headings/filler) but clamps durations (starter 2-5, others 5-25) and fixes the starter flag.
- **Start time:** `ActiveTask.start_local`; the prompt says "in 10 minutes"/"at 2" is when the user starts, never a
  limit. The task gets that date + `start_hhmm` (still the active task, timer waits for KEY). The FOCUS rule now
  creates the named task instead of preferring to park it. Promoting a parked note keeps a start time.
- **Nudges:** reminders never notified before (calendar only). `alarms/nudges.py` checks each second for reminders
  due and tasks whose start time came (within 2 min, so a restart doesn't replay old ones) -> toast
  "Reminder: ..." / "Time to start: ...", confirm chime and Piper speech on PIP.
- **Vocabulary:** Settings "Words PIP should know" (prefs `vocabulary`) -> faster-whisper `hotwords` for voice and
  meetings, and "My words:" in the Kimi request with an instruction to fix mis-hearings from context.

## ADR-030 — Today drag and drop; start nudges never interrupt focus
- **Drag and drop (Today page):** rows of Today/Tomorrow and Parked tangents are HTML5-draggable; `POST
  /agenda/move` (task -> another day, setting down the task in progress with its time left; reminder and one-time
  alarm keep their time of day; weekly alarms refuse) and `POST /agenda/park` (task keeps its steps via
  `parked_tasks.task_id`; a reminder/alarm becomes a parked note). A parked item dropped on Today is promoted.
  Every drag has a button equivalent for keyboard users.
- **Conflicting start time (seen in use):** a task's start time came while the user was mid-step on another task,
  and PIP spoke over it. `NudgeScheduler` now holds a start nudge while a timer runs on a different task and says it
  once at the next natural break ("Next: ... (09:29)"); no start nudge for the active task once begun. Reminders
  still ping on time (hard times). Nothing is switched for the user.
- **Also:** a task added while another is in progress now gets a toast "Added to today: ..." (it used to land
  silently); a spoken activity name heard without a pause ("Focus I want to...") wins over the brain-dump default.

## ADR-031 — Meeting summaries on the PC (local AI), Obsidian vault, questions by retrieval
- **Ask:** summaries made locally by default once a transcript is ready; meetings in Obsidian so notes link to each
  other; easy, token-efficient questions and task harvesting across meetings; a clear answer to "what happens when a
  transcription and a summary are due at the same time".
- **Local AI = Ollama** (`meetings/local_ai.py`, default `qwen3:8b`, prefs `local_ai_model`, URL
  `PIP_LOCAL_AI_URL`). Every call asks for JSON matching a schema (Ollama structured outputs, `think: false`,
  `num_ctx` 8192), so a small model can't break the format. Tokens are metered as `local/<model>` at $0. The user
  installs Ollama and clicks *Download model* in Settings (`POST /settings/local-ai/pull`); PIP never downloads by
  itself. This is not planning: Kimi stays the only planner (ADR-013). A failed local summary is shown as failed,
  never silently redone by Kimi; Kimi summaries/answers are per click (or the "Summarise with Kimi" setting).
- **Map-reduce** (`meetings/summarize.py`): transcripts up to ~20k chars (~30 min) in one call; longer ones in
  ~12k-char parts at speaker turns -> a few lines of notes each -> one merge call that reads only the notes. Keeps
  every call inside an 8B model's context on an 8 GB GPU and makes the job pausable.
- **Scheduling** (one worker thread, `MeetingService._run`): transcriptions always first; local summaries in their own
  queue after them. Between two parts a summary yields (`Yielded`) when a transcription is queued or a voice command
  is being heard/transcribed (`manager.overlay` LISTENING/TRANSCRIBING, bounded by the stuck-state watchdog; the
  summary waits at most 5 min for it), keeping finished parts in memory. Only one big model holds memory at a time:
  the meeting Whisper model is unloaded before a summary, the Ollama model (`keep_alive: 0`) before a transcription.
  A host restart re-queues summaries that were QUEUED/SUMMARIZING (parts are redone). Kimi summaries are remote and
  run at once.
- **Obsidian** (`meetings/obsidian.py`, prefs `obsidian_vault` / `obsidian_folder`): per meeting a small note
  (frontmatter: date, attendees, topics, open_actions, transcript, pip_id; `[[people]]` only for named speakers,
  `[[YYYY-MM-DD]]` daily note, topics from the summary + the user's vocabulary) and a separate transcript note;
  plus `Meetings index.md`, `Action items.md`, `_About these notes.md`. A note is written once its summary is
  settled (so it is born with its final title), rewritten on any change, renamed with the meeting if the new name
  is free. Text under the `%% PIP ... %%` marker and ticked checkboxes are preserved; ticks flow back as
  `action_items[].done`. Deleting a meeting leaves its note (it may hold the user's writing). The Markdown download
  is the same note with the transcript inline.
- **Questions** (`meetings/ask.py`): SQLite FTS5 (`meeting_fts`, migration 007: one row per speaker turn + summary
  parts, porter stemming, bm25 with summary parts weighted 1.6x) finds passages; no hit -> answer without any model
  call; else the hits +- one turn, grouped per meeting with its summary, capped at 6,000 chars, go to one call that
  cites `[Meeting @ mm:ss]` (reworked in ADR-053). Local by default, Kimi on request. `GET /meetings/search` (no AI), `POST
  /meetings/ask`, `GET /meetings/actions`; park-actions parks each action item once (`parked`).
- **Choosing the model** (`meetings/models.py`): Ollama has no API to browse its online library, so Settings shows a
  curated catalog (17 general chat models, 1.4-20 GB, that follow a JSON schema; reasoning-only models whose thinking
  can't be turned off, like gpt-oss, are left out) plus anything already downloaded and a free-text name for any
  other. Each entry is matched to the PC (NVIDIA GPU memory via `nvidia-smi`, RAM): gpu / mixed (Ollama splits GPU +
  RAM) / cpu / too_big; the recommendation is the best that fits the GPU, else a <= 3.5 GB model. The user decides:
  `GET /settings/local-ai/models`, `POST /settings/local-ai/pull {model, use}` (switches when the download
  succeeds), `DELETE /settings/local-ai/models?name=` (never the model in use). `think: false` is sent so reasoning
  models answer directly; a model that rejects the switch (HTTP 400) is asked again without it and remembered.
- **Outside AI tools:** for deep cross-meeting analysis (trends, "what did we promise the client across November",
  harvesting tasks) point an assistant such as Claude Code at the vault folder: index -> notes -> transcripts only
  when needed. Next step if this is used a lot: a small MCP server over `/meetings/search`, `/meetings/actions` and
  park-actions so assistants query the index instead of reading files, and create tasks through PIP.

## ADR-032 — Local summaries tuned toward Kimi quality; action items you decide on; archived meetings
- **Measured gap (qwen3:8b vs kimi-k3 on real meetings):** decisions repeated action items; detail lost across
  4 parts; topics only from the first half; placeholders ("Not specified"); the main conclusion missed.
- **Fewer parts:** Ollama runs with `OLLAMA_FLASH_ATTENTION=1` + `OLLAMA_KV_CACHE_TYPE=q8_0` (user environment), so a
  16k context fits qwen3:8b fully on the 8 GB GPU (measured 5.85 GB); `num_ctx` is sized to each prompt. Up to ~10k
  transcript tokens (~1 hour) are read in one pass; fillers/stutters are stripped (`tidy`); 4.2 chars/token.
- **Prompt:** one shared system prompt with strict definitions (decision vs action item, cue words, owner rules, no
  invented facts), placeholders instead of example names (a named example leaked into a real summary), the
  transcript marked in ~5-minute sections with key points required from every section, fields written in order
  (key points -> topics -> decisions -> action items with `said_at` -> outcome -> summary -> title). New fields:
  `key_points`, `outcome`, `action_items[].said_at`.
- **Careful mode (default; Settings "Summary quality"):** main pass with thinking; a commitments scan sharing the
  same prompt prefix (Ollama reuses the cached prefix); every decision/action item checked in batches of 8 against
  the 2 minutes of transcript where it was said (scan-only items must be confirmed, main-pass items survive a failed
  check; lists capped at 12 actions / 8 decisions); a final write-up of outcome + summary from the checked notes and
  the last ~5k characters. Code removes placeholders, statements posing as tasks/decisions ("X confirms ...",
  "The printer issue ..."), "no decision was made", duplicates; broken JSON is retried once. Sampling: 0.2 / top_p 0.85
  without thinking, Qwen's 0.6 / 0.95 / top_k 20 with it (greedy decoding loops). About 2 minutes per meeting
  (fast: about 40 s).
- **Result on the Kimi-reference meeting (careful, several runs):** key points span the whole meeting, the meeting's
  main conclusion appears in most runs (was 0/2), Kimi's three action items are each found in most runs, owners
  corrected. Still below Kimi: run-to-run variance, occasional facts listed as decisions. Next levers: qwen3:14b
  (GPU + RAM, ~3x slower) or a hybrid (local notes -> Kimi write-up).
- **The user's Google suggestions, checked:** explicit num_ctx, flash attention + q8_0 cache, Q4_K_M, temperature
  0.1-0.2 / top_p 0.85 and two-pass chunking were adopted (chunking only above ~1 hour, where an 8B model loses the
  middle); a Modelfile is not needed (options go per request); repeat_penalty was not used (it can corrupt JSON);
  thinking off everywhere was rejected for quality - it stays on for the main, check and write-up steps.
- **Speech:** CUDA 12 cuBLAS + cuDNN 9 wheels (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`) are put on the DLL path by
  `speech/stt.py`, so faster-whisper runs on the GPU (`small.en` loads in 1.7 s). Meetings use `large-v3-turbo` on
  the GPU when it works (a 5-minute meeting in 5.5 s, fewer dropped and mis-heard words), else `small.en` on the CPU
  (Settings "Meeting speech-to-text", prefs `meeting_stt_model`).
- **Action items (`meetings/actions.py`, `due.py`):** deadline words -> a date relative to the meeting's own date
  (code, not the model; soft deadlines flagged `due_exact=false`); `mine` from Settings "Your name in meetings" (else
  the named voice in most meetings). Each item is `new` until the user picks: task (on its date), reminder (date +
  time, 09:00 default), parked, or "not for me"; one at a time or ticked in bulk (yours pre-ticked). Undecided items
  with a date show on the Calendar as dashed "from meeting" blocks (yours + unowned; others' behind a toggle), can be
  dragged to another day and decided there; decided ones become real tasks/reminders (no duplicates). Obsidian
  lines carry `📅 YYYY-MM-DD` (Tasks plugin) and what the item became. Why not "park all": a meeting yields other
  people's commitments too, and for an ADHD planner the useful question is "which are mine, and when"; other
  people's items are better as follow-up reminders than as tasks.
- **Archive:** `meetings.archived` (migration 008). Archived meetings keep transcript, summary, audio and note but
  leave search/questions, action lists, the calendar and the Obsidian index (the note gets `archived: true`);
  restore any time.

## ADR-033 — Cleaner transcripts: no fillers or stutters, beam search on the GPU, silence phantoms dropped
- **Measured on real meetings:** the old `small.en` (CPU, greedy) transcripts had few "um"s (Whisper drops most) but
  27 repeated words ("The the", "I, I", "no, no, no, no, no, no, no") and comma-wrapped fillers (", you know," x23);
  `large-v3-turbo` keeps more hesitations ("uh", "we we've"). On a 5-minute meeting the old pipeline produced 550
  words, the new one 810 - `small.en` had been dropping about a third of the speech.
- **Clean-up (`speech/cleanup.py`, on by default, Settings "Remove filler words"):** removes hesitation sounds
  (um, uh, er, ah, hmm, mm-hmm; a line of only that is dropped), stutters/repeats ("the the", "I, I", "no, no, no"
  -> one; not "had had" or "that that's"), and fillers only when set off by commas (", you know,", ", I mean,",
  ", like,"); restores the vocabulary's spelling ("oclc" -> "OCLC"). "kind of" / "sort of" / bare "like" stay (often
  real words). Meeting lines keep the original in `meeting_segments.raw_text` (migration 009) when it changed;
  `POST /meetings/clean-transcripts` cleans older transcripts in place (originals kept, idempotent). Voice commands
  are cleaned before they go to Kimi. The summarizer's `tidy` is the same function.
- **Decoding:** beam search 5 on the GPU (measured: cleaner sentences and punctuation, false starts dropped, longer
  segments, ~25 % slower: 6.8 s vs 5.4 s for 5 minutes), greedy on the CPU. Missing full stops at line ends (common
  with turbo) are added when the next line starts a sentence (`end_sentences`).
- **Phantoms:** segments Whisper itself marks as probably not speech (no_speech_prob > 0.6 with low confidence), and
  the classic caption phantoms ("Thank you.", "Thanks for watching", "you") when no_speech_prob > 0.4, are dropped.
- **Vocabulary near-misses (BUG-024):** clean-up also repairs one-letter slips of capitalised vocabulary words
  ("Tovo" → "Tova", "Tovaw" → "Tova"): same length, or one added/dropped letter when the shorter form is ≥ 4
  chars; same first letter; common English words ("she") are never replaced. Broader fuzzy fixes ("castle" →
  OCLC) stay with the summariser - a wrong automatic replacement is worse than a mis-hearing.
- **Not done (ideas):** word-level timestamps to split a line at a speaker change; a larger model for voice commands
  (turbo would sit beside the 8B summariser in 8 GB of VRAM).

## ADR-034 — PIP as its own Windows app: PIP.exe + installer, GPU speech as an add-on
- **Why:** PIP only ran from the repository checkout and its 3.1 GB `.venv` (shortcuts pointed at `pythonw.exe` and a
  script). The user wanted one program that starts its own services.
- **Packaging:** PyInstaller **one-folder** build (`tools/pip.spec`, entry `host/pip_app.py`). A one-file exe would
  unpack ~300 MB to a temp folder on every start. `tools/build_exe.ps1` builds the UI, the exe, runs
  `tools/smoke_exe.py` and makes the installer.
- **Files (`service/paths.py`):** files that ship with the app (UI, migrations, icon, the firmware image) come from
  the bundle. The user's data lives in `%LOCALAPPDATA%\PIP` when packaged and in `data/` from the repository, as
  before. `PIP_DATA_DIR` overrides both. `PIP.exe --import-data <old data folder>` copies an existing folder once
  (SQLite backup, absolute paths into the old folder rewritten); it never overwrites a database.
- **Window (`service/desktop.py`):** pywebview (WebView2) gives PIP its own window and taskbar entry instead of an
  Edge `--app` window. Closing the window hides it; Quit is in the tray. One PIP per port (a named mutex); starting
  it again shows the running window (a named event). Without WebView2 it falls back to the browser.
  `tools/pip_tray.pyw` now runs the same module from the repository.
- **GPU speech add-on (`speech/gpu_pack.py`):** the CUDA 12 cuBLAS + cuDNN 9 DLLs (~2 GB unpacked) are not bundled.
  Settings -> GPU speech (shown when an NVIDIA GPU is found), or the installer's "GPU speech" box
  (`PIP.exe --install-gpu`), downloads NVIDIA's wheels from PyPI. Their versions and SHA-256 are pinned in the code,
  and only the DLLs are unpacked into `<data>/gpu`. Takes effect after a restart (`POST /app/restart`).
  Rejected: always bundling CUDA (a 2.5 GB installer for CPU-only PCs) and CPU only (meetings far too slow).
- **Whisper models:** the packaged app keeps them in `<data>/models`. On first use it copies a model the PC already has in
  the Hugging Face cache instead of downloading it again. Settings shows "DOWNLOADING (n MB so far)" meanwhile.
- **Installer (Inno Setup, `tools/installer/pip.iss`):** per user (no admin prompt; all users via the dialog),
  Start menu + optional Desktop and Start-with-Windows shortcuts. The uninstaller keeps `%LOCALAPPDATA%\PIP`.
- **Ollama is left alone** (user's choice): PIP only talks to an Ollama the user runs.
- **Not done:** code signing (SmartScreen warns on first run), the app updating itself (install the new version
  over the old one).

## ADR-035 — Away link: PIP calls the PC from other networks; several saved Wi-Fi networks
- **Why:** PIP only worked on the PC's own network (the PC dials PIP's LAN address). The user wants PIP on another
  Wi-Fi (office, phone hotspot) while the PC stays at home.
- **Options weighed (user chose 1):** (1) PIP dials **out** to the PC's public address; (2) both sides connect to a
  public MQTT broker (third party sees metadata, monthly data caps, ~115 MB per hour of audio); (3) a relay server the
  user hosts. (1) needs no third party in the data path; the PC is made reachable by Tailscale Funnel or a port forward.
- **Networks:** up to 5 saved (`dev_settings.c`, portable + `test_settings`): newest first, the strongest visible one
  wins (each failed join costs 15 dB so a wrong password does not lock PIP on), unseen ones are tried in turn (hidden
  SSIDs). Slot 0 keeps the old NVS keys, so 1.7 boards keep their network. Adding or forgetting a network does not
  drop the current connection unless it was that one. DEVICE_CONFIG: `wifi` (add), `wifi_forget`, `wifi_clear`.
- **When PIP dials:** not while the PC uses the cable (USB frames in the last 3 s), not while a LAN client is
  connected, and only after 10 s without either (`AWAY_QUIET_MS`), so at home the LAN link keeps winning. Backoff 2 s
  doubling to 60 s on failure. A sealed session silent for 30 s (the PC heartbeats every second) is redialled; the PC
  takes the newest authenticated connection in place (`AutoTransport`, kind `WIFI_AWAY`). DEVICE_CONFIG
  `remote:{host,port,tls}` is sent on every link-up (empty host = off).
- **Security:** the internet sees this port, so both sides prove the link token (provisioned over USB only):
  PIP's challenge, the PC's HMAC + its own nonce, PIP's domain-separated HMAC. Session keys per direction from both
  nonces; every frame is one AES-256-GCM record with a counter IV, so replayed, reordered or altered bytes end the
  link. No forward secrecy: whoever steals the token can read recorded traffic (same trust as the LAN link). At most
  4 handshakes at once, 5 s each.
- **TLS:** Tailscale Funnel routes by SNI, so plain TCP cannot pass. With `tls` PIP wraps the stream in TLS to the
  public name (esp-tls, built-in CA bundle) and the PC runs `--tls-terminated-tcp`; the records inside are unchanged.
  mbedtls now allocates in PSRAM (`CONFIG_MBEDTLS_EXTERNAL_MEM_ALLOC`): its 16 KB record buffers do not fit beside
  Wi-Fi + WakeNet in internal RAM. Reads and writes of the TLS context share the tx lock (mbedtls is not safe for both
  at once); the reader polls the socket unlocked first.
- **Rejected:** encrypting the LAN link too (would break older firmware against a new host; the LAN stays as ADR-019),
  TLS-PSK (Python's PSK support is 3.13-only and Funnel needs a real certificate anyway).
- **Verified on hardware:** the dial, handshake and sealed records (plain TCP over the LAN). **Not verified:** the TLS
  path through a real Funnel, a dial from a foreign network, picking between two networks in range.

## ADR-036 — Meeting summaries by another AI agent (export with a prompt, upload the reply)
- **Why:** the user wants to summarise a meeting with an AI assistant of their choice (Claude, ChatGPT, ...) and keep
  the result in PIP, without PIP calling that service itself.
- **Out:** export format `ai` (`GET /meetings/{id}/export?format=ai`, `..._for_AI.md`) = the prompt, the meeting's
  facts (date, duration, speakers, vocabulary, notes) and every speaker turn as `[mm:ss] **Name**: words`.
  `GET /meetings/summary-prompt` returns the prompt alone, for use with the ordinary Markdown export. The prompt asks
  for a fixed Markdown layout (`# title`, `## Outcome`, `## Summary`, `## Key points`, `## Topics`, `## Decisions`,
  `## Action items` as `- [ ] [mm:ss] task | Owner: ... | Due: ...`) and reuses the local summariser's definitions of a
  decision and an action item (`summarize.DEFINITIONS`), so the result matches what PIP makes itself.
- **In:** `POST /meetings/{id}/summary/upload?source=<name>` (raw text, 512 KB max). `meetings/handoff.py`
  `parse_summary_md()` reads it leniently, because agents rarely follow a layout exactly: any heading level or a bold
  or plain label, synonyms (*Next steps* = action items, *TL;DR* = summary), checkboxes or bullets, `Owner:`/`Due:` in
  any order and separator or on nested lines, stamps with or without brackets, a fenced reply, YAML front matter, or a
  JSON object. Text with no summary, key points, decisions or action items is refused (422). `summarize.clean()` then
  tidies it like any summary, and `_save_summary()` stores it: action items keep what the user already decided, due
  dates are resolved, the calendar and the Obsidian note update, and a default title takes the summary's title.
  `summary_engine` = `upload` or `upload/<name>` (shown as "another AI (name)").
- **Conflicts:** a local summary waiting in the queue is dropped (it would overwrite the upload); while one is being
  made the upload is refused (409).
- **Rejected:** calling other AI services from PIP (more keys to keep and costs to meter; ADR-013 keeps Kimi as the
  one cloud AI PIP itself calls). The user moves the files.

## ADR-037 — Meetings graph: people are never topics; topics join across meetings
- **Problem:** a person's name became a topic when a meeting mentioned someone who was not a named speaker in it (a
  vocabulary word, or the summary listed them), so the graph showed "Priya" twice: a person in one meeting, an
  unconnected topic in another. And topics hardly joined meetings (1 of 44 on real data): each summary words its
  subjects its own way and topics only matched by exact name.
- **People:** known people = named speakers of every meeting (archived too) + remembered voices, matched by full name
  or by a first name that belongs to one person only. Such a topic becomes a dashed "mentioned" edge from the meeting
  to the person (`person.mentioned`); no edge when the person attended that meeting.
- **Joining:** topics with the same core words (lower case, singular, without stop words and filler words such as
  review/setup/management) are one node; so is a topic whose 2+ core words all appear in another. The node takes the
  wording used in most meetings, then the plainest; other wordings are kept as `aliases` (tooltip, panel, search).
  Topics of different meetings that share a distinctive word get a dashed "related" edge (at most 3 per topic; vague
  words such as ticket/sign/tracking and words in more than 6 topics don't count).
- **New summaries reuse names:** `graph.topic_catalog()` (topics of earlier summaries, most meetings first) goes to
  the local summarizer (in `_context`) and to Kimi (a first line of the transcript), whose prompts say to reuse a
  listed name for the same subject.
- **Rejected:** merging on one shared word ("Library opening hours" and "Library budget" are different
  subjects: related, not the same), and an AI pass to cluster topics (cost and churn on every rebuild).

## ADR-038 — Neural voiceprints + NME-SC for speaker detection; transcription models compared
- **Problem:** one person often showed up as 2-3 speakers. The MFCC + pitch features (ADR-026) vary almost as
  much within one person (room, distance to PIP, loudness) as between people: on the user's 7 real meetings,
  "same person or not" had a 28 % equal error rate across meetings, and the fixed merge distance found the wrong
  number of people in 3 of 7 (twice 4 speakers for 2 people). On AMI meetings recorded by one distant microphone
  (EN2002a-c, true speaker labels) it put 61.5 % of the talk on the wrong speaker.
- **Voiceprints:** `meetings/voice_embed.py` runs a speaker-verification network on the CPU with onnxruntime (already
  bundled for Piper and the Whisper VAD; no torch). Front-ends in numpy (Kaldi fbank checked against torchaudio,
  NeMo mel). Compared on the same data: 3D-Speaker CAM++ (30 MB), WeSpeaker ResNet34-LM (27 MB), NVIDIA TitaNet-L
  (101 MB) - nearly tied (AMI 23.8 / 23.9 / 25.8 % wrong speaker with NME-SC); **CAM++** is the default: fastest
  (183 min of speech in 84 s), smallest, and the only one that counted the people right in all 7 of the user's
  meetings in the sweep. The file is downloaded once (pinned URL + size + SHA-256) into `<data>/models/speaker`;
  `pip_speaker_model` picks the model ("" = MFCC, which tests use). Missing/broken model -> MFCC features; a stored
  embedding's length says which kind it is (59 = MFCC).
- **Clustering:** a fixed cosine merge distance over-split badly on short, noisy lines (13-60 "speakers" for 3-4
  people on AMI), so neural voiceprints use **NME-SC** (normalised maximum eigengap spectral clustering, Park et
  al. 2019, the clusterer of NVIDIA NeMo): the speaker count comes from the eigengap of a pruned similarity graph,
  only connected graphs count, lines >= 1 s are clustered and the rest join the nearest voice, a speaker needs 3 %
  of the talk or 20 s, and speakers closer than cosine 0.40 are merged (short meetings over-count otherwise).
  Results: AMI 24.7 % wrong speaker (was 61.5 %); user meetings: right count in 6 of 7 (the miss is a person with
  13 s of talk, absorbed by design); synthetic Piper meetings with 1-4 voices all exact.
- **Remembered voices:** cosine distance <= 0.40 (leave-one-meeting-out on the user's meetings: 16 of 17 known
  voices recognised, 2.3 % of other-person pairs that close; one-to-one matching trims those further).
- **Upgrade:** at startup the meetings worker re-computes old MFCC voiceprints from the recordings and rebuilds
  remembered voices from the lines of the speakers they name. Saved speakers and names are never changed; only new
  meetings and **Detect again** use the new detection.
- **Transcription models** (asked: NVIDIA, Qwen, IBM). 581 AMI distant-mic utterances, Whisper normaliser:
  Parakeet-TDT-0.6B v3 34.8 % WER (95 % CI 31.0-39.3), v2 34.8 %, Qwen3-ASR-1.7B 37.2 % (33.3-41.6), Whisper
  large-v3-turbo (PIP's meeting model) 46.3 % (42.0-51.1; 705 inserted words on short clips vs ~400). Published:
  Open ASR Leaderboard (close-talk, Oct 2026) ranks Qwen3-ASR-1.7B first (5.40 average) and IBM Granite Speech 5.0
  2B second (5.68; best on AMI there); NVIDIA Nemotron 3.5 Transcribe (4.71) needs a 24 GB+ GPU. Pick for PIP:
  **Parakeet-TDT-0.6B v3** - most accurate on the far-field case PIP records, runs through onnxruntime (no torch,
  unlike Qwen3-ASR), CC-BY-4.0. Wired in by ADR-039.
- **Rejected:** pyannote / NeMo diarization pipelines (torch + model downloads; the voiceprint + NME-SC core is the
  same idea in ~150 lines of numpy), keeping MFCC with per-meeting normalisation (split one voice into 8 before).

## ADR-039 — NVIDIA Parakeet transcribes meetings; transcripts kept ready for a fine-tune
- **Engine:** `speech/parakeet.py` runs Parakeet-TDT-0.6B v3 (ADR-038's pick) through onnx-asr (MIT, numpy only) on
  onnxruntime, CPU. Full precision, not int8: int8 was faster (23x vs 15x real time) but AMI WER rose from 34.8 % to
  39.5 %. CPU, not GPU: fast enough, and the GPU stays free for Ollama summaries (onnxruntime-gpu would add more CUDA
  libraries to the GPU pack). Files: the ONNX export `istupakov/parakeet-tdt-0.6b-v3-onnx` at a pinned revision, each
  file checked against a pinned size + SHA-256, into `<data>/models/parakeet-tdt-0.6b-v3` (2.5 GB, once; copied from
  the Hugging Face cache when the PC has it). Lines: faster-whisper's Silero VAD (0.5 s pauses, chunks <= 30 s),
  token times -> sentences of >= 1.5 s, the same (start, end, text) lines as Whisper.
- **Default:** meeting speech "auto" = Parakeet; Whisper sizes stay selectable (Settings -> Meetings). If Parakeet
  can't be fetched or loaded, that meeting is transcribed with Whisper (large-v3-turbo on a working GPU) and the
  status says FALLBACK. Voice commands keep Whisper small.en. Switching models applies from the next transcription.
- **Measured on the user's meetings** (database copy, full pipeline with voiceprints): 5, 9 and 28 minutes in 39,
  48 and 198 s (8-12x real time, model load included); right number of people in all three. Whisper had silently
  dropped stretches of speech (one 5-min meeting: 545 vs 837 words; 30 s with 3 words vs 87); Parakeet's output is
  no more repetitive than Whisper's (4-6 % repeated 3-word runs).
- **Downloads trust the Windows certificate store** (`webclient.py`, truststore): an HTTPS-inspecting network made
  Python downloads fail intermittently while curl worked. Used for Parakeet, the speaker model and the GPU pack.
- **Ready for a fine-tune on corrected meetings (planned):** a manual line edit keeps what the model heard in
  `meeting_segments.raw_text` (first edit only), `meetings.speech_model` (migration 010) records which model made
  each transcript, and `pip_parakeet_dir` points PIP at a fine-tuned ONNX export (used as is, never downloaded or
  checksummed; stored as `parakeet-tdt-0.6b-v3@<folder>`). Training itself needs NeMo + the original
  `nvidia/parakeet-tdt-0.6b-v3` checkpoint (the ONNX files can't be trained), then the same ONNX export. Corrected
  meetings double as a test set: WER of raw_text vs text before and after.
- **Not yet:** personal vocabulary does not steer Parakeet (Whisper's hotwords did; names are still re-cased after
  recognition). NeMo's phrase boosting for TDT (a boosting tree added to token scores in greedy decoding) could be
  ported to onnx-asr's Python decoding loop. VibeVoice-ASR (Microsoft, 8.7 B parameters, 17 GB in bf16) was
  considered and dropped: it doesn't fit the 8 GB GPU / 14 GB RAM without 4-bit quantization.

## ADR-040 — Parakeet on the GPU; the user's vocabulary boosts names
- **GPU:** transcription and summaries never run at the same time (the worker unloads one before the other), so
  Parakeet uses the NVIDIA GPU when it can: onnxruntime-gpu's CUDA provider, 149x real time for the model alone
  (vs 15x on the CPU), a 28-min meeting through the whole pipeline in 36 s instead of 198 s (VAD and voiceprints,
  on the CPU, are now most of it). Same model, same accuracy. The CPU stays the fallback: no CUDA DLLs, no NVIDIA
  card, or a GPU error mid-meeting (the model is reloaded on the CPU and the meeting carries on).
- **Which onnxruntime-gpu:** 1.24.4. From 1.27 on the PyPI builds use CUDA 13; Whisper's CTranslate2 uses CUDA 12,
  and one CUDA version keeps the GPU pack to one set of DLLs. onnx-asr excludes 1.24.1, 1.25.x and 1.26.0, so 1.24.4
  is the newest CUDA 12 build it accepts. It also needs the CUDA runtime and cuFFT (cuFFT references nvJitLink): added
  to `requirements-gpu.txt`, to `CUDA_PARTS` in `speech/stt.py` and, pinned with SHA-256, to the GPU pack
  (+~240 MB download). The packaged app bundles onnxruntime-gpu (it also runs on the CPU);
  `tools/build_exe.ps1` removes the CPU `onnxruntime` that Piper and faster-whisper pull in (same folder) and
  stops if the CUDA provider is missing.
- **Phrase boosting** (`speech/boost.py`): the idea of NeMo's GPU phrase boosting for TDT, in onnx-asr's greedy
  loop. The vocabulary becomes a tree of the model's word pieces (fewest-pieces and greedy splits, as written and
  capitalised, since the SentencePiece file isn't shipped); while decoding, a piece that starts a phrase gets +0.5
  and a piece continuing one +5 (log-probability) - compared on the raw logits, so it costs no time. One bonus for
  every piece cost 1.8 points of AMI WER at the useful strength (false starts from short first pieces); splitting
  first/next kept it at +0.1. Measured: the user's 16 terms in synthetic sentences (4 Piper voices) spelled exactly
  23 -> 33 of 64 (Piper is random: +-3), made-up names 11 -> 15 of 16; AMI WER 36.01 -> 36.11 %.

## ADR-041 — Gemma 4 E4B replaces qwen3:8b as the local summary model
- **Test:** the production careful pipeline (`summarize()`, same prompts, same sampling, same context and topic
  hints) on all 7 of the user's real meetings (5-60 min) in a copy of the database, 2 runs per model, Ollama 0.40 on
  the RTX 3070 Laptop (8 GB). Scored automatically (speed, failures, timeline coverage, owners, recall against the
  two Kimi summaries, run-to-run stability, whether each deadline occurs in the transcript) and by reading the items
  against Kimi's summaries and two transcripts.
- **Result:**

  | | gemma4:e4b | qwen3:8b |
  |---|---|---|
  | time per meeting (careful) | 88 s | 152 s |
  | GPU memory at 16k context | ~4.8 GB | ~6.2 GB |
  | failed runs | 0/14 | 0/14 |
  | key points per meeting | 10.1 | 6.6 |
  | action items per meeting | 4.4 | 7.0 |
  | deadlines not in the transcript | 0 of 2 | 19 of 38 |
  | recall of Kimi's action items (word overlap) | 0.26 | 0.38 |

  Qwen lists more action items, but many of its extras are wrong. It adds deadlines nobody said, some copied from
  the prompt's own examples ("by noon tomorrow", "immediately"), and dated items go to the calendar. It also lists
  things already done in the meeting, assigns the wrong owner more often and records advice as decisions (the
  ADR-032 weakness). Gemma's summaries and key points are more accurate and cover the meeting better. Its weaknesses:
  fewer action items (once 0 where Kimi found 3), sometimes a spoken sentence copied in as a task, and schedule
  announcements listed as decisions. For an ADHD tool, wrong tasks and made-up deadlines cost more than a missed
  item, so Gemma wins.
- **Changes:** `models.DEFAULT` / `local_ai.DEFAULT_MODEL` = `gemma4:e4b` (catalog entry added; recommended on an
  8 GB GPU), the user's setting switched. `clean()` now writes key-point times the same way (`[mm:ss] text`; Gemma
  often drops the brackets) and maps the owner "we"/"us" to "Everyone". Sampling unchanged (Gemma was tested with
  Qwen's values). qwen3:8b stays in the catalog and on disk; it can be removed in Settings.
- **Not done:** Gemma's own sampling advice (temperature 1.0, top_k 64) was not tried. Neither was a prompt change to
  raise its action-item recall. Gemma 4's other sizes were not tested.

## ADR-042 — Connected apps: keys with permissions, a home-network listener, webhooks and MCP
- **Context:** the user wants anyone to be able to build their own iPhone/Android app (or script, or AI assistant)
  and connect it to PIP on their own PC, without PIP shipping an app. Until now the API listened on 127.0.0.1 only
  and had no authentication (only the desktop app used it).
- **Decision:**
  - *Keys:* `access/apps.py`. Each connected app or phone gets its own key (`pip_` + 40 random characters; only
    the SHA-256 is stored, migration 011) with permissions `meetings:read`, `meetings:write`, `record`, `tasks`,
    `events`. Keys come from *Settings > Connected apps* or from a one-time 8-character pairing code (10 min,
    10 wrong codes lock pairing for 10 min) swapped at `POST /api/v1/pair`.
  - *One guard for every route:* `access/guard.py` (ASGI). Callers on this PC without a key keep full access, but
    the Host header must be local and a browser's Origin must be local (closes DNS-rebinding and cross-site
    requests, which were open before). Calls with a key are checked against `apps.RULES`. Settings, the device,
    firmware and the app list are never open to keys. Other machines need a key, except for the phone pages,
    pairing, health and the API docs. A request through a tunnel on this PC (`X-Forwarded-For`,
    `Tailscale-User-Login`) counts as remote.
  - *Home network:* `access/lan.py`. A second uvicorn server (HTTPS, port 18424, off until turned on or a phone is
    paired). The certificate comes from PIP's own CA, **name-constrained** to private ranges, `.local` and the PC's
    name, so trusting it on a phone can't be abused for other sites. The server certificate is re-made when the
    PC's addresses change.
  - *Webhooks:* `access/webhooks.py`. Meeting events are POSTed with an HMAC-SHA256 signature and no meeting
    content.
  - *MCP:* `mcp_server.py` (MCP Python SDK 2.x `MCPServer`). Every tool calls the REST API (in-process over ASGI
    with the caller's key, or over HTTP from the stdio launcher), so permissions are enforced in one place.
    Served at `/mcp` (stateless, JSON responses) and over stdio (`PIP.exe --mcp`, `tools/pip_mcp.py`).
- **Not chosen:** OAuth (no account server; pairing codes are simpler for a home device), MCP resources (a
  resource callback can't see the caller's key, so it could leak transcripts to a key without `meetings:read`), and
  plain HTTP on the network (phones need HTTPS for the microphone, and keys would travel in the clear).
- **Guide for app builders:** `docs/API.md`.

## ADR-043 — Bring your own device: record on this PC, with a phone, or from any app
- **Context:** meetings could only be recorded by the PIP board (or imported as a file). The user wants anyone to
  record with whatever they have: the PC's microphone, a headset or USB microphone, the sound of a Teams/Zoom/Meet
  call, or a phone. No PIP phone app.
- **Decision:**
  - *This PC* (`capture/pc.py`, `soundcard`): any Windows microphone plus WASAPI loopback of the default output.
    Each source is read in 20 ms blocks at 16 kHz. A mixer on the wall clock takes what is due from each, because
    loopback hands out silence faster than real time when nothing plays, so the sample count can't be the clock.
    The mix goes into the meeting's normal WAV through `MeetingService` (storage, crash recovery, transcription
    and summaries unchanged). Both tracks are also kept side by side in `<id>.tracks.raw`.
  - *Room vs. call:* lines clearly louder in the PC's sound are the call, the rest the room. The two sides are
    clustered separately, so a remote voice never merges with a local one. One voice on the microphone is named
    after the user. Mixing both into one track
    would lose this.
  - *Phones and apps:* `WS /ws/record` (`capture/stream.py`) takes PCM16 at any rate, or WebM/Ogg/MP4 decoded by
    PyAV in a thread. A dropped connection leaves the meeting open, and `resume_meeting` carries on. The phone page
    (`host/phone`, served at `/phone` over the ADR-042 home-network listener) records with Web Audio and sends
    PCM16, uploads files, and takes Android share-sheet files (Web Share Target). For iPhone it explains a "Send
    to PIP" Shortcut.
  - Pause drops audio (shorter recording, not silence). There are checks before and during a recording: a mic
    test (`GET /recording/level`), a warning after 12 s of silence, a Bluetooth-headset warning (hands-free
    profile), and sources that reopen after an unplug.
- **Not chosen:** a live transcript while recording (the user doesn't want it; transcripts are made after the
  meeting as before), a consent reminder (not wanted), and a watched folder or USB drive for recorder files (not
  wanted). Phone over USB cable isn't possible without a phone app; the cable only charges.

## ADR-044 — Long meetings: part-by-part notes stay; map-reduce lost
- **Test:** `tools/compare_summary_chunking.py` on the 5 real meetings of 26-60 min (a database copy, gemma4:e4b on
  the RTX 3070). Both methods are cut into ~2.5k-token parts so they really split, and both get the same careful
  tail (check against the transcript, write-up). *Parts* (PIP): non-overlapping parts at speaker turns,
  structured JSON notes per part with [mm:ss], one structured merge. *Map-reduce*:
  overlapping character chunks (100-token overlap), a free-text summary per chunk, one structured final call.
  Reference: the single-pass careful summary, and Kimi's where stored.
- **Result (averages):**

  | | parts | map-reduce |
  |---|---|---|
  | action-item recall vs. references | **0.72** | 0.17 |
  | action-item precision (matches a reference) | **0.79** | 0.25 |
  | key-point coverage of the meeting (5-min bins) | **0.85** | 0.30 |
  | action items per meeting | 5.8 | 2.0 |
  | deadlines not in the transcript | 0 | 0 |
  | time per meeting | **104 s** | 115 s |

  Map-reduce lost all action items in 2 of 5 meetings. The free-text chunk summaries drop the [mm:ss] of what was
  said, so items can't be checked against the transcript, and commitments get folded into prose.
- **Decision:** keep the part-by-part path (`summarize.py`). No overlap was added (not tested).

## ADR-045 — Wi-Fi without the app (hotspot + QR, WPS) and pairing a PC over Wi-Fi with a code
- **Context:** Wi-Fi and the link token reached PIP only over USB from the app (ADR-019: "only a PC that was once
  cabled can drive PIP"). The user wants a simpler way onto Wi-Fi without the app, and BYOD use (ADR-043) means a PC
  may never be cabled.
- **Decision:**
  - *Entry:* BOOT hold (the existing 1.2 s rescue gesture) on the home screen with no step opens a device-local
    **Set up PIP** menu (`UI_STATE_SETUP`, screen 15). It works like the voice picker: KEY click moves, KEY hold
    starts, BOOT click goes back. The PC's UI_UPDATE never overrides it. A board with no saved network that never
    met the app opens the hotspot by itself after 60 s.
  - *Wi-Fi with a phone:* APSTA mode with a WPA2 hotspot `PIP-xxxx` (random 8-character password), shown as a
    standard `WIFI:` QR code (Nayuki's qrcodegen, MIT, vendored in `ui_core`; decoded by OpenCV in the test). A
    captive page (`dev_portal.c`: esp_http_server + a catch-all DNS) lists networks and saves the chosen one through
    the same path as DEVICE_CONFIG (`net_link_set_save` → NVS → `net_link_apply`), then PIP joins exactly that
    network. Three failures report "check the password" and drop the network. The hotspot closes 15 s after PIP is
    online, or after 10 min. While waiting for a phone, the station stops retrying so the radio stays on the
    hotspot's channel.
  - *WPS:* push-button mode, 2 min; the credentials go through the same save path.
  - *Pairing a PC:* PIP shows a 12-character code from a 32-symbol alphabet (60 bits) for 10 min. Frames
    PAIR_REQUEST / CHALLENGE / CONFIRM / RESULT (0x19-0x1C) before authentication: X25519 (mbedtls on PIP,
    `cryptography` on the PC), tags HMAC(SHA-256("PIP-PAIR-C"|code), label | pc_pub | pc_nonce | dev_pub |
    dev_nonce | MAC). PIP's tag comes first, so a wrong code is caught on the PC before it confirms. The link token
    is sent under AES-256-GCM with HMAC(ECDH, "PIP-PAIR-K" | transcript), and the transcript is the AAD. A passive
    listener gets nothing. An active attacker needs the code, and 60 bits can't be brute-forced from a tag in useful
    time. Three wrong confirmations close pairing. A PIP that was never cabled makes its token at that moment.
  - The USB path is unchanged.
- **Memory:** idle internal heap 33.8 KB on hardware (1.8.2: 35.2 KB). The portal's buffers are PSRAM and only
  allocated while the page scans; httpd + DNS tasks exist only during setup. A first build with static buffers left
  29.9 KB and was replaced by 1.9.1.
- **Not chosen:** BLE provisioning (needs an app, and BT costs far more internal RAM), SmartConfig (needs an app),
  a 6-digit code with a plain HMAC (offline brute force from one captured exchange), a full PAKE (no maintained
  Python + ESP-IDF pair; a 60-bit code with ECDH gives the same protection here).
- **Not yet on hardware:** the hotspot, WPS and pairing with real button presses (1.9.0/1.9.1 were installed by OTA
  and run stably; `simulate-button` is simulator-only).

## ADR-046 — Parakeet hears joined speech pieces; lines still break at pauses
- **Problem:** transcripts lost words where the recording clearly had speech. On the user's 54-min far-field meeting
  (median level -44 dBFS) the VAD at Silero's default threshold 0.5 marked 124 s of speech that got no line, and
  the pieces it cut at every 0.5 s pause (~3 s each, 151 per 10 min) gave Parakeet too little context: it dropped
  and garbled words (whole phrases came out as unrelated words).
  Batching (4 chunks per run), vocabulary boosting and gain normalisation made no real difference.
- **Change** (`speech/parakeet.py`): VAD threshold 0.35; speech pieces less than 2 s apart are joined (the pause
  included) into chunks of up to 20 s (`join_spans`); 0.25 s of audio either side of a chunk, never overlapping the
  next. A line ends at a sentence end (>= 1.5 s, as before) **or** where the next token begins >= 0.9 s after the
  last, so lines still follow turns inside a longer chunk.
- **Measured** on a copy of the user's 8 meetings (4.5 h), the full pipeline with CAM++ + NME-SC, against the
  speakers saved in the database (not ground truth; the newest meeting's saved speakers came from the old
  chunking itself): words 36,588 -> 38,956 (+6.5 %; +18 % on the far-field meeting, two 10-min stretches +15 / +31 %),
  same speaker count in all 8, agreement with the saved speakers 0.930 -> 0.918 (the 7 fair meetings ~equal),
  lines spanning two saved speakers 3.7 -> 6.4 min (without the pause rule: 7.0). No AMI references on the PC this
  time, so no WER; read side by side, the joined chunks are clearly more accurate.
- **Next:** ES7210 input gain is 30 dB with peaks at -12 dBFS (about +6 dB headroom); the fine-tune on corrected
  meetings (ADR-039).

## ADR-047 — Brand: Functionalist style, Terracotta light and Station night dark
- **Superseded by ADR-048** (cool Zinc + Indigo brand). Kept for the record.
- **Problem:** the desktop app had grown its look screen by screen: an ivory/amber palette, ~60 inline hex colours
  (error reds, success greens, calendar violets), no dark mode and no written rules, so every new view drifted.
- **Choice (the user's, after comparing 14 styles and 14 palettes):** the *Functionalist* style (soft rounded
  controls, a round dial for time, kind dots, flat surfaces, colour only as a signal), the *Terracotta* palette for
  light and *Station night* for dark (amber readouts, matching PIP's space station on the device). Written up in
  `docs/BRAND.md`.
- **How:** every colour is a token named by its job (`paper`, `surface`, `ink`, `muted`, `line`, `accent`, `ok`,
  `danger`, `event`, `highlight`, with `-soft`/`-line`/`-ink` variants) in `index.css`; dark mode redefines the same
  tokens under `:root[data-theme="dark"]`, so components never test the theme. The old `amber`/`sage` names became
  `accent`/`ok`, `bg-white` became `bg-surface`, and all inline hex colours went. The theme follows Windows unless
  Settings → Appearance pins it (`localStorage` `pip-theme`, applied before first paint).
- **Contrast:** every text pair the app uses is ≥ 4.5:1 in both palettes (the terracotta was darkened from
  `#c4572e` to `#b5502b` so white button text passes).
- **Not changed:** the 1-bit device UI, the device mirror and meeting speaker colours.

## ADR-048 — Brand: cool Zinc + Indigo, Zinc night dark (replaces ADR-047)
- **Superseded by ADR-049** (navy sidebar, blue accent, pastel cards). Kept for the record.
- **Why:** after living with the warm Terracotta brand for a day the owner wrote a design spec that bans warm
  backgrounds, terracotta/brown accents, serif type, 0 px corners and heavy dividing lines, and asks for a calm,
  high-contrast productivity look. Options were compared in a theme explorer (accent, neutrals, font, corners,
  sidebar style, contrast fixes, light/dark).
- **Choice (the owner's):** Indigo accent (`#4f46e5`), Zinc neutrals, the Windows system font (Segoe UI Variable;
  Cascadia Mono for numbers), cards 14 px / controls 8 px / pills round, a filled active sidebar item, and a dark
  version (Zinc night, indigo `#818cf8`). `docs/BRAND.md` rewritten.
- **Contrast:** checked with WCAG 2.1. All text passes 4.5:1 except two pairs the owner chose to keep as specified:
  completed items (`done` `#a1a1aa`, 2.6:1) and green status text (`ok` `#16a34a`, 3.3:1 on white). Both always
  come with a second cue (strikethrough + check, a dot). The light danger red was darkened to `#b91c1c` so error text
  on its soft fill passes.
- **How:** same token names as ADR-047 (new: `ink-3`, `done`, `line-strong`, `shadow-raised`), so most components
  changed by value only; `rounded-xl` is remapped to 8 px and `rounded-2xl` to 14 px in `@theme`; `primary`
  buttons became solid accent and `outline` transparent with a stronger border. Today: slim 40 px capture bar first,
  then the raised focus card (eyebrow, 18 px step, step bars in the text column, Done/Pause, metadata pills, a
  2 px/4 px timer ring), Today rows with hover play-to-focus and checked done rows, dashed parked cards with a hover
  "Move to today". The link status moved from the bottom of the sidebar to right under the menu.
- **Not changed:** the device UI, the device mirror, meeting speaker colours, the dark/light switch (ADR-047).

## ADR-049 — Brand: navy sidebar, blue accent, pastel cards (replaces ADR-048)
- **Why:** the owner showed a reference screenshot of a team planner (a coloured sidebar, a light tools rail with
  soft outlined icon tiles, pastel task cards, pill buttons) and a list of habits AI-made interfaces fall back on,
  to be avoided explicitly: warm cream backgrounds, terracotta or brown accents, muddy low-contrast grey text,
  outlines around every box, indigo-to-purple gradients, serif headings, plain Inter/system type with flat weights,
  proportional timer digits, tiny tracked-out capital labels everywhere, wireframe grids, sharp corners, flat
  hierarchy, cramped padding, equal 3-column grids, tags that look like buttons, heavy solid active blocks,
  hover-less lists and emoji icons. ADR-048 itself used capital eyebrows everywhere, a solid dark active nav block
  and an indigo accent, so it broke several of them.
- **Choice:** our own palette in the reference's spirit (not a copy of that product): a navy sidebar (`#1c2554`,
  the current page a lighter navy pill), a clear blue accent (`#2468e8`, white text 5.0:1), a cool near-white
  canvas (`#f5f7fb`) with white cards on a soft navy shadow instead of outlines, and pastel cards by kind (task
  mint, event sky, reminder rose, alarm sun; done = soft grey) whose text is a dark shade of the same hue. Dark
  version "Navy night" uses the same tokens. Font: Figtree (variable, OFL, bundled from `@fontsource-variable`, so
  it works offline) with a real weight scale (400/500/600/700/800); Cascadia Mono + tabular figures for timers.
  Corners: cards 12 px, rows and inputs 8 px, buttons and tags full pills.
- **Contrast:** every text pair passes WCAG 2.1 AA (4.5:1), including completed items (`done` `#626b8a`, 4.7:1 on
  the grey fill) and the secondary text on each pastel; ADR-048's two accepted exceptions are gone.
- **How:** new tokens `side-*` (sidebar), `tint-*` (pastel cards), `shadow-card`; `.eyebrow` became `.meta`
  (sentence case) and every `uppercase tracking-wide` label in the app is sentence case now. The sidebar keeps the
  views and the link status right under the menu; a 64 px **Tools** rail holds PIP device, Settings and a
  light/dark switch as soft tiles (number keys keep their order). Selected states everywhere (meeting list,
  settings sections, segmented controls) are a soft blue fill instead of a solid dark block; progress bars use the
  accent. Inner list items are soft grey fills instead of outlined boxes; dialogs and menus float on shadows.
- **Not changed:** the device UI, the device mirror, meeting speaker colours, the light/dark mechanism (ADR-047).

## ADR-050 — The spoken day summary, with Kokoro as an optional local voice
- **Why:** the owner wants PIP to sum up the day out loud with a local voice, point out tomorrow's items, read the
  action items today's meetings left and ask, by voice, whether each should become a reminder on a given date - all
  on this PC if possible.
- **Voices compared (Dec 2026, this PC: RTX 3070 Laptop 8 GB, 14 GB RAM, Ryzen 7 5800H, Python 3.13, no PyTorch):**
  - *Sesame CSM-1B* (Apache-2.0): conversational and expressive, but needs PyTorch + CUDA (~2.5 GB of wheels), a
    gated download that also needs Llama-3.2-1B, ~3.4 GB VRAM in fp16 (vendor estimate) and `triton-windows`.
    The 8 GB GPU already holds Parakeet and Ollama (gemma4:e4b with a 16k context): they would fight for VRAM.
    Rejected for now.
  - *Kyutai TTS 1.6B* (really ~1.8B, streaming, en/fr): needs PyTorch + the `moshi` server; Kyutai's own numbers
    are for an L40S; no Windows or 8 GB figures published. Same VRAM conflict. Rejected for now.
  - *Gemini 3.8 Flash TTS*: cloud only (Gemini API; a free tier exists but with small, unpublished daily limits, and
    free-tier data may be used by Google). Not local, and the summary is personal - rejected. Google publishes no
    open-weight TTS; Gemma 4 takes audio in, but only writes text.
  - *Kokoro-82M* (Apache-2.0): clearly more natural than Piper, runs through the onnxruntime PIP already ships.
    **Chosen** as the summary's default voice, optional: if the package or files are missing, Piper speaks.
- **Kokoro on the CPU, full precision** (measured on this PC, Ryzen 7 5800H / RTX 3070 8 GB): the int8 model was
  *slower* than real time on both CPU and GPU (4.5 s for 2.6 s of speech - its quantized convolutions run on the CPU
  either way). The full model (325 MB + 28 MB voice pack): GPU 15x real time but a CUDA session held 0.7-1.2 GB of
  VRAM, which meeting speech (Parakeet) and the local summary model (Ollama) need; CPU ~2.4x real time with no VRAM.
  The owner: "if VRAM is a constraint, Piper is okay" - the CPU keeps Kokoro without touching the GPU. The model
  leaves RAM after 10 idle minutes; the day summary synthesizes the next sentence while one plays, so only the first
  sentence waits. Resampling to PIP's 16 kHz now low-passes first (Kokoro's 8-12 kHz otherwise folded into the voice).
- **Speech must not slow the local AI** (the owner: "use Piper as the recommended if Kokoro has any impact"). Ollama
  gemma4:e4b (100 % GPU, 16k context) text generation while a voice speaks nonstop: alone 155 tok/s; Piper with
  onnxruntime defaults 131 (-16 %); Kokoro defaults 111 (-28 %); with 2 threads at the lowest thread priority Piper
  145 (-7 %), Kokoro 137 (-11 %). Speaking like the day summary (a sentence, then its playing time): Piper ~-3 %
  (near noise), Kokoro ~-6 %. So **Piper is the recommended voice** (the default everywhere; the summary's voice
  defaults to PIP's voice), every TTS session runs on 2 threads at the lowest priority (`speech/light.py`), and
  Kokoro steps aside for Piper while a local AI job runs (`MeetingService.ai_busy`: transcription, summary,
  question, voiceprints -> `TextToSpeech.ai_busy`). The Ollama setup itself was already tuned (flash attention, q8_0
  KV cache, the whole model on the GPU). Parakeet under speech was not measured separately; the same guard covers it.
- **PIP's voice** (prefs `speech_voice`, Settings -> Voice): the owner first chose Kokoro "Emma" for the summary
  *and* for everything PIP says, then Piper after the measurements above. `TextToSpeech.default_voice` is used whenever no voice is named (nudges, answers, Try the
  voice); wake-up alarm voices may be Kokoro voices too. Piper stays the fallback for any Kokoro failure.
- **How:** `speech/kokoro.py` (download on request in Settings -> Speech, from the kokoro-onnx GitHub release;
  `kokoro-onnx` must be installed with `--no-deps`, its CPU onnxruntime would replace the GPU build - the packaged
  build already removes it, `tools/build_exe.ps1`); a voice named `kokoro:<name>` routes there
  (`TextToSpeech.synthesize_native/pcm`). `daily/summary.py` gathers today's tasks, reminders, parked ideas and
  meetings plus tomorrow's items (and undecided meeting items due tomorrow) and writes the script itself - no AI,
  so nothing is invented and it is ready at once. `daily/session.py` reads it on PIP or this PC's speakers, then
  asks about each undecided action item of today's meetings (the user's own and unowned first, at most 12) and
  understands the answer with the existing date rules (`calendar/timeparse.py`): a day/time -> reminder, "yes" ->
  its own due date, "task", "park", "not mine", "skip", "stop". The app shows the conversation with buttons for
  every answer.
- **PIP's own speaker and microphone** (the owner: "if PIP is connected, use its speaker and its mic"): output
  `auto` (default) reads on PIP whenever it is linked. After each question the host sends the new **LISTEN** frame
  (0x24, `pip_listen_t`: max_s, quiet_ms, no_speech_ms; firmware 1.10.0): PIP plays its "go ahead" chime over the
  live mic (as after the wake word) and records hands-free with the PC's timing (ends 1.5 s after the answer, 7 s
  of silence, 20 s at most; KEY sends at once). The recording is AUDIO_START activity **6 = ANSWER**: the voice
  pipeline hands its words to the summary (`VoicePipeline.answer_hook`) and never plans them, even when no question
  waits any more. ACK DENIED (PIP busy) or UNKNOWN_TYPE (older firmware): the answer is the next voice message
  ("Hi ESP" + the answer, or hold KEY). The host waits 0.6 s after the last speech chunk before LISTEN, so PIP's
  speaker buffer has drained (half duplex). On this PC instead: the PC's speakers, and the default microphone right
  after the question (`daily/pc_audio.py`, energy gate on the measured noise floor).
- **Starts:** Today -> "Your day" (Read on PIP / Read on this PC), a voice message such as "summarize my day", or a
  daily time (prefs `daily_summary_time`; waits while a focus timer, recording, alarm or overlay is on, up to 1 h).
- **Undecided again:** deleting the reminder, task or parked note made from a meeting's action item (Today, the
  calendar, Parked) makes the item undecided again (`MeetingService.reopen_orphans`, also run at start-up for older
  deletions), so the Meetings view and the next summary offer it again; a reminder dragged onto Parked moves the
  item to "parked" with it.
- **Not yet:** a local-AI (Ollama) retelling of the script.

## ADR-051 — End of day on PIP: only what's coming up until the next day starts
- **Why:** the owner wants to set an end-of-day time in the app; after it PIP should show only what's coming up,
  and once their next day starts (a time they also set), today and coming up again. In the evening the day's
  leftovers are noise; tomorrow is what matters.
- **How:** prefs `day_end_enabled`, `day_end`, `day_start` ("HH:MM", default off, 21:00 / 06:00), Device ->
  End of day, `GET/PUT /api/v1/device/day`. CALENDAR_SYNC carries `day_end`/`day_start` ("" = off; JSON, so no new
  frame type and older firmware ignores them). **PIP decides by its own clock** (`app_day_over`, window from
  end until start, wrapping midnight; `ui_model_t.day_over`), so the switch happens on time without the PC. While
  the day is over the board drops TODAY ("Your day is done. Here's what's coming up.") and the calendar page
  (KEY double) lists COMING UP instead of today's timeline. A focus step in progress still shows as "Next:".
- **Which day is "today":** the PC's, with the user's day as the boundary (`calendar/agenda.py: logical_today`):
  before `day_start` it is still yesterday, so at 01:30 with a 06:00 start the new date's items are in COMING UP,
  not hidden in a TODAY PIP doesn't show. The footer date is the calendar date. The host's 1 Hz tick re-sends the
  calendar when that day changes (at midnight too when the feature is off; before, a PIP left on overnight kept
  yesterday's list until something else changed).
- **Alternatives rejected:** the PC filtering the lists and pushing at the right moments (a PIP away from the PC or
  on battery would never switch); an end time only, with midnight as the new day (the owner wants their own start).
- **Verified:** firmware 1.11.0 on the board via OTA: a just-passed end time hid TODAY and moved today's open item
  into COMING UP within a few seconds; at the start time the normal board came back with the real date.

## ADR-052 — Brand: ink and white panels, signal red for today (replaces ADR-049; replaced by ADR-069)
- **Why:** the owner asked for a Teenage Engineering principle — the thing in focus (today) gets one distinct colour —
  and a layout closer to a reference planner (black chrome, large light panels, an upcoming feed, soft tags), while
  keeping the written avoid-list: no cream, no terracotta, no indigo-to-purple, no Inter, no SaaS card shadow, no
  tracked-out capital labels.
- **Choice:** content sits on large white panels (26 px) on a cool near-white page (`#f3f4f6`). The main action is
  ink, not royal blue. **Sidebar:** the owner chose a light sidebar by day and a black one at night (the first draft
  of this ADR said black in both); the tools strip beside it was folded into the sidebar's foot (device, settings,
  light/dark, shortcuts), so every page has one navigation column. **Today** — the date, the active Today item, event dots — is one signal red (`#c42318` on
  paper, `#ff6a5c` on the sidebar). Kind pastels stay so a task, reminder, alarm and event still read apart. Figtree
  stays. Buttons and segmented controls 10 px. Panels have no drop shadow. **Kind pills** (a later request of the
  owner's, which lifted the first draft's "no pill tags"): every item carries a round pill with an icon in its kind's
  colour, the same on every page, so a reminder never reads like a task; important is the today red with a flag.
  The Today list became plain rows with a kind-coloured checkbox, and its day strip a scrolling date picker
  (wheel, a week back/on, Today, a month popover).
- **Not a copy** of the reference product: PIP's own names, mascot, and focus-first Today stay.
- **Not changed:** the 1-bit device UI, the device mirror, meeting speaker colours.

## ADR-053 — Questions about meetings: one scope, retrieval sized to the local model, chats under Recent
- **Why:** "This meeting" sent the meeting's notes and its whole transcript (up to 52,000 characters, estimated at
  4.2 characters a token = 12.4k tokens) and sized `num_ctx` to fit, capped at 16k. Real tokenizers count names,
  times and short words closer to 3.3 characters a token, so an hour-long meeting overflowed and Ollama answered
  HTTP 400 "the prompt is longer than the context length currently available to the model". The owner also asked
  for one scope (every question searches all meetings), retrieval for the local model and the full material for
  Kimi, conversations kept under Recent, and copy buttons.
- **Options weighed for the local model** (gemma4:e4b on an 8 GB GPU that also runs Parakeet; local AI comes first,
  so nothing may add VRAM or a second model download for this):
  - *BM25 over FTS5 chunks* — already indexed (`meeting_fts`: speaker turns + summary parts, porter stemming), no
    model, milliseconds. Misses questions that share no word with the answer ("takeaways"). **Kept**, as the base.
  - *Embedding retrieval / hybrid + reranking* — the repo has no text embedder (CAM++ is a voiceprint model). It
    would need a second Ollama model (embeddinggemma ~0.6 GB, nomic-embed-text ~0.3 GB) beside the chat model in
    8 GB, a vector for every old turn (minutes of indexing, redone after each re-transcription) and a cross-encoder
    for reranking. The vocabulary gap it closes is mostly closed by the summaries (below). **Not now**; a later
    embedding stage would slot in as a second scorer in `_meeting_scores` and `_windows`. Reranking is done
    lexically instead: passages are ordered by bm25 times how many of the question's words they hold.
  - *Summary-first routing* — every meeting's notes (outcome, summary, decisions, action items) are short and
    written in plain words; matches in them weigh 1.5x and route the question to the best 5 meetings, whose notes
    go in as a card before any transcript passage. **Kept**: it answers "what did we decide" questions cheaply and
    gives the model context for the passages.
  - *Query rewriting by the model* — one more call before every question (+3-8 s on the GPU) and a 4B model invents
    words. **Rejected**; rewriting is deterministic instead: stop words out; a follow-up ("and who owns that?")
    borrows the last questions' words and prefers the meetings the last answer cited; date words (today,
    yesterday, this/last week or month, last N days, a weekday, "Nov 18") filter meetings; outcome words
    (takeaways, decided, action items, next steps, recap...) read the notes, and with no other match the newest
    meetings' notes.
  - *Map-reduce over chunks* — one call per chunk plus a merge: 30-90 s per question on this GPU. **Rejected** for
    interactive questions (the summaries already are a map-reduce, made once per meeting).
  - *A budget sized to `num_ctx`* — **kept**: every question uses one fixed context (8192) so Ollama never reloads
    the model between questions; the prompt may use `num_ctx - 800 (answer) - 6 %` tokens, estimated
    pessimistically (3 ASCII characters a token, any other character a token). Units go in best first (best
    meeting's card, its best passage, the next meeting's card, ...) while they fit; the conversation so far takes at
    most 20 % (oldest turns dropped first). If Ollama still says the prompt is too long (it can have less room than
    asked for), the question is rebuilt once for half the context.
  - *KV-cache-friendly order* — **kept**: fixed instructions first, then the material (meetings oldest first, card
    before passages in time order), then the conversation, the question last. A follow-up that reads the same
    material reuses Ollama's cache of that prefix; with the old order (question and history first) nothing could.
  - *Citations* — **kept**: each meeting is a `## Title` heading (two meetings with one title get their date),
    transcript lines carry `[mm:ss]`; the answer cites `[Title @ mm:ss]` / `[Title]` and only the cited places
    become source buttons that open the meeting at that moment.
- **Kimi** (a large context window, billed per token) gets the full relevant material instead: the same routing
  picks up to 8 meetings, sent with their notes and whole transcripts (up to 200,000 characters, ~50k tokens),
  in the same cache-friendly order. No passage picking.
- **Scope:** the "All meetings / This meeting" switch is gone; `meeting_id` stays in the API for connected apps and
  MCP as a filter (same retrieval, never the whole transcript for the local model).
- **Chats:** `POST /meetings/ask` with `save` (or `chat_id`) keeps the conversation as a chat of kind `meeting` in
  `service/chats.py`, with each answer's sources; follow-ups take their history from the saved chat. It is listed
  under Recent; opening it shows only the chat (route `/meetings/ask/<id>`), not the meeting page. A connected
  app's key never writes into the chat list. Copy: the whole conversation (questions, answers, sources) or one answer.
- **Verified:** `tests/unit/test_meeting_ask.py` — routing, date and follow-up rewriting, duplicate titles, eight
  one-hour meetings with long notes and a long history never over the budget at 4k/8k/16k (and still within the
  context at 2.5 characters a token), the overflow retry, Kimi's whole transcripts, the chat record over HTTP with
  the fake Ollama; the desktop E2E asks a question, finds the chat under Recent, reopens it and copies.

## ADR-054 — Notes as Markdown blocks, a lean own editor, and voice notes from PIP
- **Why:** Notes were a flat list of typed blocks in `note_blocks` with no links, no headings, no nesting and no way
  to dictate one to PIP. The owner asked for a block editor with `/` commands, inline shortcuts, drag to reorder,
  `[[` links with backlinks, `@` mentions of tasks and reminders, nested pages, icons, favourites, recently viewed,
  full-text search, and voice notes from the board, while folders, tags, task links and the Obsidian export keep
  working.
- **Editor options weighed:**
  - *TipTap / ProseMirror, Lexical, BlockNote, Milkdown* — rich, but each brings a document model of its own
    (100-300 KB gzip with the extensions needed), its own Markdown round trip that has to be taught our callouts,
    toggles and mention links, and its own styling to undo so only brand tokens show. BlockNote is the closest
    match but ships Mantine/its own look.
  - *Own editor* — **chosen.** A page is a list of blocks; the focused block is a plain auto-height `<textarea>`
    holding that block's Markdown text, every other block is rendered (`components/notes/BlockEditor.tsx`,
    `Inline.tsx`, `blocks.ts`, ~630 lines, no dependency). Typing a Markdown prefix (`# `, `- `, `[] `, `> `,
    `---`, ```` ``` ````) turns the block, `/` opens the command menu, `[[` and `@` open pickers, Ctrl+B/I/E/K and
    typed `*` `_` `` ` `` wrap a selection, HTML5 drag and drop or Alt+Shift+arrows move a block. Native
    textareas keep IME, spell check, undo inside a block and screen readers working without a contenteditable
    layer. Cost: no rich selection across blocks (each block is edited on its own).
- **Storage: Markdown is the source of truth** (`notes.body_md`, migration 020). The host parses and writes it
  (`notes/markdown.py`): paragraphs, `#`-`###`, bullets/numbers/to-dos with 2-space indents (3 levels), quotes,
  callouts `> [!tone]`, `---`, fenced code, toggles as `<details><summary>`. Plain paragraphs that would read as
  another block are escaped with `\`. The Obsidian vault and any Markdown viewer read the same text; the old
  `note_blocks` rows are converted once at start-up and left in place.
- **Links:** `[[Title]]` (Obsidian's form) links by title, case-insensitive. `note_links` is rebuilt on every save
  and gives backlinks ("Linked from", with the line that mentions the page); renaming a page rewrites `[[Old]]` in
  the other notes. A link to a page that does not exist yet creates it when clicked.
- **Mentions:** `[@Title](pip:task/<id>)` / `pip:reminder/<id>` - a normal Markdown link, so exports stay readable.
  Mentions also write `item_links` both ways, so the task shows the note; clicking one opens the task's tab or the
  reminder's day.
- **Pages:** `parent_id` nests pages (no cycles: `can_nest`); deleting a page moves its children up a level.
  Icons are a fixed list of names drawn with the app's icon set (no emoji). Favourites reuse `starred`;
  `viewed_at` feeds "Recently viewed". Search is the existing FTS5 index over the plain text: every word as a
  prefix, title weighted 6x by bm25, with a snippet.
- **Voice notes:** a sixth row in PIP's picker, "Note", sends AUDIO_START activity 7 (`Activity.NOTE`); with the
  wake word, saying "note ..." first picks it. The pipeline never plans these: the transcript (raw kept in
  `raw_transcript`, from `stt.last_raw` before filler cleanup) goes to `notes/voice.py`. The local AI
  (the meetings' Ollama client, JSON schema `{title, markdown, tags}`) tidies it - fillers out, punctuation,
  headings and bullets, nothing added. A **faithfulness check** rejects the AI's text when it has numbers never
  said, more than 25 % words never said, or keeps under half of what was said; then, or when local AI is off
  (`voice_note_ai` = off) or fails, the rule-cleaned transcript is split into paragraphs. **Never Kimi** - a voice
  note is private and a silent fallback to a paid cloud model is what ADR-013 forbids for planning too.
  Tags are **offered, not applied** (`notes/tagging.py`): the user's own tags that are said, meeting topics from
  `topic_catalog()`, and tags of notes that share words or are linked, each with its reason. The note shows a
  "from PIP" pill and its spoken words; PIP shows "Note saved: <title>".
- **Long notes on PIP's microphone, started from the app** (added after the owner asked to record "for as long as
  possible" with PIP's mic, triggered from the app): **Record on PIP** on the Notes page sends LISTEN with its
  former reserved field as `activity` = 7 (NOTE) and `max_s` 0. PIP (firmware 1.13.0) records on the meeting screen
  labelled "Note", with no time limit and no pause cut-off, until the app's **Stop** (new frame 0x25 RECORD_STOP) or
  a KEY hold on PIP. Older firmware would read that LISTEN as a short answer, so the host refuses to send it below
  1.13.0 and the app says "Update PIP". Every NOTE stream (this one and a Note picked on PIP) now goes to
  `notes/recording.py` instead of memory: the meetings' WAV writer on disk (`<data>/notes_audio/`, gap fill, an
  unfinished file is picked up at the next start), so an hour is ~115 MB of disk and survives a crash. It is
  transcribed on the light voice model in 2-minute pieces cut at the quietest moment - not the meeting model (which
  would load next to Ollama, against "local AI first") and not in one go (a voice command waits at most one piece).
  The local AI tidies the words in parts of ~6,000 characters (~5 minutes of speech, well inside its context),
  each part with its own faithfulness check; a part that fails keeps its rule-cleaned words. The WAV stays beside
  the page as `<note id>.wav`. The app shows the running time, then transcription and tidying progress
  (`note_recording` events), and opens the page when it is saved.
- **Verified:** `tests/unit/test_notes_editor.py` (Markdown round trip of every block kind, legacy kinds, links,
  backlinks, rename, nesting, delete, mentions to item links, search, the legacy upgrade, tag suggestions, the
  faithfulness check, voice notes through `tests/support/fake_ollama.py` incl. an invented fact rejected and the
  rules fallback, the NOTE activity routing, the API end to end); `tools/e2e_notes.py` in the desktop E2E types a
  page with `/` commands, a `[[` link and an `@` mention, checks the saved Markdown, ticks a to-do, drags a block,
  follows the mention, the link and the backlink, searches, and records a voice note on the simulator
  (`sim_rlcd --mic`).

## ADR-056 — Signed updates with permission, and error reports the user reads before sharing
- **Why:** the packaged app (ADR-034) had no way to learn about a new version, and a user hitting a problem could only
  export a raw diagnostics file (settings, logs) by hand. Both need care: an updater is a way to run code on the
  user's PC, and a report is a way for their words to leave it.
- **Feed:** GitHub Releases of the public repository. Every release carries `PIP-update.json`, read from
  `https://github.com/snehchandel/Pipsphere/releases/latest/download/PIP-update.json` (drafts and pre-releases are never
  "latest"; `PIP_UPDATE_URL` overrides, the tests and the E2E stack point it at a closed port). Every hop, redirects
  included, must be HTTPS (an httpx request hook refuses the rest).
- **Manifest (format 2):** `{"signed": {...}, "key": "<id>", "sig": "<base64>"}`. `signed` holds app, version, published,
  notes, firmware (the bundled firmware version) and `assets` per platform: `windows-x64` -> `PIP-Setup-<version>.exe`,
  `macos` -> `PIP-<version>.dmg`, each with an https URL ending in that name, a size and a SHA-256. The signature is
  Ed25519 over canonical JSON of `signed` (sorted keys, no spaces, UTF-8); the key id is the first 8 hex digits of the
  SHA-256 of the raw public key, and `updates/manifest.py` `TRUSTED_KEYS` maps ids to public keys so a key can be
  rotated by shipping the new one a release ahead. Unknown platforms are skipped (an older app reads a newer
  manifest), known ones are checked field by field, and a version that is not newer is ignored.
- **The signing key** never enters the repository or its tests. `tools/sign_release.py new-key` makes it in the OS
  credential store through `keyring` (service `pip-release`: Windows Credential Manager, the macOS Keychain or the
  Secret Service on Linux) and prints the `TRUSTED_KEYS` line; `backup-key FILE` writes it out once for an offline
  backup (lose it and every installed copy needs a manual update to a new key). CI and other machines pass it in
  `PIP_RELEASE_KEY` (base64 seed or a PEM file path). Tests make throwaway keys.
- **Choices (Settings > Updates & help):** *Check for updates* is on by default (every 6 h, first 2 min after
  start). *Install updates automatically* is off until the user answers the question once, in the setup wizard or
  on the Updates card; without it a new version is only shown with its notes and an *Update now* button.
- **Download and install:** the installer for this system is downloaded in the background to `<data>/updates/`, its
  size and SHA-256 checked, and checked again right before it runs. It installs only at a quiet moment: no recording
  (PIP, PC or phone), no running focus timer, no meeting transcription or summary, no voice command, no ringing
  alarm, no firmware update, no spoken day summary (`QuietState`; if the state cannot be read, it counts as busy).
  Automatic installs also need 2 minutes of continuous quiet; *Update now* goes at the first quiet moment.
  `PlatformInstaller` keeps the per-system step behind one interface:
  - **Windows:** the Inno Setup installer with `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /update=1 /relaunch=…`
    and a log in `<data>/updates/`. PIP quits; `InitializeSetup` waits up to 60 s for PIP's single-instance mutex to
    go; the installer replaces the program files (data in `%LOCALAPPDATA%\PIP` is untouched) and its `[Run]` entry
    starts PIP again (`--updated`, `--background` if the window was hidden).
  - **macOS:** a shell script that waits for PIP to quit, mounts the `.dmg`, checks the app with
    `codesign --verify --deep --strict` and `spctl --assess`, replaces the bundle with `ditto`, detaches and opens PIP.
  - A copy run from the source folder never installs (it shows the version and says to update with git).
  After the restart the app shows "PIP was updated from X to Y" and, if the bundled firmware is newer than the
  board's, offers it through the existing in-app firmware updater (one click, never automatic).
- **Release:** `tools/release.ps1 -NotesFile notes.md` builds (`build_exe.ps1`), signs the manifest and creates a
  **draft** GitHub release with `gh` (or replaces the assets of an existing draft); it never publishes and never
  pushes. The maintainer reviews the draft and publishes it with the `gh release edit vX --draft=false` it prints. The
  Mac `.dmg` is added to the same manifest with `sign_release.py sign --merge PIP-update.json --asset macos=…`.
- **Error reports:** *Send error report* (Settings > Updates & help, Settings > General > Getting help, the error
  banner and failed-action messages) opens a dialog: the user writes what happened, PIP builds the report on the PC
  and **shows every file in it, exactly as it would be shared**. Files: README, summary.json (versions of the app,
  firmware bundled and on the board, Windows or macOS, Python; transport and link facts), errors.txt (end of
  `errors.log`), events.txt (recent `event_log` problems), device.json (PIP's diagnostics), pip.log (end of the main
  log, optional), problems.json (the opt-in list below), note.txt.
- **Scrubbing (`reports/scrub.py`), before the user sees anything:** keys and tokens (Kimi `sk-…`, app keys `pip_…`,
  long hex such as the link token, bearer and `password=`/`token=`-style values, GitHub and JWT tokens), the secrets PIP
  holds, emails, MAC, IPv4 and IPv6 addresses (not times or versions; `127.0.0.1` stays), Wi-Fi names, `.local`/
  `.lan`/`.ts.net` host names, user names in paths (`C:\Users\<name>`, `/Users/<name>`, `/home/<name>`), the PC and
  account name, the user's name and every speaker and remembered voice, the titles of tasks, steps, reminders,
  alarms, parked thoughts, meetings, notes, folders, tags, chats and synced events, any run of six words taken from
  transcripts, summaries, notes and other text the user wrote, and quoted strings that are not code identifiers.
  JSON values under keys that hold personal data (ssid, ip, mac, host, name, title, text, transcript, location, path…) are replaced by `<removed>`. What stays:
  times, levels, logger names, exception types, code file paths, line numbers, versions, counts.
- **Delivery: a prefilled GitHub issue plus the zip saved on the PC.** *Save and open a GitHub issue* saves
  `PIP-error-report-<time>.zip` to `<data>/reports/` and opens the repository's new-issue page with the (scrubbed)
  note and summary in the text; the user drags the zip in and presses *Submit*. Nothing is sent by PIP itself: there
  is no upload endpoint to run, secure or keep, the user sees the public page before anything is public, and the
  issue is where a fix gets discussed anyway. Rejected: an upload server (cost, keys in the app, a place where
  reports pile up), email (needs a mail account or a mail client, attachments get lost), Sentry-style automatic
  crash upload (sends before the user sees it).
- **Crash reporting, opt-in:** *Keep a list of problems for me to review and send* (off by default) notes each
  error PIP reports (`errors.report()` -> `Problems`, the last 200, time + category + title, scrubbed when a report is built) in
  `<data>/reports/problems.json`. It is shown on the card and included in the next report the user chooses to send;
  it is never sent by itself.
- **Windows-only today:** the Inno installer path is built and tested; the update itself has not yet run end to end
  from one published release to the next (needs the first signed release). The Mac path (`.dmg` + script) is
  written and unit-tested as a command but has not run on a Mac. The Windows installer is not Authenticode-signed
  (SmartScreen may warn on a manual install; the updater does not depend on it, its trust is the Ed25519 manifest).
  Linux has no installer.
- **Verified:** `tests/unit/test_updates.py` (manifest good, foreign key, tampered fields, garbage signature, wrong
  fields, version order incl. pre-releases, the quiet gate, download -> install with a fake installer, no permission,
  corrupt download, file changed after download, tampered feed, http refused, after-update notice, platform installer
  commands, `sign_release.py` build + merge, no private key in the repository); `tests/unit/test_error_report.py` (a
  database, settings, logs and device report full of fictional names, task text, transcripts, keys, Wi-Fi name, IP,
  MAC, email and user paths come out clean while the technical detail stays; the API shows the report without saving
  it, saves only on request and makes no network request; the crash list only when turned on); `tools/e2e_updates.py`
  in the desktop E2E (the two choices, Check now against an unreachable feed, the report dialog showing its files and
  closing without saving).

## ADR-057 — The board catches up with the app (firmware 1.12.0)
- **Why:** the app gained priorities, reminder notes, synced calendars, meeting action items on the calendar, the
  "today as a lit key" calendar with a time-gone meter, the spoken day summary, Restart on the focus timer and voice
  notes, while PIP still showed the 1.11 picture. The full gap list, feature by feature, is `docs/device_sync.md`.
- **Principle:** the board is a focus surface, not a second app. It gets what helps the user act now (the next thing,
  time left, what matters) and leaves browsing and organising (board columns, folders, tags, block lengths,
  recurrence) to the app.
- **Wire (additive, no new frame type):** CALENDAR_SYNC `today[].imp`, kinds 3 (meeting item to decide) and 4
  (synced event) in `today`/`upcoming`, `today_done`/`today_total` over the whole day (older hosts: PIP counts its
  own task and reminder rows). UI_UPDATE `important`, `toast_detail` (a reminder's note, <= 60 chars, shown 10 s
  under the toast and spoken with the nudge). AUDIO_START activity 7 = NOTE, now an enum in both protocol files
  (`pip_audio_activity_t` / `Activity`) checked against each other.
- **Gestures (no new ones, two new meanings):** KEY 2x on the Paused screen = **Restart** (full time, the step waits
  on the start screen; offline it is a TIMER_DELTA at full time, which reconciles to the host's `timer_reset`).
  KEY 2x elsewhere still flips to the calendar. BOOT hold on the calendar page = **read my day** (the host starts or
  stops the day summary on PIP); there it never splits a step. Rejected: a new long-press or triple click (harder to
  learn, and gestures.c timing is shared with every other screen).
- **Screens:** the calendar page follows the app's focus-item layout in 1-bit: date on an inverted band with
  "done/total", a time readout and a 12-segment meter of the user's day gone (day start to end from ADR-051, else the
  whole day), the next item as a 16 px hero ("NEXT · in 28 min"), then the timeline. Important items carry a `!`
  (board row, calendar box, focus badge); events get a calendar-sheet mark, meeting items a diamond. The picker has a
  sixth row, Note (ADR-054). Bar hints were shortened to fit beside the status icons.
- **Verified:** `tests/unit/test_device_sync.py`, `tests/protocol` (enum parity), C `test_app` (parsing, Restart
  tethered + offline, read day, Note row + `voice_activity` NOTE) and `test_ui`, goldens for idle, focus, paused,
  calendar and picker; on the board via in-app OTA over USB (117 s, heap 33.7 KB, 0 dropped chunks; AGENTS.md §9).

## ADR-060 — PIP Companion on macOS (PIP.app)
- **Why:** the owner wants to run PIP on a Mac. The host service, speech and meetings were already portable; only
  the desktop shell (ADR-034), the data folder and the packaging were Windows-only.
- **Choice:** the same `service/desktop.py` and `tools/pip.spec` build a `PIP.app` (PyInstaller BUNDLE, ad-hoc
  signed, Apple silicon or Intel = the building Python) and a `.dmg` via `tools/build_mac.sh`; no separate code path.
  - Window: pywebview's Cocoa/WKWebView backend. Menu bar icon: pystray in `run_detached` mode on pywebview's main
    run loop (AppKit is main-thread only), menu updates handed to it with `AppHelper.callAfter`.
  - Closing the window hides it (as on Windows); a click on the Dock icon brings it back and Cmd+Q quits PIP fully
    (an `applicationShouldHandleReopen` / `applicationShouldTerminate` hook on pywebview's app delegate).
  - One PIP per user and port: a Unix socket in the user's temp folder replaces the Windows mutex + events, with
    the same "show your window" hand-over. Start at login: a LaunchAgent (`~/Library/LaunchAgents/com.pip.companion.plist`).
  - Data: `~/Library/Application Support/PIP` (PIP_DATA_DIR still overrides).
  - Speech: Whisper on the CPU (int8). CTranslate2's experimental MPS backend was measured on an M-series Mac:
    ~15 % faster than the CPU (66 s of speech in 5.5 s vs 6.4 s), not worth an experimental path. onnxruntime is the
    regular build (marker in `requirements-runtime.txt`); the NVIDIA GPU pack is refused on macOS.
  - Recording on the Mac: CoreAudio has no loopback in `soundcard`, so the other side of a call comes from a virtual
    device (e.g. BlackHole); since the production pass below PIP finds one itself and uses it as the PC-sound track.
  - Info.plist carries the microphone and local-network usage texts (macOS asks before the first recording and
    before PIP looks for the board on Wi-Fi) and `_pip._tcp` as a Bonjour service.
- **Not yet:** a Developer ID signature + notarization (a downloaded, unsigned .dmg needs right-click > Open the
  first time), the board linked over USB to a Mac, a universal (arm64 + x86_64) build.

### ADR-060, part 2 — production pass: the portability audit
Every Windows-only spot in the desktop app, and the macOS answer (same interface, the platform chosen at call time,
so `tests/unit/test_platform_mac.py` runs the Mac branches on Windows too):

| Windows-only part | macOS | Where |
|---|---|---|
| WebView2 window | pywebview Cocoa/WKWebView | `desktop.py` (part 1) |
| Tray icon | menu bar item (pystray `run_detached` on pywebview's run loop) | `desktop.py` (part 1) |
| Named mutex + events (one PIP, "show your window") | Unix socket in `$TMPDIR`; claiming is now serialized by an `flock` so two starts at the same moment can't both bind | `desktop.PosixInstance` |
| Start with Windows (Startup shortcut) | LaunchAgent `com.pip.companion`; the packaged app is started with `open -g -a PIP.app` (Launch Services, one PIP, Dock icon); refused while the app runs translocated or from the mounted `.dmg` (that path is gone after the next login) | `desktop.mac_login_arguments` |
| Windows Credential Manager | macOS Keychain via `keyring` (same service `pip-companion`, backend `keyring.backends.macOS` bundled). Keychain items are tied to the app's signature: an ad-hoc build asks "allow access" after every rebuild, a Developer ID build doesn't | `config.py` (unchanged) |
| `%LOCALAPPDATA%\PIP` | `~/Library/Application Support/PIP` | `paths.py` (part 1) |
| WASAPI loopback (PC sound) | a virtual loopback input (BlackHole, Loopback, Soundflower, Background Music) found by name and used as the PC-sound track; without one, microphones only. ScreenCaptureKit system audio (macOS 13+) was weighed and left for later: it needs the Screen Recording permission and pyobjc's ScreenCaptureKit bindings, and can't be tested here | `capture/pc.py` `mac_loopback()` |
| COM port by VID/PID | unchanged code: pyserial lists the call-out ports `/dev/cu.usbmodem*` with their VID/PID, so `find_board_port()` and `flash_board.py` (rule 1) work as they are | `transport/usb_serial.py` (unchanged, test only) |
| CUDA speech (faster-whisper CUDA, Parakeet on onnxruntime-gpu, GPU pack) | Whisper CPU int8 (MPS measured only ~15 % faster, part 1); Parakeet on the CPU (onnxruntime's CoreML provider not used: unmeasured, and dynamic shapes often fall back to the CPU anyway); GPU pack refused, its Settings card hidden | `stt.py`, `routes_settings.py` |
| `nvidia-smi` for the local-AI model advice | Apple silicon: the chip name (`sysctl`) and the Metal share of unified memory (~2/3 of RAM, 3/4 from 36 GB) as "VRAM"; RAM is never counted twice | `meetings/models.py` `hardware()`, `fit()` |
| Ollama env (`OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`) | the same values; Ollama.app reads them from launchd: `launchctl setenv …` then restart Ollama (USER_MANUAL) | docs |
| Lowest thread priority for speech | QoS class "utility" (`pthread_set_qos_class_self_np`), the old class restored after | `speech/light.py` |
| Piper / Kokoro | portable (onnxruntime CPU); Piper on a Mac is not yet verified | — |
| Windows certificate store for downloads | `truststore` uses the macOS Keychain (Security framework) | `webclient.py` (docstring) |
| Explorer (`os.startfile`, `explorer /select`) | Finder (`open`, `open -R`) | `service/reveal.py`, `routes_meetings.open_folder` |
| Inno Setup installer | `PIP.app` in a `.dmg` named `PIP-<version>.dmg` (the updater's manifest name, ADR-056; Intel builds get an `-x86_64` suffix and are not release assets). With `PIP_SIGN_IDENTITY`: every Mach-O file, then the app, signed inside-out with the hardened runtime and `tools/macos/entitlements.plist` (microphone, unsigned executable memory for cffi/ctypes callbacks, library validation off for wheel dylibs; no sandbox: PIP opens a serial port and serves a local API); then the `.dmg` is signed, notarized with `notarytool` (keychain profile or App Store Connect API key) and stapled. `--release` refuses to finish without all of that | `tools/build_mac.sh` |
| — | CI: `.github/workflows/build.yml`, **manual trigger only** (the owner decides about push/PR): tests, ruff, UI, guardrails on `windows-latest` + `macos-15` (arm64); optional packaging jobs sign only when repository secrets exist | CI |

**Only a real Mac can verify** (nothing below has been run; the build ran unsigned on Apple silicon in part 1):
`build_mac.sh` with a Developer ID (codesign inside-out under the hardened runtime, then the smoke test passing
under it), notarization + stapling + Gatekeeper on a downloaded `.dmg`, the microphone permission prompt (and a
recording with the hardened runtime), the local-network prompt and the board found over Wi-Fi (mDNS `_pip._tcp`),
the board over USB (`/dev/cu.usbmodem*`; that opening the port does not reset it, as `open_serial()` ensures on
Windows), a BlackHole recording of a real call, the login item after a real logout/login, Keychain access after an
update, the QoS change on speech, Piper and Kokoro voices, and Whisper/Parakeet/Ollama speed on Apple silicon.

## ADR-061 — Focus looks forward; Notes keep your place (firmware 1.14.0)

**Context.** A step ran out of time with work left, and the only way back was *Not done yet* (the full time again).
After a step, the Focus card and PIP's screen led with the step just finished ("Done: ...") while the step that
comes next was a small grey line. On Notes, the sidebar scrolled away with a long page, a new page landed outside
the folder being worked in, the last page was not open on return, page and folder colours did not show in the
sidebar, many tags crowded the toolbar, and selected text was hard to see in either theme.

**Decision.**
- `POST /timer/add?minutes=5` (`add_time`): the step on the timer gets 5 more minutes, running or paused as it
  was, and its length grows by the same. On Step done (time ran out, or Complete came too soon) the step just
  ticked off (`done_step_id`) comes back with the 5 minutes, running; the step that was lined up waits again.
  Focus shows **+5 min** next to Complete step, and **5 min more** on Step done.
- Step done looks forward (the focus-item rules of BRAND.md): the finished step is one quiet struck-through line
  with a tick; the step **Up next** is the hero, in an ink frame with the lit key, its number in mono and its
  length, and the clock already shows its time. PIP (firmware 1.14.0) draws the same: a "Done" line, then a framed
  module with a black UP NEXT band, the next title in 20 px bold and its minutes. The Rescue preview card on Focus is
  gone (Cut in half keeps its own dialog).
- Notes: folders take a colour (`note_folders.color`, migration 021; red, green, blue, rose, sun, ink via
  `PATCH /folders/{id}`), shown on the folder icon; a page's colour (page options) tints its icon in the sidebar;
  the sidebar is sticky with its own scroll; the last page opened (localStorage, else Recently viewed, else a
  favourite) opens on arrival; picking a folder opens its newest page; New page goes into the picked folder, else
  the open page's folder; tags have their own row, three shown, the rest behind "+N more"; `::selection` uses a
  clear blue token (`--color-selection`) in both themes.
- A **Tutorial** folder (`notes/tutorial.py`): "Start here" (a favourite, linking every page) and one page per tab
  (purpose, what you can do, what the buttons do), written once at startup and remembered in `app_flags`
  (`tutorial_v1`), so deleting it is final. `pip_tutorial=False` (tests, the E2E stack) skips it.

**Consequences.** Firmware 1.14.0 is built, not yet on the board. The tutorial text must follow the UI when
buttons are renamed.

## ADR-062 — Meeting summaries start only when the user asks

**Context.** After every transcription (and after a trim) the host started a summary by itself, on this PC or with
Kimi, as the Settings choice "After each transcription" said. The user wants to decide when a meeting is summarised:
an automatic run keeps the GPU busy right after a recording and can spend the AI budget on meetings nobody needs a note for.

**Decision.** A finished transcription only marks the meeting READY. The summary starts when the user presses
**Generate note** on the meeting (`POST /meetings/{id}/summarize`, local or Kimi) or uploads one from another AI.
The Settings choice and the `meeting_summary` pref are gone (`summary_mode` left `/settings/meetings` and the worker
status). A summary the user asked for that a restart interrupted is still resumed at startup.

## ADR-063 — Acronyms are restored exactly, never as near-misses; re-detection keeps what was heard

**Context.** Clean-up restores the spelling of the user's vocabulary and also fixes one-letter near-misses of
single words, so a mis-heard name ("Tovo") becomes the real one ("Tova"). That rule also applied to acronyms: an
ordinary word one letter away from one ("call" or "case" from an acronym, "aim" from "AIM") was
rewritten in every meeting line, and the summaries read the wrong word. Separately, re-running speaker detection
rewrote every line without its `raw_text`, so what the speech model heard was lost for that meeting.

**Decision.** Near-miss fixes are for names only. An acronym (two or more capitals, no small letters) is restored
only when the same letters were heard (`speech/cleanup.py`). `MeetingRepo.segments(with_embeddings=True)` - the
read that re-detection rewrites the transcript from - includes `raw_text`, so re-detection keeps it.
Phrase boosting was suspected first and ruled out: on the affected audio, decoding with and without its acronym
spellings gave the same words.

## ADR-064 — Ask AI finds meanings and links, and meetings keep a change log

**Context.** Ask AI (ADR-053) routed questions by exact words (SQLite FTS5). A question in other words than the talk
("spend" for "budget"), or in shorthand ("PO" for "purchase order"), found nothing, and
with nothing matched it answered "not found" without asking the model. Meetings were scored one by one, although the
vault and the graph already link them through people, topics and recurring series. The small
details that matter later (a moved date, a changed amount, a clause added to a document) were lost among the
decisions, and a decision from
three weeks ago read the same as the one that replaced it last week.

**Decision.**
- **Alias groups** (`meetings/aliases.py`): the user's own (prefs `search_aliases`, "PO = purchase order"; ADR-077
  removed the built-in groups). A question naming any form
  searches for all of them (`("purchase order" OR "po")`); passages sent to the embedding model get the full name
  next to the short one. Forms that are everyday words ("AS", "OR") are read in a question only in capitals and
  never searched for alone.
- **Never a dead end:** a question no word of which matches reads the 5 newest summarised meetings' notes, with a
  note telling the model so; it still answers "not in the material" when it isn't.
- **Search by meaning** (`meetings/vectors.py`, migration 022): passages of a few speaker turns plus each meeting's
  notes get vectors from `nomic-embed-text` in Ollama on this PC (prefs `embed_model`, `search_vectors`, default
  on once the model is downloaded). The question's nearest passages are a second ranking, fused with FTS5's by
  Reciprocal Rank Fusion (k = 60) for meetings and for passages. Embedding runs in the meetings worker after every
  transcription and summary, in batches that stop for anything more urgent; without Ollama or the model, FTS5 works
  alone. **Not sqlite-vec:** a native extension per platform for PIP.exe and the Mac app; float32 BLOBs and one
  numpy product are exact and take milliseconds at this size. The 0.45 cosine floor is not tuned on real meetings.
- **Links** (`meetings/links.py`): series (titles equal but for dates and numbers, two or more meetings), subjects
  (topics joined as the graph joins them, ADR-037), neighbours one link away (same series 3, shared subject 1) and
  replaced items (an older decision or change restated by a newer meeting on the same subject or series, by word
  overlap). Ask AI adds up to 2 neighbours after the meetings that matched (notes only), marks replaced items
  "(replaced later: ...)" and is told the newest meeting is the current state. `POST /meetings/ask` and the MCP tool
  take `topic`, `person` or `series` to read only those meetings; the graph's topic and person panels open such a
  conversation ("Ask about these meetings").
- **Series context:** a summary of a series meeting gets the previous one's outcome, decisions, changes and open
  action items as background; the prompts still take items from this transcript only and the check drops copies.
- **Change log:** the careful scan and the notes of each part of a long meeting list `changes` {area: schedule |
  scope | money | document | process | data | other, change, said_at}; the check keeps only those the transcript shows
  as agreed or made. Shown in the app, the Obsidian note, search and Ask AI. Fast one-pass summaries and Kimi
  summaries have none.
- **Vault hubs:** `Topics/<topic>.md` and `Series/<name> (series).md`, newest state first: current decisions and
  changes, then replaced ones struck through (`#superseded`, pointing at the newer meeting), open action items, the
  meetings. Meeting notes gain `series`, `projects` (the user's vocabulary terms the meeting mentions), `status` and
  `changes` in their frontmatter, and topic links use the joined subject name so they all reach one hub.

**Consequences.** Questions in other words, shorthand or with no matching word now get material. Replaced-item
detection is a heuristic: hubs say so, and the newest meeting is always available to the model. People hubs are
not written (a person's name too often is the user's own note). Hubs for topics that disappear are left in place.
Not yet checked on real meetings: the cosine floor, how often word overlap marks a replacement wrongly, and how
often the small model reports changes that were only discussed (the check pass is the guard).

## ADR-065 — PIP relay: PIP and the PC meet at a server the user hosts
- **Why:** the user now runs an always-on home server and wants PIP on a phone hotspot to reach the PC app through
  it instead of Tailscale Funnel. ADR-035 option (3), "a relay server the user hosts", is now available.
- **Options weighed (user chose 2):** (1) the server forwards TCP to the PC's listener (no code, but the PC must be
  at home); (2) a rendezvous relay both sides dial out to (the PC can be anywhere, needs no open port).
- **How:** `tools/pip_relay.py` (stdlib asyncio, one port). First bytes tell the sides apart: PIP's frame sync
  `AA 55` vs the PC's `PIPRELAY1`. The PC proves a separate *relay key* (nonce + HMAC-SHA256, label
  `PIP-RELAY-PC`), gets `0x02` and stays parked (relay pings `0x00` every 20 s; the PC redials after 60 s of
  silence). PIP's dial takes the newest parked connection: the relay sends `0x01` + PIP's first bytes, then copies
  bytes both ways. The PC (`AwayListener` relay mode, `_relay_cycle`) hands that socket to the unchanged ADR-035
  handshake and parks a new connection at once. Relay hosts are tried in order (home address first, then the public
  name, so it works without NAT loopback and with the PC away). No firmware change: PIP dials the relay as it would
  the PC, `tls` forced off in relay mode.
- **Security:** the away-link token proof and AES-GCM records run end to end, so the relay sees neither content nor
  keys and cannot pose as either side. The relay key only keeps strangers from parking fake "PC" connections that
  would swallow PIP's dial (a denial of service, not a disclosure). Wrong keys from one address 5 times in 10 min are
  ignored; at most 16 half-open connections, 4 parked, 4 sessions; idle sessions close after 180 s. The key lives in
  the OS keyring (`PIP_RELAY_KEY`) and is scrubbed from error reports along with the relay hosts.
- **Settings:** prefs `away_mode` (`listen`|`relay`), `away_relay_hosts`, `away_relay_port`; `PUT /device/away`
  takes `mode`, `relay_hosts`, `relay_port`, `relay_key` (omitted = keep, "" = delete) and never returns the key.
- **Verified:** unit tests (join, re-park + PIP redial moves the transport in place, wrong relay key, wrong link
  token end to end, host order, strangers, ban, API), and this PC through a real relay on a home server over the
  LAN (sealed frames both ways in ~1 s, parked again after). **Not verified:** PIP itself through the relay from a
  real phone hotspot (needs the router's port forward), the PC parked from outside the home network.

## ADR-066 — Ask AI: "the last meeting", titles, dates and speakers are settled before the search
- **Why:** a question like *"what was Sam mentioning about vermnot in the last meeting"* was answered "not
  mentioned" although the newest meeting held it. Four retrieval faults, no model fault: (1) the misspelled place
  matched nothing (FTS5 has no fuzzy matching); (2) "last meeting" was not a date phrase, so "last" became a search
  word and nothing pinned the newest meeting; (3) the name "Sam" was searched as text, so it found meetings whose
  *title* held the name, not Sam's own lines; (4) a long turn was cut after its first 700 characters, so a matching
  sentence later in a monologue never reached the prompt. The user also asked to name a meeting by title or date.
- **How (`meetings/ask.py`, no model call, deterministic):**
  - *Recency:* "last / latest / most recent / previous [N] [words] meeting(s) / call / 1:1 / sync / check-in ..."
    (`RECENT`, `focus_asked`) pins the N newest meetings with a transcript or notes (`pick_recent`): those a named
    speaker spoke in when there are any, those whose title holds the words between ("the last Orbit meeting") or
    after "about/on/for" when a title does. "last week/month/year" stays a date range. A follow-up keeps the pin.
  - *Titles:* every word of a title (2 or more, stop words aside, small endings forgiven) in the question limits the
    search to the meetings with that title (`titles_asked`; the most specific title wins, a series all matches;
    "the last ..." then picks its newest). A title beats a date that disagrees with it.
  - *Dates:* written dates join the date words (`written_date`): "2026-12-10", "12/10" (month first), "dec 10th",
    "December 10, 2026", "10th of december". Month names match whole or short ("maybe 2" is no date).
  - *Speakers:* a first name of a speaker in reach (`people_asked`; not "Speaker 2", stop words, months or weekdays;
    a first name that is also a word of the named title/qualifier counts only with the whole name) is cut from the
    search words; meetings they spoke in score x1.5, their matching turns x2, and their longest turns join as weak
    hits when the meeting is pinned or has few hits.
  - *Spelling:* a question word of 5+ letters that the index does not hold (checked through FTS5 itself) becomes the
    nearest indexed word: same first letter, optimal-string-alignment distance <= 1 (<= 2 from 8 letters), ties to
    the word more rows hold. The vocabulary is an `fts5vocab` table (migration 023).
  - The words of the recency phrase, the named title and the date are cut from the search words (they chose the
    meeting already; left in, the every-word query fails).
  - *Long turns* are cut around the first question word they hold (`_cut`), not from their start.
  - The prompt says what was settled ("The question is about the most recent meeting with Sam: "..." recorded
    ..."; lines spoken by the named person answer it) after the material, before the question, so the material
    stays a stable prefix for Ollama's KV cache. Kimi gets the same lines after its material.
  - One meeting read: a bare "[00:45]" citation (small models drop the title) becomes that meeting's source button.
- **Verified:** unit tests (pin + speaker + misspelling + long turn, follow-up keeps the pin, N newest, title
  qualifier, title series, written dates, spelling limits, the cut), the full suite, and the original question on a
  copy of the user's database with the real `gemma4:e4b`: the right meeting, the right passage, a correct cited
  answer. **Limits:** a word misspelled in its first letter is not corrected; first names that are also common words
  (Will, Mark) may be read as a speaker when such a speaker exists; "12/10" is read month first.

## ADR-067 — @mentions in Ask: people and meetings picked from a list
- **Why:** guessing which person or meeting a question means (ADR-066) can still miss; the user wants to name them
  exactly by typing "@" and picking from a list that narrows as they type.
- **How:** the mention is plain text in the question - `@Sam Lee` (a speaker), `@Orbit Weekly Sync (2026-11-24)` (one
  meeting: title + recorded date), `@Orbit Weekly Sync` (every meeting with that title, a series). Plain text means
  no new request field: it works in follow-ups (the earlier question's mentions are re-read), saved chats under
  Recent, Kimi, connected apps and MCP alike. `ask.mentions_in` matches "@" + a known speaker name or title (case
  aside, longest first, then an optional " (date)") and nothing else: an e-mail address or a half-typed name stays
  text. Mentions decide: a meeting mention limits the search to those meetings (as a named title does), a person
  mention makes them the speaker whose lines rank first and limits the search to meetings they spoke in (unless a
  meeting, title or "last meeting" also names one). Mentions are cut from the search words and the date in a
  meeting mention is not read as a date range. A follow-up without its own mention keeps the previous question's.
- **List:** `GET /meetings/mentions` (scope `meetings:read`): people (speakers but not "Speaker N" placeholders, most
  meetings first), meetings (newest first, with `label` = the text to insert), series (titles shared by 2+
  meetings); archived meetings are left out. The app (`components/MentionMenu.tsx`, `lib/mentions.ts`) opens it after
  an "@" at a word start in the Ask conversation box and the Meetings page's search box: every typed word must start a
  word of the item (or be inside it, from 3 letters), names starting with the query first, up to 4 people, 3 series
  and 6 meetings; arrows move, Enter/Tab pick (Enter no longer sends while the list is open), Esc closes for that
  "@". The list is fetched at most every 30 s.
- **Verified:** unit tests (dated meeting, series, two-word names, follow-up, e-mail addresses, the list over HTTP)
  and the app against a test host with fictional meetings (open, narrow, keyboard pick, both boxes).

## ADR-068 — Notes make real items; events made in the app; one "New" bar; panels
- **Why:** the user wants to write tasks, subtasks, reminders and events straight into a note, add tables and images,
  pick headings from a toolbar, make calendar events in PIP (not only on the phone), resize the calendar, and make
  new items the same way on every page. A phone event also showed at the wrong time.
- **Notes:** new blocks `table`, `image`, and item blocks `task`, `subtask`, `reminder`, `event`. Markdown stays the
  source of truth: an item is a list line with a hidden link, `- [ ] Call the bank <!--pip:task/<id>-->`, a subtask
  `<!--pip:step/<id>-->` (a step of the task above it), an event `- Team lunch <!--pip:event/<id>-->`; a line
  without an id is not made yet (Enter or leaving the line makes it). `notes/items.py` makes and reads them
  (`POST /notes/{id}/items`, `GET /notes/items?refs=`, `PATCH /notes/items/{kind}/{id}`); the page shows the live
  day, time, done state and step count, and an item deleted elsewhere offers "Keep as a line". A plain to-do stays
  `todo` (only on this page). Images: `POST /notes/images` (raw body, PNG/JPEG/GIF/WebP by magic bytes, 15 MB),
  served from `<data>/note_images`; paste, drop or the toolbar. Tables: pipe tables, up to 60 x 12.
- **Toolbar:** `components/notes/Toolbar.tsx` floats at the bottom of the page: Task, Event, Reminder, Page inside,
  Heading (H1-H3), Bullet list, Table, Quote, Image, and ⋯ = every block, links, mentions and the page's actions.
- **Events made in PIP:** table `local_events` (migration 024), `calendar/events.py`, `/events` CRUD (scope
  `tasks`). They join synced events in every day list (kind 4, `external: false`), move and resize on the calendar,
  are edited in the side panel, and go to the phone with the calendar export.
- **Phone times:** the ICS reader ignored `TZID` and read the local time as UTC; now `Z` = UTC, `TZID` = that zone,
  floating = the user's zone (`ics._when`). Rows correct themselves on the next sync.
- **Layout:** Notes = a list panel + the page panel; Meetings = a list panel + the meeting panel, each scrolling on
  its own; thin rounded scrollbars (`.scroll-soft` shows the thumb only on hover). Calendar: a view menu (Day,
  Days 2-6, Week, Weeks 2-6, Month), Week N in the subtitle, hour zoom (buttons or Ctrl + wheel, kept), a resizable
  or hidden side panel, filters in a menu; drag the hour labels to stretch the hours and the bar under the grid to
  change its height (both kept). The side panel opens only when asked (the bar, an item clicked, the day-list
  button). One `CreateBar` (Event, Task, Reminder, Alarm) at the bottom of Calendar and Reminders opens the new
  item in the right panel (`/calendar?new=event` from Reminders). Tasks has no bar: "New task" is a panel across the
  top that opens into the whole form, and the right panel shows only an open task. Notes: Record is a split button
  whose arrow offers Upload audio. Text: one page title (34 px), one title for the thing open in a panel
  (`.doc-title`, 28 px), section headings 18 px, body 15 px, small text 13 px.
  Pills naming a task, reminder or meeting link to it.

## ADR-069 — Desktop redesign v3: rail, one top bar, compact rows, one of each component (replaces ADR-052)
- **Why:** the owner gave a v3 redesign brief (rail + top bar, compact density, one focal point per view, one
  component of each kind, hard limits) and asked for an audit first (`docs/design_audit.md`, 15 Dec 2026), then to
  build it with the default for every open decision.
- **Choice:** a 48 px icon rail (Ctrl+B widens it to 200 px with labels and a folded "Pinned and recent" list) and
  one 40 px top bar per view: title + muted meta, tabs, ghost actions and the view's **one** primary button
  (`TopBar`, portaled into the shell). Panels 12 px corners and padding, 32 px `ListRow`s, uppercase panel titles
  only (`PanelHeader`). Ask PIP became a 380 px side panel that pushes the view, collapsed by default everywhere;
  notices and toasts moved to the bottom right. Selected is always `accent-soft` + a 2 px indicator; today is a red
  numeral with an underline and the now-line, never a filled block. A red-to-orange gradient marks only G1 the
  primary button, G2 a running timer, G3 a recording, G4 a moving meter, G5 the lit next row. Single deletes (task,
  reminder, alarm, note page) happen at once with an Undo toast (6.5 s, Ctrl+Z; `deleteWithUndo`), no dialog; the
  folder delete keeps its confirm. Every native select, date/time input, checkbox and visible audio player was
  replaced by the app's own controls; times and dates come from `lib/format.ts` and follow the Windows clock.
  Keyboard: Ctrl+K, Ctrl+N, Ctrl+Z, Delete/Backspace on a focused row (never while typing), Ctrl+\\ and `/` Ask PIP,
  Ctrl+B, Ctrl+1–9, Ctrl+Tab, j/k between rows, Esc.
- **Decisions (owner: "use the default for every decision"):** D1 the rail; D2 measured gradient stops (white text
  ≥ 4.9:1, so the light action gradient stops at `#d6300e`); D3 uppercase panel titles only; D4 no new native
  dependency; D5 compact density only (no comfortable mode); D6 Backspace/Delete, never while typing; D7 Ask PIP
  collapsed everywhere; D8 kind pills removed from rows (the checkbox shape and colour say the kind); D9 the hero
  readouts of ADR-052's focus treatment removed (the next row is lit instead); D10 the Windows regional clock.
- **Changed with it:** the Calendar's floating New bar became a split button in the top bar; hours are 44 px with no
  zoom; overlapping blocks share lanes per overlap cluster. The Notes format bar is docked under the page's bar.
  Brain Dump's plan panel appears only while planning or with a plan. Meeting transcripts are one line per line.
- **Not changed:** data, the host API, the 1-bit device UI, the device mirror, meeting speaker colours.

## ADR-070 — Ask AI: a meeting named once stays the chat's subject; detailed answers
- **Why:** in a chat that began "…in the Orbit monthly review, the last meeting we had", the third question ("what
  were the comments about pricing in detail") searched every meeting and answered from an older handover that talked
  about pricing more. A meeting carried over only when a question held a follow-up word ("it", "that", "there"…) and only
  from the question just before; the second question had stayed by luck ("were *there* any"). Answers were also
  held to "at most 6 sentences" from ~900-character passages, too thin to explain a discussion.
- **Choice:** `chat_scope()` walks the chat back to the newest question that named meetings (a title, "the last
  meeting", an @mention) and keeps them whatever words the new question uses, until a question names another meeting
  or dates, or widens ("across all meetings", "in other calls", "anywhere": `WIDEN`), which also ends the carry for
  later questions. The model is told "This conversation is about …", the answer carries `scope` and the app shows
  "Still in <meeting> from earlier in this chat - ask about all meetings to search them all". "there" left the
  follow-up words. The saved chat sends its last 12 turns so the named meeting is found (the prompt still holds 4).
  Detail words ("in detail", "explain", "tell me more", "walk me through": `DETAIL`) switch to `ASK_PROMPT_DETAIL`
  (the discussion in order: who raised it and why, replies, numbers and reasons, what was decided or left open, each
  point cited), passages of ~2000 characters / 6 turns a side, and 1600 answer tokens (the material's room shrinks
  by the same amount, `prompt_budget(num_ctx, answer_tokens)`; `num_ctx` stays 8192 so Ollama does not reload). Every
  answer now says who said what (4-8 sentences by default). Kimi gets the same scope and instructions.
- **Not changed:** retrieval inside the scoped meeting, the 8k context, citations.

## ADR-071 — Desktop polish: bigger type, kind colours, lit keys, meeting source pills (amends ADR-069)
- **Why:** after v3 the owner found the app clean but unappealing: text and icons too small, colour unused, the
  counts and kind pills gone from Today, the date strip squeezed with a dot that said nothing about how full a day
  is, hover actions that covered the time on Upcoming, nothing to look at on Upcoming until a row was hovered, the
  Upcoming spans hard to tell apart, a running focus card too small to read, a plain recording notice, no time
  picker on meeting action items, and the calendar hour height no longer adjustable. Items from a meeting did not
  say so everywhere, and where they did the pill could not be clicked.
- **Choice:** one step up in type (rows 15 px, view title 21 px bold), icons 16-20 px, 44 px rows, a 52 px top bar
  and 64 px rail; Apple-like neutrals with a hairline + soft panel shadow and graded dark surfaces (own colours,
  Figtree kept: no other company's fonts or chrome). One strong mark colour per kind (`--color-kind-*`) used for
  dots, pill icons and the date-strip load columns. Kind pills come back on Today, Upcoming and the Calendar day list
  (reverses D8). **The lit key** (BRAND.md §3.4): a hovered or opened item shows grey icon keys and one orange key
  for the action that matters (Focus on a task), like the one coloured key on a hardware panel; hover keys take
  their own room beside the time. Today gets count tiles, a date strip with a stacked per-kind column under each
  date, a large Now focusing card with Open Focus as its lit key, and delete with Undo on every row. Upcoming gets a
  Next up card and one panel per span with its own colour band, icon and title. Every time field opens a 15-minute
  list. The calendar hour height is a drag on the hour labels or Ctrl + wheel again (default 56 px, remembered).
  The recording notice is a dark capsule with a level meter and a large clock.
- **Standing rule (owner):** every item that came from a meeting shows a pill naming the meeting, on every tab, and
  the pill always opens the meeting. The host lists the links in `GET /api/v1/meetings/sources` (item id ->
  meeting id, title, kind; from the action items' `ref_id` and tasks stored with source `meeting`; scope
  `meetings:read`); `MeetingPill` reads it through one shared store (`lib/meetingSources.ts`).
- **Not changed:** data, the gradients G1-G5, one primary per view, undo instead of confirm, the device UI.
- **Amended (owner, same day):** lists show no kind pills or kind words: each row's kind is its coloured icon at the
  start of the row (`KindIcon`), the tick box sits in its own column at the end, in the kind colour; important is a red flag. Today's date in the
  strip is red without an underline. The focus card says "In focus" for a one-step task and shows the task name only
  when it differs from the step (a reminder put in focus became a one-step task with the same name, so it read
  twice). Upcoming's Later panel folds by month this year and by year after. A menu's destructive choice (Delete
  page) is the filled red key.

## ADR-072 — Plan replaces Review: give every waiting item a day
- **Why:** items pile up under Overdue and Parked and in meetings' action items, and nothing helped put them on a
  day. Review's parts did not serve planning: *What you got done* repeated Today, the shutdown form (*Close the
  loop*) and *Up to three intentions* were filled in and never used, and *days with progress* said nothing useful.
  The owner kept only the look-back chart, as a measure of how fast items are cleared.
- **Choice:** the tab is **Plan** (`/plan`; `/review` redirects). Three parts:
  - **Pace:** what came in against what got done per day for 14 days (paired bars), with *came in this week*,
    *finished this week*, *waiting for a day* and *oldest waiting*. Finished dates are recorded from now on
    (migration 025: `tasks.completed_at`, `reminders.done_at`; finished tasks are back-filled from `updated_at`).
  - **Needs a day:** overdue tasks and reminders, parked notes, and action items from meetings in the chosen range
    (this week, 2 weeks, all), whether they are the owner's or someone else's, undecided or already accepted. Each
    row shows its kind icon, where it came from (the meeting pill, or Brain dump / Voice / Typed), when it was
    made and how long it has waited, and its state (to decide, planned, not for me). Filters: Overdue / Parked /
    From meetings. Toggles: accepted items (off by default), other people's items, declined and done. Sort by
    oldest first or by priority (important, then overdue, then meeting items to decide). Keys: **Tomorrow** (the
    lit key), a day menu with the rest of this week plus **Next week** (its Monday, to replan when that week
    comes), and *Not for me* / *Let go*.
  - **This week:** one lane for each day left this week plus Next week. Drag a row from the list, or move one lane
    item to another lane. Times of tasks and reminders can be changed in the lane.
- **Host:** `review/plan.py` + `GET /api/v1/plan/backlog?scope=`, `GET /api/v1/plan/burn?days=`,
  `POST /api/v1/plan/schedule {key, date, time?}`. Keys are `task:<id>`, `reminder:<id>`, `parked:<id>` and
  `action:<meeting>:<index>`. A parked note becomes a task on that day; a meeting item becomes a task the way
  Convert does. These routes are not open to connected apps' keys.
- **Removed:** the Review tabs (shut down today, weekly review, progress). The `/api/v1/review/*` routes stay
  (Focus uses the 2-minute starter).


## ADR-073 — Remembered voices split speakers the eigengap merged (amends ADR-038)

- **Problem:** in a town-hall style meeting (one person ~80 % of the talk, four others asking a question or two,
  12–47 s each) NME-SC found 3 speakers for 6 people. The quiet people's lines are too few to form their own
  block in the pruned neighbour graph, so four of them became one "speaker", which then took the name of the
  remembered voice nearest its average. Their voiceprints were fine: every line was 0.10–0.45 (cosine) from its
  own person's remembered voice and 0.54+ from anyone else's.
- **Decision:** after clustering (neural voiceprints, no forced count), each line is matched to the remembered
  voices: it is a voice's when it is within 0.45 of it and at least 0.15 closer than to any other remembered voice
  (`NEURAL_LINE_VOICE`, `NEURAL_LINE_MARGIN`). A voice with at least 2 such lines and 4 s across the whole meeting
  (`KNOWN_MIN_*`; counted across groups, since two lines of one person can land in two clusters) becomes a speaker
  of its own. What each group has left stays a speaker only if it has the usual minimum talk and is not one of
  those voices; otherwise its lines go to the nearest speaker (`_split_known_voices` in `diarize.py`).
- **Checked:** the meeting above now has all 6 people right. On the other 32 meetings in the database the speaker
  counts match what the user named; slivers of at most ~12 s move, and two meetings gain a person someone refers to by name
 . A forced count (Detect again with a number) ignores remembered voices.
- **Limits:** only helps people who have a remembered voice; a quiet newcomer still merges until named once.

## ADR-074 — Action items that aren't can be deleted
- **Why:** a summary sometimes lists things nobody has to do. *Not for me* only marks them, so they stayed in the
  meeting, its exports, the Obsidian note and the questions about meetings.
- **Choice:** a bin on each row of the summary's table and of *Plan these*, with Undo instead of a dialog
  (`DELETE /meetings/{id}/actions/{i}?task=`). The item leaves `action_items`; its words stay in the summary's
  `deleted_actions`, and a new summary leaves out items with the same or nearly the same words (`was_deleted`, 75 %
  of the words shared; strict, because a real item silently missing is worse than a deleted one coming back).
- **Places move:** items are addressed by index, so a delete names the item's words and the day summary finds its
  item again by its words before it applies an answer.
- **Limits:** an item already made into a task, reminder or parked note has no bin: the made thing finds its meeting
  through the item. A heavily reworded item can return after *Generate again*.

## ADR-075 — Questions about meetings: read one meeting at a time, and measure the answers
- **Why:** answers of the local model left facts out, though the search had found them. Nothing measured that, so every
  change was judged on one or two questions.
- **Measuring:** `tools/eval_ask.py` runs a private question file (`data/eval/questions.json`, gitignored: questions about
  the owner's real meetings with a reference answer and the facts it must hold, written by reading the transcripts)
  against a frozen copy of the database. It tells apart the four places a fact can get lost: the meeting was not
  *read*, the passage was not *seen*, it was not *noted*, it was not *said*; plus statements known to be wrong. Tune on
  `dev`, check on the other sets; a set that led to a change no longer counts as unseen.
- **Finding:** a small model (`gemma4:e4b`) given 13k tokens from eight meetings overlooks facts that are in front of it.
  Thinking first, a longer prompt, `qwen3:8b` and "list the facts, then answer" in one call did not fix that.
- **Choice:** `ask.py` asks twice. `READ_PROMPT` reads **one meeting per call** and notes the facts that help, each with its
  time, and says whether this meeting answers the question. `FACTS_PROMPT` answers from those notes, the meetings that
  answer it first. The two closest meetings (or the named one) are read whole, in parts of 13k characters; the others
  by their closest passages. After five meetings it stops if one answers the question (not for a series or a
  "what was decided / asked" question). If the second step says "not covered" though a reader found the answer, it is asked once
  more with only those meetings. Questions asking for detail, and those where nothing matched, keep the single pass.
  Answers use temperature 0: the same question gets the same answer.
- **Search:** "1 on 1", "1:1" and "1on1" are one word, and "my 1 on 1s" reads all of them; a series reads up to ten
  meetings in date order; "what did I say" ranks the user's own lines; the meetings holding the three closest passages are always
  read; a title word only one meeting has counts more than one many share. Each passage in the vector index now starts
  with its meeting's title and date (`vectors.py` `FORMAT`; old vectors are redone by the worker): the right meeting
  came first for 72 % of the questions instead of 59 %. Adding topics too was worse (66 %).
- **Result** (56 questions; "right" = every expected fact is in the answer): 27 right before, 41 after; the facts said went
  from about 0.63 to 0.87. The 10 questions kept aside until the design was done: 6 before, 7-8 after in three runs.
- **Limits:** this is not the quality of the reference answers. About one answer in four still leaves something out. The
  list of known-wrong statements caught none, but reading the answers found a few plain mistakes it did not
  anticipate: a number from a different meeting, the right topic with another question's facts. Change the list when
  one turns up, and read the answers, not only the score.
- **Cost:** about 13 s per question on the 8 GB GPU instead of 2-3 s.
- **Not done:** fine-tuning. A few dozen examples would teach the model these questions, not how to read meetings.

## ADR-076 — Meetings in folders; questions stay inside the open one
- **Why:** work and personal meetings were one pile, and a question about one could be answered from the other.
- **Choice:** meetings join the folders notes, tasks and reminders already use (`meetings.folder_id`, migration 026). The
  Meetings page has a folder picker (all, one folder, or those in none; remembered on this PC) and a dialog that moves many
  at once; a meeting's own page and the folder's page show it too. A meeting recorded on the PC or imported while a
  folder is open goes into it; one made on PIP or a phone starts in no folder.
- **Ask stays inside:** with a folder open, the search, the passages, the "@" list, the graph and the links between meetings
  use only its meetings. Links are rebuilt from the folder's meetings alone, because "replaced later by ..." would
  otherwise quote another folder. The saved chat keeps its folder (`chats.folder_id`) and the host applies that one,
  whatever the page sends. A folder that was deleted is an error (404), never a search through everything.
- **API:** `folder` (id, name or `none`) on `/meetings/ask`, `/search`, `/mentions` and `/graph`; `PUT /meetings/folder`.
- **Limits:** a folder is a filter for the user, not a permission: a connected app's key can still read every meeting.
  Ask PIP (the general chat), the calendar and action-item lists are not split by folder.

## ADR-077 — Pipsphere for everyone: names, generic defaults, one-link calendars, a short setup, a licence
- **Why:** the app grew out of one person's desk and job. It was called PIP, PIP Companion and Pipsphere in different
  places, its summary prompts and search list knew one trade's jargon, the time zone was one city's, Google Calendar
  needed a Google Cloud project, and a new user met seven setup screens, some about a board most people don't have.
- **Names:** the app is **Pipsphere**; **PIP** is the robot and the optional board. Program, installer and shortcuts are
  renamed. What code and saved data depend on keeps its name, or an update would lose it: the data folder
  (`%LOCALAPPDATA%\PIP`), keyring service, installer AppId, macOS bundle id, mutex, manifest `app`, the vault's *PIP Meetings*.
- **Updating from 1.4:** its updater accepts only `PIP-Setup-<v>.exe` / `PIP-<v>.dmg`, so a release carries the same file under
  both names and its manifest points at the old one; 1.5 accepts both, so the copies can go once 1.4 is gone. The installer
  removes the old shortcuts, the app renames the *Start with Windows* one, and an upgrade also installs `PIP.exe`,
  because AI assistants set up earlier start `PIP.exe --mcp`.
- **Generic defaults:** the summary prompts look for *changes agreed* (schedule, scope, money, document, process, data,
  other). There is no built-in list of short forms any more; people add their own (`PO = purchase order`).
  **Cost:** a search for a short form no longer finds the full name until the user adds the pair.
- **Time zone:** the computer's own (`tzlocal`), unless `PIP_TIMEZONE` names another.
- **Calendars by link** (`calendar_sync/link.py`): Google's *secret address*, Outlook's published ICS or any iCal URL: copy, paste, done.
  Read only, every 10 minutes, the link in the credential store and never logged. `ics.py` `expand()` turns repeating events
  into dates (exceptions, cancelled dates and Windows time zone names included); iCloud uses it too. **Rejected:** shipping a Google client id (Google
  verifies apps asking for calendar scopes, and the secret would sit in a public repository). Two-way sync with the user's own
  client stays, as an advanced link.
- **Setup:** welcome + name, microphone, local AI, done. Calendar, phone and board are offered on the last screen, not
  asked. The board's settings appear once one was connected, or through *Have a PIP board?*.
- **English only** is said where it matters (setup, New recording, speech settings, phone page, README): the default models
  and the clean-up rules are English.
- **Licence** (changed by ADR-079 before 1.5.0 was released): PolyForm Noncommercial 1.0.0: free for any non-commercial use, schools and charities included; source-available, not
  "open source". **Open question:** the bundled Piper voice engine is GPL-3.0-or-later, which does not go together with a
  non-commercial condition on one distributed program. Making it a separate download would settle it (done: ADR-080).
## ADR-078 — Reports and ideas without a GitHub account
- **Why:** a report ended in a GitHub issue, which needs an account and is public. Most people who try the app have neither
  the account nor the wish, and the app had no way to suggest an idea at all.
- **Choice:** the same dialog also takes ideas, and can post what it showed to the developer's private Google Sheet through
  an Apps Script web app (`tools/feedback_sheet.gs`). GitHub stays as the second option.
- **Weighed:** a receiver on the home server behind Tailscale Funnel (built, then dropped: it needs that server up and puts a
  service at home on the internet); a Google Form (opens a browser, and file uploads need a Google account).
- **Same promise as before:** scrubbed on the PC, every file shown first, sent only on a click. An idea holds the user's words
  and the versions, no logs. An optional e-mail for a reply travels beside the files, never into the zip or GitHub.
- **The script** may touch that one spreadsheet only (`@OnlyCurrentDoc`) and only adds rows; nothing can be read through its
  address. 1 MB a report, 200 a day, 5000 kept. Every cell is stored as text, so a stranger's `=IMPORTXML(...)` never runs.
- **Cost:** the address is public, so junk can arrive and use up the day's limit (Google gives the script no sender address to
  limit by); Google stores the reports. Nothing in a report is an instruction.
- **Not yet:** a report from a real user's PC.
## ADR-079 — PolyForm Shield instead of Noncommercial
- **Why:** the app is meant for anyone, a lawyer or a teacher at work included, and "non-commercial" would shut most of that out. What
  the owner does not want is somebody else selling Pipsphere or a hosted copy of it.
- **Choice:** PolyForm Shield 1.0.0: any use, except a product that competes with Pipsphere. **Rejected:** AGPL (anyone may host
  and sell it), Noncommercial (above), closing the source (people should be able to check an app that records meetings).
- **Contributions:** authors keep their copyright and give the owner a licence broad enough for other terms later
  (CONTRIBUTING.md, a box in the pull request template).
- **Piper** (GPL-3.0-or-later) in the package conflicted with Shield too (ADR-077); since ADR-080 it is not in the package.
- **Earlier contribution:** the macOS work (pull request 7) was merged before these terms existed; the owner reports that its
  author has since consented (2026-12-21).
## ADR-080 — The voice is an optional download and its own program
- **Why:** Piper is GPL-3.0-or-later. Shipping it inside Pipsphere, imported into the same process, does not go together with the
  Shield licence (ADR-079). It is also 40 MB that most people never use: without a PIP board only the day summary and wake-up alarms are spoken.
- **Choice:** *Add a voice* downloads Piper 1.8.0 from PyPI and one voice from Hugging Face, both pinned with their SHA-256
  (`speech/voice_pack.py`), into `<data>/piper` and `<data>/voices`. Piper runs unmodified as a separate process, driven only by its own command line:
  text on stdin, WAV files out (`piper_engine.py`). No Pipsphere code imports it; a test checks that, and the
  package smoke test checks that no file of it is bundled.
- **Whose Python:** the wheel needs an interpreter and the packaged app is the only one on most PCs, so `Pipsphere.exe --piper`
  lends its own (`piper_launch.py`). It also gives onnxruntime two threads and the lowest priority, as before (ADR-050).
- **The voice:** `en_US-ljspeech-medium`, trained from scratch on public-domain recordings. The nicer-sounding *jenny* has its own
  terms. Voice files a user already has are kept and used.
- **Nobody meets an error:** setup, the PIP board wizard, Alarms, *Read your day* and Settings offer the download in place. Someone who
  updates from 1.4 with a voice or a spoken alarm sees the offer on Today; alarms made before are spoken once the voice is there.
- **Rejected:** the old MIT `rhasspy/piper` program (archived, and it includes GPL espeak-ng anyway); the voices of Windows and macOS
  (two more engines to keep up); Kokoro as the default (355 MB, slows the local AI, its phonemizer is GPL as well).
- **Cost:** the first sentence takes about 3 s, because a process starts and loads the voice; later ones about 0.1 s. It closes after 5 quiet minutes.
- **Not legal advice:** separate download + separate process is the usual reading of "separate programs", not a ruling.
- **Not yet:** the voice on a real Mac, and PIP's speaker with the packaged app.
## ADR-081 — Alarms ring on the computer when there is no board
- **Why:** an alarm only made a sound on PIP. Without a board, which is most people, it was a banner in a window that is usually closed.
- **Choice:** when no board is connected, `alarms/audio.py` plays the same sequence through the default speaker: chime, the spoken script if
  there is a voice, then chimes for a minute, a little louder each time. The window comes up so it can be dismissed.
- **During a recording on this computer:** one chime, no speech, no window: the PC's own sound is part of the recording and the screen may be shared.
- **An unanswered alarm** no longer blocks others: after 2 minutes a newer one replaces it, and a weekly alarm left
  ringing rings again next time. Before, the second alarm was marked as fired and lost.
- **Limits:** a sleeping or muted PC stays silent, and a PIP that is out of reach may ring as well (it knows its alarms).
- **Reminders and task start times** without a board stay a silent toast (the owner's choice): only an alarm makes a sound.
