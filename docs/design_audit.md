# Design audit: every view against the Today tab (Dec 2026)

The Today tab (`views/TodayView.tsx`, `components/SidePanels.tsx`) is the reference: large white panels (26 px) on
the cool paper page, a 28-34 px title, rows of 15 px / 500 with a 13 px line of time + kind pills under them, pastel
kind colours, no gridlines, 24-28 px of padding and one signal red that means today / now. The Calendar was redesigned
just before this audit and already speaks that language; its today column (`components/TimeGrid.tsx`) is the
reference for the focus treatment below.

Priorities: **P1** breaks the look or a promise of the brand (or loses the user); **P2** visibly different from
Today; **P3** polish. Status: **done** = changed in this pass, **later** = recommended, not done.

## The focus treatment (new, BRAND.md §5)

Each tab gives its single most important item the same treatment, borrowed as *principles* (one signal colour, the
number as the hero, a lit key, a meter, everything else quiet), not as anybody's look. Shared parts in
`components/ui/primitives.tsx`: `LitDot`, `Meter`, `FocusReadout`.

| Tab | The focus item | Hero readout | Meter | Status |
|---|---|---|---|---|
| Today | the step in focus (Now focusing) | time left on the pie | the pie itself (timer orange) | already |
| Upcoming | the next open item from now | its time | time until it, out of the time left today | handed to `upcoming-tab` |
| Calendar | today's column | today's number + the clock | the time-gone lane + now-line | already (reference) |
| Tasks | the task in focus, else the next task due | timer / due time | steps done | done |
| Reminders | the next reminder due | its time | time until it, within 24 h | done |
| Alarms | the next alarm to ring | its time, in big mono | time until it, within 24 h | done |
| Focus | the timer | time left | the pie | already |
| Folder pages | the folder's next open task | its due day / time | open vs done tasks | done |
| Meetings | a recording or transcription under way | elapsed / percent | transcription progress | later (another session works in Meetings now) |
| Device | the screen mirror | link state with a green status dot (status is never the red key) | none | done |

## View by view

### Upcoming (`views/UpcomingView.tsx`) - handed over to the `upcoming-tab` session (not changed in this pass)
Findings for that session to pick up:
- P1 **Rows cannot be opened.** A name does nothing; tasks, reminders, alarms and meeting items should open in their
  home tab. Use `hrefOf(item, date)` from `lib/links.ts` (the map every other page now uses).
- P2 Rows are 14 px / 600 in one line with the kind pill pushed to the far right and the time in a left column;
  Today puts the 15 px / 500 title first and the time + pills on a second line.
- P2 The checkbox only ticks; done items vanish with no way back, alarms show a plain dot, events use the today red
  for their time (red is for now/today only). Use Today's kind marks (`KindMark` in `TimeGrid.tsx`).
- P2 No focus item. Suggested: "Next up" with `FocusReadout` (hero = the next open item's time, caption "in 25 min"
  via `untilText`, meter = time until it within the rest of today).
- P3 Day headings 16 px; Today uses `SectionTitle` (18 px with a count chip); the panel could be `Sheet`.

### Calendar (`views/CalendarView.tsx`, `components/TimeGrid.tsx`)
- Already matches Today (just redesigned). P1 **the day panel's items did not lead to their home tab**: only the
  inline editor. Each row now has an "Open in Tasks / Reminders / Alarms / Meetings" link on hover, and the editors
  link there too (done). "Edit in Alarms" and "Open meetings" now open that very alarm / meeting (done).
- P3 Month cells show three names and "+n more" in muted 12 px; fine.

### Notes (`views/NotesView.tsx`) - out of bounds for this pass (another session owns it)
- P2 Restyle through shared tokens only. Recommended later: 28 px title, the note list as Today rows, notes in
  search (done: global search lists notes and opens them).

### Tasks (`views/TasksView.tsx`, `components/TaskPanel.tsx`)
- P2 The list layout drew every task as its own white box on the grey page (a "card per row" look Today avoids);
  now one white panel with plain rows that tint on hover, like Today (done).
- P2 Titles 14 px / 600; now 15 px / 500 with the 13 px meta line (done).
- P2 Board columns were grey wells on the grey page (low contrast), cards white; now white panels with soft-fill
  cards (done). Table rows had a line under every row (gridlines): removed, hover only (done).
- P2 The folder name was the only outlined tag in the app: now a neutral pill with a folder icon (done).
- P2 No focus item: the task in focus (or the next due) gets a readout with its steps meter (done).
- P3 The details panel was 16 px padded with a shadow; now the Today panel padding (done).

### Reminders - **had no home tab** (P1)
- New view `views/RemindersView.tsx` at `/reminders`, in the sidebar after Tasks: Overdue / Today / Upcoming / Done,
  the next reminder as the focus readout, and an editor on the right (name, date + time, note, tags, folder, done,
  make it a task, delete). `?open=<id>` deep-links, `?open=new` starts a new one (done). The host's
  `GET /reminders` now carries each reminder's tags (done).

### Brain Dump (`views/VoiceView.tsx`)
- P2 Scheduled items in the parsed plan were outlined boxes with a grey lower-case badge; now soft fills with the
  kind pill Today uses (done).
- P3 "Recent sessions" badges are lower-case status words; fine but could be pills (later).

### Focus (`views/FocusView.tsx`, `components/FocusCard.tsx`)
- Already the focus page. P3 "Step done!" broke the no-exclamation rule (done: "Step done").
- P3 The rescue preview is a definition list in a second card; could fold under the timer (later).

### Meetings (`views/MeetingsView.tsx`) - owned by the `meeting-questions` session; not changed in this pass
Findings for that session (or a later pass) to pick up:
- P2 Title 20 px / 800 with tight tracking; every other page uses 28 px / 700 (`PageHeader`).
- P2 The list/graph switch and the search scope are outlined; the rest of the app uses the segmented control (a
  `paper-2` well, the selected one white: `bg-surface text-ink shadow-card`).
- P2 The FindBox results list is an outlined box (`border border-line`); a white panel without the border matches.
- P3 Meeting rows 14 px; the row of a meeting being recorded or transcribed could carry a `Meter` and be the tab's
  focus item (see the focus table).

### Alarms (`views/AlarmsView.tsx`)
- P1 Alarms could not be deep-linked; Today and the Calendar now open `/alarms?open=<id>` with that alarm in the
  editor (done).
- P2 Times in 20 px / 900 (`font-black`): heavier than anything else in the app; now mono 22 px / 600 (done).
- P2 Every row showed four buttons; now the row opens the editor and Test / Delete show on hover (done).
- P2 No focus item: the next alarm as a hero readout with a meter of the time until it (done).

### PIP device (`views/DeviceView.tsx`)
- P2 Title said "Device" while the sidebar says "PIP device" (done). The link state gets a green status dot in the header (done); red stays for focus items.
- P3 Telemetry is a long definition list; could group into Link / Power / Health (later).

### Settings (`views/SettingsView.tsx`) - its update / error-report section is another session's
- P2 Section titles 24 px; now 28 px (done). The privacy note was an outlined box; now a soft fill (done).
- P3 The section list's "Settings" label repeats the page; fine.

### Folder pages (`views/FolderView.tsx`)
- P2 Section titles 14 px, rows 14 px, panels 16 px padding; now the Today panel and row sizes (done).
- P1 Reminders opened on the Calendar; they now open in Reminders (done).
- P2 No focus item: the next open task is lit (done).

### Everywhere
- P1 **Search:** there was no way to find an item across the app (Tasks and Meetings each had their own box). A
  search (Ctrl+K, or the magnifier at the top of the sidebar) now finds tasks, reminders, alarms, notes and
  meetings and opens each in its home tab (done).
- P2 Today's own side panels: a parked task now opens in Tasks; Tomorrow rows use the same links as Today (done).
- P2 One map from an item to its home tab (`lib/links.ts`, `hrefOf`) so every page links the same way (done).

## Recommended next (not done)

1. Meetings: a meter on the row of a recording or transcription, and that row as the tab's focus item (P2).
2. Notes: Today rows for the note list and a 28 px title (P2, once the notes work lands).
3. A "Done today" fold on Today (like the Calendar's) so finished rows stop pushing the open ones down (P2).
4. Keyboard: `j`/`k` to move through rows and `Enter` to open, on every list (P3).
5. Brain Dump: show the plan's items with the same rows as Today before they are saved (P3).
6. Device telemetry grouped into Link / Power / Health with a battery meter (P3).
7. Upcoming (for `upcoming-tab`): drag rows to another day as on Today (P3).
8. A reduced-motion check for the planning sweep and pulse dots already exists; keep new meters static (done).

## Upcoming: what the `upcoming-tab` session did, and what to do next (Dec 2026)

Done in `views/UpcomingView.tsx` (the hand-over list above, items 1-5, and recommendation 7):
- Groups: Overdue (on top, "No rush", one click "All to today"), Today, Tomorrow, This week (to Sunday, free days
  shown as drop targets), Later. The host gives each group a `bucket` (`calendar/agenda.py` `upcoming_bucket`),
  overdue items keep their note and importance, meeting items to decide are included, and `now` is the host's clock.
- Next up: `FocusReadout` with the next timed item's time as the hero, "in 25 min" and a meter over its last 3 hours;
  Done + Open beside it. Red only on Today and the lit key.
- Rows as on Today (kind mark you can tick, 15 px title that opens its home tab via `hrefOf`, time + pills + tags,
  the note's first line). Filters by kind and tag, search (`/`), quick add per day (task or reminder, optional time),
  done with Undo, snooze (later today / tomorrow / next Monday), drag a row onto another day, an encouraging empty
  state. Keyboard: `j`/`k` or arrows, `Enter`, `x`, `l`/`t`/`w`, `a`.

Recommended next (not done):
1. Show an item's length on the row and a day total ("3 h planned") so an overloaded day is visible before it comes (P2).
2. Snooze to a picked day and time (a small date popover), not only the three presets (P3).
3. Select several rows (Shift + click or `Shift+j`) and move or snooze them together (P3).
4. Remember the kind / tag filter between visits, like the Calendar keeps its view (P3).
5. A "Done today" fold under Today so ticked rows can be seen and reopened after the Undo notice has gone (P3).
6. Outside events: open the event itself (its own small editor or the provider's link), not only its day (P3).
