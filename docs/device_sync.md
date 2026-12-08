# Device sync: what the board shows of the app's newer features (firmware 1.12.0, ADR-057)

The companion app grew a lot in the 1.11 → 1.12 cycle (task board, folders, tags, priority, block lengths, reminder
notes, synced calendars, meeting action items on the calendar, the "today as a lit key" calendar, the spoken day
summary, end of day, Restart on the focus timer, voice notes). This page lists, feature by feature, what the PIP
board received, what it shows and what was decided to leave off the 400×300 1-bit screen.

Principle: the board is a **focus surface**, not a second app. It gets what helps the user act *now* (the next
thing, how much time is left, what matters) and leaves browsing and editing to the app.

## Gap list

| # | App feature | Before 1.12 on PIP | Gap | 1.12 |
|---|---|---|---|---|
| 1 | Synced calendar events (kind 4) and undecided meeting action items with a date (kind 3) on every day list (`/calendar`) | CALENDAR_SYNC `today` / `upcoming` held tasks, reminders and alarms only | The board's TODAY and the calendar page missed meetings from Outlook/Google and the action items the day summary asks about | Host merges events + meeting items into `today` and `upcoming` (same `day_items` order); PIP draws a calendar-sheet mark (event) and a diamond (to decide) |
| 2 | Priority (Important / High / Urgent) | not sent | An important task looked like any other | `today[].imp` (priority > 0); UI_UPDATE `important` for the task in focus. PIP marks it with `!` (board row, calendar page box, focus badge) |
| 3 | Reminder notes (details, what to bring) | nudge toast "Reminder: title" only | The note never reached the desk | UI_UPDATE `toast_detail` (≤ 60 chars) under the toast; the spoken nudge reads the note too |
| 4 | Today as a lit key, time readout, time-gone meter, done ring (`TimeGrid.tsx`) | calendar page: plain date headline + list, "now" tick in the list | No hero item, no sense of how much of the day is gone or done | Calendar page: date on an inverted (lit) band with "done/total"; a time readout + segmented meter of the user's day gone (day start → end, else the whole day); the **next item as the hero readout** ("NEXT · in 28 min", time + title in 16 px bold); the list below. Board: TODAY label shows "2/5" done. Counts come from CALENDAR_SYNC `today_done` / `today_total` (all of today, not just the 8 rows) |
| 5 | Focus item principles (one thing, a meter for time left) | focus/paused: big digits, time pie, progress bar | none (already there) | unchanged; the important `!` joins the step badge |
| 6 | Restart on the focus timer (app: full time again, paused) | voice only ("Focus: start over" → planner RESET) | No button | **KEY 2x on the Paused screen = Restart** (full time back, the step waits on the start screen; offline it is logged as a timer delta and reconciles). KEY 2x elsewhere still flips to the calendar. Host `apply_button` mirrors it (`restart`) |
| 7 | Spoken day summary (ADR-050) | voice only ("summarize my day") | No way to ask from the board without talking | **BOOT hold on the calendar page = read my day** (holding again stops it). Host: `apply_button` → `read_day` → `Services` starts/stops `DaySummary` on PIP. Offline: toast "Connect PC to hear your day" |
| 8 | Voice notes (notes-upgrade, ADR-054) | — | Needs a picker row | Picker gains **Note** (6th row) = AUDIO_START activity 7; wake-word "Note: …" selects it (`voice_activity` "NOTE"); `pip_activity_t` / `Activity` enums in both protocol files; PIP's note-taking listen act plays for it. Sim: `--mic <file>` streams a WAV/PCM as the microphone |
| 9 | Board columns (todo / doing), current task's stage | — | none needed | The focus screen *is* "doing"; the stage adds nothing on the desk. Not sent |
| 10 | Folders, tags, block length, recurrence, links | — | none needed | App-only (organising, not acting). Block length already shapes the calendar; the device times steps, not blocks |
| 11 | End of day (ADR-051) | shipped in 1.11 | — | unchanged |

## Wire changes (all additive; older firmware ignores the new keys, older hosts simply don't send them)

- CALENDAR_SYNC: `today[].imp` (bool), `today[].kind` 3 / 4, `upcoming[].kind` 3 / 4, `today_done`, `today_total`.
- UI_UPDATE: `important` (bool), `toast_detail` (string).
- AUDIO_START activity 7 = NOTE; new `pip_activity_t` (C) / `Activity` (Python) enums, checked against each other by
  `tests/protocol`.
- BTN_EVENT semantics: KEY DOUBLE while PAUSED = restart; BOOT HOLD (rescue) on the calendar page = read my day.
  No new frame type.

## Tests

Host: `tests/unit/test_device_sync.py` (every new field, restart and read-day buttons, meeting items + events in
the sync, payload sizes). C: `test_app` (CALENDAR_SYNC / UI_UPDATE parsing, Restart offline + tethered, read-day
toast, Note picker row + `voice_activity` "NOTE"). Goldens: idle, paused, calendar page, voice picker.
