# PIP project board

Kept by the project-manager session. One row per thread working in this checkout (all uncommitted, one shared
working tree). Numbers (migrations, ADRs, firmware version) and file owners are assigned in the claims registry
in the shared session notes; this page is the summary. Last update: 2026-12-08.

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
| design-audit | Every view gets the Today look; one focus item per tab (BRAND §5); Tasks upgrade; new Reminders view; click-through to home tabs | **done (2026-12-08 evening), gate 7 fixes in**: the reminders form remounted when "New reminder" set `?open=new` and wiped typed text (a real user bug; now `key={formKey}`, the button focuses the name); "Hide done" works with a done reminder open; `main()` records Playwright errors so `results.json` is always written; the Ctrl+K step waits for the shell. Its 2 back-to-back runs: run 2 22 flows / 43 views / 0 failures, run 1 one notes flake (e2e_notes.py:153 strict mode) -> notes-upgrade fixed :133 and :153 (`exact=True`). PM gate 8 green. Edits since gate 6: AppShell (Search button), DeviceView ("PIP device" + link chip, green dot), RemindersView (lint fix), BRAND.md §5, design_audit.md, verify_desktop_ui.py (reminders view, reminders_links flow, dark pass to `1440x900_dark/`). Most of its UI (Reminders route, SearchPalette, Tasks, Folder, Alarms) was already in the tree at gates 5-6 | TasksView, RemindersView, FolderView, TaskPanel, design_audit.md; shared: primitives.tsx, index.css, AppShell | Upcoming moved to upcoming-tab after edits were made: those edits are the base now. Touches many views others also touch (Calendar, Alarms, Device). |
| upcoming-tab | Upcoming view upgrade | **done** (reported 2026-12-08): UpcomingView rewritten, `calendar/agenda.py` buckets + `upcoming_bucket()`, `/agenda/upcoming` adds meeting items + host `now`, test_upcoming_view.py (3), E2E flows upcoming_empty + upcoming_flow; its own gate green | UpcomingView.tsx; edits in agenda.py, routes_desk.py, client.ts, verify_desktop_ui.py (also fixed 4 flows for other sessions' UI changes), design_audit.md (appended) | The running app needs `POST /api/v1/app/restart` for the host fields; until then the view falls back to the browser clock. |
| productivity | Research + build productivity features (review rituals, "unstick") | **stopped (session failed ~09:00 2026-12-08)**; was: in progress | review/*, routes_review.py, ReviewView, components/review/*, api/review.ts, docs/productivity_research.md; migration 019 | Wiring edits in main.py, App.tsx, AppShell.tsx, FocusView.tsx, verify_desktop_ui.py. |
| auto-update | Signed auto-updates with the user's permission; shareable scrubbed error reports | **stopped (session failed ~09:00 2026-12-08)**; was: in progress (`host/service/version.py` new) | its updater/report files; host pyproject version | Signing keys must never land in the public repo; error reports must scrub personal data (rule 9). |
| notes-upgrade | Notion-like notes (Markdown blocks); "Note" voice activity on PIP with local-AI cleanup | **done; long voice note host side done** (2026-12-08): editor + voice notes (ADR-054, migration 020); the E2E assert loosened. Then, at the user's request, "Record on PIP" from the app: disk recorder (notes/recording.py, 2-min pieces), /notes/record start/stop, PipRecorder.tsx (off until firmware 1.13.0), 8 tests. Its gate: pytest 493 + 1 skip, ruff 4 known, guardrails pass, E2E 27/0 (the Record-on-PIP step skips on 1.12.0). Then the Record-on-PIP step passed against device-sync's 1.13.0 sim (build/host_ds); /notes/record/start now pauses a running focus timer after PIP's ACK, as meetings do (PM checked: same RLock + timer_pause). PM gate run 6 green (2026-12-08) | notes/*, NotesView, components/notes/*, speech/spoken_activity.py, pipeline.py NOTE branch; migration 020; ADR-054 | Needs firmware (picker row, activity 7, golden) — firmware is device-sync's: one release 1.12.0. Protocol enum must match in pip_protocol.h and frames.py + a test. |
| meeting-questions | Chat in Recent, copy buttons, RAG for local AI | **done** (2026-12-08): ask.py retrieval inside an 8k budget, Kimi gets whole meetings, chats of kind `meeting` with sources, `/meetings/ask[/:id]` page, copy buttons; its gate green, PM gate run 3 green incl. the meetings E2E flow; real gemma4:e4b on a DB snapshot: 2.6k-5k prompt tokens | MeetingsView, MeetingChatView, AskPanel, lib/chats.ts, chats.py, meetings/ask.py, test_meeting_ask.py; migration 016; ADR-053. Also edited: routes_meetings.py, meetings/service.py, meetings/store.py, AskDay.tsx, App.tsx, AppShell.tsx, client.ts, types.ts, verify_desktop_ui.py, decisions.md, AGENTS.md, USER_MANUAL.md | MeetingsView is also on design-audit's list (marked "later" there). E2E flakes under load (many sessions running the GPU). |
| code-audit | Wiring/correctness audit; fixes in unowned code, reports bugs in owned areas to the PM | **stopped (session failed ~09:00 2026-12-08)**; was: started | none yet | Must route fixes in owned files to their owners, not edit them. |
| macos-port | Port PIP to macOS, production-ready (P1, P2, P5) | **done** (2026-12-08): built on the merged Mac commit ad892f0 (PIP.app + .dmg); part 2 of ADR-060: Unix-socket single instance with a lock, login item via Launch Services, BlackHole loopback for the PC-sound track, Apple-silicon memory for local-AI advice, macOS QoS for speech, Finder reveal, GPU pack hidden on a Mac, build_mac.sh signing + notarization + --release, dmg = PIP-<version>.dmg; manual-only CI workflow, no secrets in the file. Its Windows gate green (pytest 485 + 1 POSIX-only skip). USB files untouched. **Not verified here:** anything on a real Mac | new: platforms/**, capture/mac_audio.py, tools/build_mac.sh, tools/pip_mac.spec, tools/macos/**, tools/smoke_app.py, .github/workflows/build.yml (manual only), test_platform_mac.py; ADR-060. Edits: desktop.py, paths.py, webclient.py, capture/pc.py, speech/light.py, parakeet.py, gpu_pack.py, meetings/models.py, transport/usb_serial.py, tools/flash_board.py, pip_tray.pyw, requirements-runtime.txt, one function each in routes_meetings.py + routes_settings.py | Mac dmg = PIP-<version>.dmg, matches auto-update's ASSET_NAMES["macos"]; installing a Mac update is left to auto-update. flash_board.py / usb_serial.py must keep the flash gate, VID/PID check and open_serial(); coordinate with device-sync. Mac builds cannot be tested on this PC (needs a Mac or CI). |
| device-sync | Firmware catches up with the app; OTA to the board | **done, on the board** (2026-12-08): firmware 1.12.0 via in-app OTA over USB (ota_0), incl. the Note row. PM check through the running host: health TETHERED / USB_HARDWARE; fw_ver 1.12.0; same boot_id from uptime 144 s to 186 s, reset SW; heap 33.7 KB; 0 dropped chunks; ~19 FPS; framebuffer shows TODAY 0/3 with the same 3 items (09:00) as the app's /calendar. ctest 7/7, verify_rlcd 15/15, protocol + test_device_sync 21 passed. Tray host restarted on the user's OK: relinked TETHERED in ~8 s, the board kept its boot (uptime 283 s), screen unchanged, `/agenda/upcoming` now has `now` + buckets. **Firmware 1.13.0 built, not on the board** (user's request in its session): LISTEN `activity` (7 = note until stopped), RECORD_STOP 0x25 in both protocol files + tests, test_app 2123 checks, goldens unchanged; PM gate run 6 green. OTA is the user's call | firmware/**, golden/rlcd/**, pip_protocol.h, protocol/frames.py | Rule 7 version bump; OTA only via the in-app updater; hardware checklist (§7 AGENTS.md). |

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
| 1 (2026-12-08, all threads mid-work) | C build + ctest 7/7, verify_rlcd 15/15, tsc -p app: pass. ruff: the 4 known. pytest: 380 passed with the Parakeet GPU test deselected (it failed on GPU OOM from contention, fell back to Whisper; rerun when the GPU is quiet). eslint: 4 set-state-in-effect errors. vite build: UpcomingView.tsx:450 unused `today`. guardrails: fails only on the last E2E results (a meeting-questions run that timed out under load). | eslint AlarmsView:47, RemindersView:220 -> design-audit; review/ShutdownPanel:63, WeeklyReview:31 -> productivity; build -> upcoming-tab |
| 2 (2026-12-08) | pytest 465 passed, 2 failed (test_updates: private-key scan hit the guardrail's own regex; Mac update script built Windows paths when tested on Windows). ruff: 7 new findings. E2E: review flow broken by my first aria-label. | PM fixed all (owners stopped): guardrail regex `-{5}`, `updater.py` `as_posix()`, ruff in link.py / report.py / services.py / test_updates.py / test_check_wiring.py, ShutdownPanel aria-label = visible text |
| 3 (2026-12-08) | **Green except firmware.** pytest 467 passed; ruff 4 known; tsc, eslint, build pass; E2E 11 flows, 27 views, 0 failures; guardrails pass. ctest 6/7: `test_app` fails 2 checks (expects 5 voice-picker rows, now 6); verify_rlcd fails `12_voice_pick` (12.8 %, the new Note row; render looks right). Firmware still 1.11.1. | device-sync (stopped): update test_app.c:247-255, regenerate the voice-pick golden, bump to 1.12.0, OTA |
| 8 (2026-12-08, + gate 7 fixes) | **All green.** C build, ctest 7/7, verify_rlcd 15/15; pytest 494 + 1 POSIX-only skip; ruff 4 known; tsc, eslint, build; E2E run twice back to back: 22 flows / 43 views / 0 failures both times (incl. reminders_links, Record on PIP on the 1.13.0 sim, dark pass); guardrails pass on a fresh results.json; `main()` now records Playwright errors. Screenshots light + dark look right (Device link chip green). Cosmetic: in full-page shots of long pages the sidebar background stops at the viewport height. | - |
| 7 (2026-12-08, + design-audit's pass) | **E2E fails.** pytest 494 + 1 skip; ruff 4 known; tsc, eslint, build; ctest 7/7; verify_rlcd 15/15: pass. verify_desktop_ui stops in `reminders_links` (Playwright TimeoutError: "Create reminder" disabled, the name field empty after Enter in Tags). Guardrails said PASS only because the crashed run left the old `results.json` (main() catches only AssertionError). | design-audit: the flow/TagEditor fix + catch Playwright errors so results.json is always written |
| 6 (2026-12-08, + long voice note + firmware 1.13.0) | **All green.** C build, ctest 7/7, verify_rlcd 15/15 (goldens unchanged); pytest 494 passed + 1 POSIX-only skip; ruff 4 known; tsc, eslint, build pass; E2E 27 views / 0 failures, incl. "Record on PIP from the app -> Stop -> note opened by itself" on the 1.13.0 sim; guardrails pass. PM checked: frame 0x25 and activity 7 identical in pip_protocol.h and frames.py, both tested; 1.13.0 in both version places. Screenshots: the "Note saved" toast covers the page title (backlog 6); voice-note pages show the mic icon twice in the Notes list (backlog 6b). | - |
| 5 (2026-12-08, final tree) | **All green.** pytest 485 passed + 1 POSIX-only skip; ruff 4 known; tsc, eslint, build pass; E2E 27 views / 0 failures (incl. notes voice note, Upcoming, meetings, review); guardrails pass; ctest 7/7; verify_rlcd 15/15. After the run, notes-upgrade began the held long-voice-note work (`notes/recording.py` new, `speech/pipeline.py` edited, dormant). | - |

## Backlog (ranked)
1. ~~Finish firmware 1.12.0~~ done and on the board (2026-12-08).
1a. ~~Done, gate run 6 green; 1.13.0 not on the board (the user's call):~~ a long voice note from the app on PIP's mic, which needs firmware 1.13.0 (LISTEN's reserved field becomes `activity`, 7 = a note with no time limit; new frame 0x25 RECORD_STOP in both protocol files + tests; sim scenario). Asked for by notes-upgrade, ready to start in device-sync. No OTA without the user.
2. **Commit** once the gate is fully green: 55 files changed since the WIP commit f3dcf28, plus 14 new files.
3. **Error-report scrubber has no tests** (`host/service/reports/scrub.py`, privacy P4/P7): auto-update claimed
   `tests/unit/test_error_report.py` but never wrote it. Needs cases for names, task titles, transcripts, MAC, SSID,
   IP, user-name paths, keys.
4. Restart or close the other stopped threads (notes, design audit, productivity, auto-update, code audit, macOS port,
   meeting questions); each needs its own done report before the PM can sign it off.
5. Review page polish (from screenshots): "Shutdown complete at 09:11 a.m.." has a double full stop; the "First
   thing tomorrow" time field is cut off ("09:00 A"); an unscheduled open item shows the word "any" as its time.
6. Toasts ("Shutdown complete", "Note saved") sit over the page title on every view (top left, covers "Today", "Notes", "Upcoming", "Tasks").
6b. Notes list: a voice-note page shows the mic icon twice (before and after the title).
6d. ~~RemindersView "Hide done" with a done reminder open~~ fixed by design-audit.
6c. No permanent sim scenario for the note-recording screen (verify_rlcd counts 15 screens); covered by test_app + a one-off render.
7. Meetings focus item (design audit "later", now that meeting questions is done).
7b. Possible race: `GET /meetings/{id}` returned non-JSON once while a trim was being undone under load (`trimmed()` stats a file `untrim_audio()` unlinks; `meetings/service.py:297`). Not reproduced alone.
7c. `tools/check_private.py --all` flags 29 old, already pushed lines (planner templates, tests, sim scenarios, decisions.md:263) as matching the user's own data. Per-commit checks only see staged lines. Review them once.
8. AGENTS.md §9 + DB note (migrations now 001-020) once the threads land.
9. Production checklist P2-P8: Authenticode + Developer ID/notarization, Mac update apply path on a real Mac, iPhone app.

## Commit plan (gate run 8 green, 2026-12-08; waiting for the user's go)
Seven commits, in this order. Only the tree after the last one was gate-verified; the groups are split by file, so
an earlier commit on its own may not build. Leave out: `.claude/`, `artifacts/rlcd_acts/review2.png` and
`screens4.png` (scratch). Firmware 1.13.0 is in commit 1, the long voice note in commit 2.

1. **Firmware 1.12.0 + 1.13.0: the board catches up with the app; the app can record a note on PIP's mic (ADR-057, ADR-054)**: `firmware/`, `tests/unit/c/`, `tests/golden/rlcd/`,
   `artifacts/rlcd/`, `tests/protocol/test_protocol.py`, `host/service/protocol/frames.py`, `host/service/device/link.py`,
   `host/service/state/`, `host/service/alarms/nudges.py`, `tests/unit/test_device_sync.py`, `docs/device_sync.md`
2. **Notes editor, voice notes from PIP, Record on PIP from the app (ADR-054)**: `host/service/notes/`, `host/service/speech/pipeline.py`, `host/desktop_ui/src/api/notes.ts`, `host/desktop_ui/src/components/notes/`,
   `host/desktop_ui/src/components/SearchPalette.tsx`, `host/desktop_ui/src/views/NotesView.tsx`, `host/service/api/routes_desk.py`,
   `tests/unit/test_notes_editor.py`, `tests/unit/test_note_recording.py`, `tools/e2e_notes.py`, `tools/e2e_stack.py`
3. **macOS production pass: signing, notarization, BlackHole, Finder (ADR-060 part 2)**: `host/service/desktop.py`,
   `host/service/capture/pc.py`, `host/service/speech/light.py`, `host/service/meetings/models.py`,
   `host/service/api/routes_meetings.py`, `host/service/api/routes_settings.py`, `host/service/webclient.py`,
   `host/service/reveal.py`, `tools/build_mac.sh`, `tools/macos/`, `.github/workflows/build.yml`, `tests/unit/test_platform_mac.py`
4. **Signed updates and scrubbed error reports, work in progress (ADR-056)**: `host/service/updates/`, `host/service/reports/`,
   `host/service/api/routes_updates.py`, `tests/unit/test_updates.py`, `tools/release.ps1`, `tools/pip.spec`,
   `tools/installer/pip.iss`, `host/service/config.py`, `host/service/errors.py`, `host/desktop_ui/src/views/SettingsView.tsx`
5. **App views: Upcoming upgrade, Today look on Tasks/Reminders/Alarms/Device, review fixes**: `host/desktop_ui/src/views/`
   (Upcoming, Tasks, Reminders, Alarms, Device, Voice), `host/desktop_ui/src/components/` (FocusCard, review/, AppShell),
   `host/desktop_ui/src/api/types.ts`, `docs/design_audit.md`, `docs/BRAND.md`, `docs/productivity_research.md`
6. **Wiring audit fixes: MCP tools, duplicate-migration guard, meetings worker survives a failing job**:
   `host/service/mcp_server.py`, `host/service/storage/db.py`, `host/service/meetings/service.py`, `tests/unit/test_connected_apps.py`,
   `tests/unit/test_storage.py`, `tests/unit/test_check_wiring.py`, `tests/unit/test_meeting_actions.py`, `tests/support/fake_ollama.py`
7. **Wire it together; docs and the project board**: `host/service/main.py`, `host/service/services.py`,
   `tools/verify_desktop_ui.py`, `tools/check_guardrails.py`, `AGENTS.md`, `docs/decisions.md`, `docs/USER_MANUAL.md`,
   `docs/project_board.md`, and anything left in `git status` except the files above to leave out.
