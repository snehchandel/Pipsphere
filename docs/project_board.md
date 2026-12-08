# PIP project board

Kept by the project-manager session. One row per thread working in this checkout (all uncommitted, one shared
working tree). Numbers (migrations, ADRs, firmware version) and file owners are assigned in the claims registry
in the shared session notes; this page is the summary. Last update: 2026-12-07.

## End goal (set by the user)
Production-ready software that **installs on Windows and macOS**, plus an **iPhone app** that pairs with the desktop
app and sends recordings to it for transcription and summarization. Two more threads (macOS port, Apple app) may be
started by the user; they get rows here when they exist.

## Production readiness checklist
Status today, from the code (2026-12-07). Every thread is judged against these items in the table below.

| # | Item | Today | Gap |
|---|---|---|---|
| P1 | **Mac/Windows portability** | Windows only in places: `desktop.py` (WebView2 window, `CreateMutexW` single instance, `MessageBoxW`), `paths.py` (`%LOCALAPPDATA%` — no `~/Library/Application Support`), `capture/pc.py` + `daily/pc_audio.py` (`soundcard` WASAPI loopback; macOS has no loopback without a virtual device / ScreenCaptureKit), `speech/light.py` (Windows thread priority), `speech/stt.py` + `meetings/models.py` + `speech/gpu_pack.py` (CUDA/nvidia-smi only; Mac needs CPU / CoreML / Metal path), USB transport (COMx naming; macOS `/dev/cu.usbmodem*`), `tools/pip_tray.pyw`, `install_windows.ps1` | macOS port thread: a platform layer for window/tray/single-instance/data dir/priority, a Mac capture path, CPU/Metal speech defaults, serial port discovery by VID/PID only. |
| P2 | **Installers + signing / notarization** | Inno Setup `.exe` unsigned (Authenticode not set up); no Mac bundle | Windows Authenticode cert; macOS `.app` + `.dmg`, Developer ID signing, notarization + stapling, hardened runtime entitlements (mic, USB serial, network). |
| P3 | **Auto-update on both systems** | auto-update thread: Ed25519-signed manifest, Windows installer path | Per-platform assets in the manifest; Mac apply path (replace the .app / Sparkle-style); firmware updates keep going through the app. |
| P4 | **Crash / error reporting** | `errors.log` + `event_log`; auto-update thread adds shareable scrubbed reports | Scrubber must cover names, tasks, transcripts, MAC, SSID, IP, paths with the user name; opt-in send only; tests on the scrubber. |
| P5 | **First-run setup** | Onboarding wizard in the app; PIP setup hotspot + pairing (ADR-045) | Mac: mic / Local Network / USB permission prompts explained in the wizard; no Kimi key → clear state; GPU pack optional. |
| P6 | **Data migration** | Numbered SQLite migrations (001–020 claimed), `--import-data` for repo → packaged | Migration numbers kept unique across threads (claims.md); a migration test from the last released DB; Windows → Mac data move documented. |
| P7 | **Privacy** | Public repo guard (`check_private.py`), secrets in keyring, local-first AI | iPhone pairing must reuse the keyed API (ADR-042) with TLS (ADR-043); error reports scrubbed; no telemetry without consent. |
| P8 | **iPhone app** | Phone page `/phone` records over `WS /ws/record` (ADR-043) | Native app thread: pairing with the desktop (QR + key), background-safe recording, upload/resume, transcription + summary on the desktop. |

## Threads

| Thread | Goal | Status | Owns (single owner) | Risks |
|---|---|---|---|---|
| design-audit | Every view gets the Today look; one focus item per tab (BRAND §5); Tasks upgrade; new Reminders view; click-through to home tabs | in progress (`docs/design_audit.md`) | TasksView, RemindersView, FolderView, TaskPanel, design_audit.md; shared: primitives.tsx, index.css, AppShell | Upcoming moved to upcoming-tab after edits were made: those edits are the base now. Touches many views others also touch (Calendar, Alarms, Device). |
| upcoming-tab | Upcoming view upgrade | started | UpcomingView.tsx | Starts on top of design-audit's uncommitted edits. |
| productivity | Research + build productivity features (review rituals, "unstick") | in progress | review/*, routes_review.py, ReviewView, components/review/*, api/review.ts, docs/productivity_research.md; migration 019 | Wiring edits in main.py, App.tsx, AppShell.tsx, FocusView.tsx, verify_desktop_ui.py. |
| auto-update | Signed auto-updates with the user's permission; shareable scrubbed error reports | in progress (`host/service/version.py` new) | its updater/report files; host pyproject version | Signing keys must never land in the public repo; error reports must scrub personal data (rule 9). |
| notes-upgrade | Notion-like notes (Markdown blocks); "Note" voice activity on PIP with local-AI cleanup | in progress | notes/*, NotesView, components/notes/*, speech/spoken_activity.py, pipeline.py NOTE branch; migration 020; ADR-054 | Needs firmware (picker row, activity 7, golden) — firmware is device-sync's: one release 1.12.0. Protocol enum must match in pip_protocol.h and frames.py + a test. |
| meeting-questions | Chat in Recent, copy buttons, RAG for local AI | reports backend, ADR-053, UI, unit tests, lint/build done; E2E re-run pending (timed out at trim re-transcription under load) | MeetingsView, MeetingChatView, AskPanel, lib/chats.ts, chats.py, meetings/ask.py, test_meeting_ask.py; migration 016; ADR-053. Also edited: routes_meetings.py, meetings/service.py, meetings/store.py, AskDay.tsx, App.tsx, AppShell.tsx, client.ts, types.ts, verify_desktop_ui.py, decisions.md, AGENTS.md, USER_MANUAL.md | MeetingsView is also on design-audit's list (marked "later" there). E2E flakes under load (many sessions running the GPU). |
| code-audit | Wiring/correctness audit; fixes in unowned code, reports bugs in owned areas to the PM | started | none yet | Must route fixes in owned files to their owners, not edit them. |
| device-sync | Firmware catches up with the app; OTA to the board | started | firmware/**, golden/rlcd/**, pip_protocol.h, protocol/frames.py | Rule 7 version bump; OTA only via the in-app updater; hardware checklist (§7 AGENTS.md). |

## Firmware order
1. device-sync owns every firmware file and the RLCD goldens.
2. notes-upgrade's device part (activity 7 "Note", picker row) goes into the same 1.12.0 build: notes-upgrade
   either hands device-sync the spec, or edits those files only after device-sync says it is clear.
3. One OTA to the board, then the PM checks health / diagnostics / framebuffer / app data on the device.

## Integration gate (PM runs it whenever a thread reports done)
pytest · ruff (4 known findings) · tsc + eslint + vite build · host C build + ctest · sim render-all +
verify_rlcd --strict · verify_desktop_ui · check_guardrails --skip-builds · look at artifacts/desktop/1440x900.

| Run | Result | Routed to |
|---|---|---|
| (first run pending) | | |

## Backlog (ranked)
1. Commit what is already done (tasks board/folders/tags, calendar redesign, reminder notes, today highlight) once
   the gate is green — 58+ modified files are uncommitted and every thread is building on them.
2. Meetings focus item (design audit "later", after meeting-questions is done).
3. AGENTS.md §9 status update for everything above once it lands (migrations now go to 020+).
