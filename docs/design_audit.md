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

---

## v3 redesign brief: audit of the running app, before any change (15 Dec 2026)

Measured against the v3 desktop redesign brief (rail + top bar, compact density, one focal point, one of each
component). Nothing has been changed yet: this section is the "before" for every view and the list of proposed
changes, to be agreed with the owner first. Method: the working tree's UI built and served by a test host with
fictional data (14 tasks, 5 reminders, 2 alarms, 5 events, 3 notes, 2 meetings), Playwright + Edge at 1920 × 1080,
light and dark, an 8 px Gaussian blur for the squint test, and a scan of `host/desktop_ui/src`. Screenshots, blurred
copies and `measure.json`: `artifacts/desktop/design_audit_v3/` (gitignored).

### Where the brief is already out of date
- The selected note is no longer a red rectangle: it is a white raised row (a fourth selected style, still not the
  one the brief asks for).
- Below 1024 px the sidebar already collapses to an icon rail (`AppShell.tsx`, `lg:` breakpoint), so part of §5.1 exists.
- Reminders has the same floating "New" bar as the Calendar (the brief names only the Calendar).
- The previous pass of this audit (above) *added* a hero readout (`FocusReadout`) to Upcoming, Tasks, Reminders and
  Alarms. The v3 brief removes them (§4.6, I10). This is a direct reversal and needs the owner's yes (D9 below).

### Shell, measured
| What | Now | Brief |
|---|---|---|
| Navigation width | 212 px, tagline, Recent list | 48 px rail |
| Page header | 34 px / 700 title + 15 px subtitle, ~90 px, then a separate toolbar row | one 36–40 px top bar |
| Ask PIP | fixed pill 159 × 56 at bottom-right on every view, over content | right panel, pushes content |
| Notices (alarm, planning, error, ack, confirm, recording) | fixed at the top-left, over the page title | bottom-right toast region |
| Panel radius / padding | 26 px / 20–28 px | 12 px / 12 px |
| Type scale | 13 / 15 / 16 / 18 / 24 / 34 / 40 px in use | 11–12 / 14 / 15 / 28–32 |

### Code, measured (`host/desktop_ui/src`)
- 202 arbitrary radii (`rounded-[Npx]`) with 14 different values (3–28 px), plus the 26 px tokens. Brief: 4, 6, 8, 12, full.
- 41 native `<select>` in 16 files, 29 native date/time inputs in 12 files, 26 native checkboxes in 18 files,
  4 native `<audio>` players. (Hard limit §3.9.)
- `window.confirm` for a single task, reminder, alarm and note (`TaskPanel.tsx:275`, `RemindersView.tsx:190`,
  `AlarmsView.tsx:110`, `NotesView.tsx:140`). (Hard limit §3.1; the folder delete may keep a dialog.)
- About ten local time formatters (`clock`, `fmtTime`, `localHhmm`, `clockOf`, `localTime`, `hhmmOf`… in
  `UpcomingView`, `RemindersView`, `SidePanels`, `TimeGrid`, `ItemBlock`, `links.ts`, `utils.ts`…), giving three
  shapes on screen: `07:00 a.m.` (Today, Upcoming, Reminders), `7:00 a.m.` (Calendar), `09:30` (Tasks, Review, Alarms).
- Seven hand-made kind checkboxes (`TasksView`, `RemindersView`, `FolderView`, `SidePanels`, `TimeGrid`,
  `BlockEditor`, `ItemBlock`). `KindDot` is defined and unused.
- Two tag styles: `Badge` (short radius, 57 uses) and `Pill` (round, 36 uses); `CardTitle` (49) and
  `SectionTitle` (8) are two section-title styles; `PageHeader` used in 8 views, hand-made titles in the rest.
- `Button` has 8 variants; `secondary` is a 2 px ink outline (hard limit §3.4) and is used once.
- 41 inline `style={{}}` in 15 files: most are geometry (TimeGrid positions, dial sizes) and may stay; hex colours only
  in `RlcdMirror.tsx` (canvas, fine) and `meetingFormat.ts` (speaker colours, should be tokens).
- No gradients anywhere yet (§3.5 holds trivially).

### Today (`views/TodayView.tsx`)
Before: first item at ~570 px; 8 items visible; squint: **fail** (the filled red date tile dominates; no primary action).
- P1 [§2.3] No primary action on screen; "Open Focus" is a text link inside an empty 170 px panel.
- P1 [I11] Today's date is a filled red block 56 × 92 px, the largest saturated shape on the view.
- P2 [§4.1] Title block + month row + 92 px date strip + greeting band + idle focus panel before the first item.
- P2 [§6] Two-line rows (63 px) whose second line repeats a kind pill on every row.
- P2 [I3] Times as `07:00 a.m.`; the alarm chip in the header says `07:00`.
Proposed: top bar "Today · Dec 15" with counts as muted numbers (drops the greeting band), **Start focus** as the
primary, 32 px one-line date strip with a red numeral + underline, idle focus as one 40 px line, items as 32 px `ListRow`s.

### Upcoming (`views/UpcomingView.tsx`)
Before: first item at ~445 px; ~9 rows in the reading column; squint: **fail** (`07:00 a.m.` hero for a wake-up alarm
7 h away while 4 items are overdue).
- P1 [I10] Hero is a time of day, not a live value.
- P2 [I1] Kind filter is a third segmented style (white well, white selected); tags are a separate row.
- P2 Two columns of panels (Overdue/Today left, This week right) instead of one list with sticky group headers.
- P3 The subtitle asks to connect a calendar and a button says it again; "Pip" is printed after each Event pill as its source.
Proposed: drop the hero, kinds as top-bar tabs with counts, one Tags dropdown, search in the bar, one list with sticky
Overdue / Today / Tomorrow / This week / Later headers, the first actionable row lit (G5) with "in 25 min".

### Calendar (`views/CalendarView.tsx`, `components/TimeGrid.tsx`)
Before: grid starts at ~235 px; ~76 px per hour, ~10.5 hours visible; squint: **fail** in both themes (solid red
header 515 × 50 px and a full-height tinted column; in dark the header is a bright coral block).
- P1 [I11] Solid red day header and tinted today column.
- P1 [§3.7] Floating "New · Event · Task · Reminder · Alarm" bar over the grid.
- P2 Zoom percentage control; time zone and week number as a subtitle.
Proposed: range as the title, Day / 3 days / Week / Month as tabs, **New** as the primary with a kind menu, red numeral +
now-line only, 44 px hours (12+ visible), zoom moved to a compact / comfortable choice in the view menu.

### Notes (`views/NotesView.tsx`, `components/notes/*`)
Before: editor text at ~280 px; squint: **fail** (black "New page" bar).
- P1 [§3.7] Floating format bar at the bottom of the editor.
- P2 [I5] "Notes" title inside the navigator panel; the page title sits in a second panel.
- P2 [I8] Folder name under a page in monospace ("Garden"); folder chooser is an outlined dropdown; "Add a tag" is dashed.
- P2 [I2] Selected page is a white raised row (a fourth selected style).
- P2 3 native selects (cover, folder, sort).
Proposed: 240 px collapsible navigator with a `PanelHeader`, **New page** in the top bar, Record secondary, format bar
attached to the editor top or on selection, one `Pill` style, standard selected row.

### Tasks (`views/TasksView.tsx`)
Before: first row at ~452 px; 9 rows visible (65 px each); squint: **fail** (black Focus on the hero + black "+" on
New task, equal-weight two-line rows).
- P1 [§3.6] Two filled controls: the "+" circle on New task and Focus on the hero.
- P1 [I10] "First up" hero shows `Dec 9`, a date weeks overdue, as a 40 px numeral.
- P2 Full-width "New task" panel (72 px); Group and Sort are native selects.
- P2 [I13] "Focus" on every row; "Added here" source pill on every row; "0/3 steps" as text.
- P2 Priority 2 reads "High" here and "Important" on Today/Upcoming for the same task.
Proposed: top bar with List / Board / Table tabs and **Add task** (inline composer row), sort/filter as icon dropdowns,
no hero, first row lit, Focus on hover/Enter, steps and source as icon columns, Done collapsed on the board.

### Reminders (`views/RemindersView.tsx`)
Before: first row at ~345 px; 6 rows; squint: **fail** (`01:15 p.m.` hero 13 h away; floating New bar).
- P1 [§3.7] Floating New bar under the list; P1 [§3.1] delete via `window.confirm`.
- P1 [I10] Hero time of day with a red meter.
Proposed: next reminder as the lit first row, `ListRow`s, New as the primary in the top bar.

### Brain Dump (`views/VoiceView.tsx`)
Before: squint: **fail** (black "Brain dump" mode beside a disabled primary).
- P1 [§3.6/I1/I6] Selected mode is a solid black button, a fourth segmented style.
- P2 [§5.4] Empty "Parsed plan" panel ~800 × 400 px; empty "Recent sessions" box.
Proposed: full-width composer, destination as `Segmented`, **Break it down** the only filled button, Parsed plan a
side panel that opens when there is a plan.

### Focus (`views/FocusView.tsx`) - not in the brief's screenshots
Before (idle): squint: **fail** (nothing to look at).
- P2 [§4.1] One empty panel ~1090 × 950 px with a one-line message; "Focus" is both the page title and the panel title.
Proposed: idle = one line + **Start focus**; running = the timer (G2) as the focal point.

### Review (`views/ReviewView.tsx`, `components/review/*`)
Before: first row at ~413 px; 10 rows (44 px); squint: **pass** ("Shut down for today").
- P1 [§3.9] Native time input clipped to `09:00 A`; native select and checkbox.
- P2 [I1] Tabs are a fifth segmented style (bordered container).
- P2 [I13] Tomorrow / Park / Done as words on every row; "any" for untimed items; kind pills on every row.
Proposed: tabs in the top bar, hover/keyboard actions (`t`, `p`, `d`), a clock icon column, custom controls.

### Meetings (`views/MeetingsView.tsx`, `components/MeetingReview.tsx`)
Before: first utterance at ~224 px; ~10 utterances visible (65 px each); squint: **fail** (two black buttons).
- P1 [§3.6] Two filled buttons: "New recording" and "Generate note".
- P1 [§3.9] Native `<audio>`, native speed select, native "Follow" checkbox; 37 native selects on the view.
- P2 About ten outlined dropdowns across two toolbars, including two separate "Copy" menus.
- P2 Two-line utterances (speaker line + text line) even for one-line text; the speaker name repeats on consecutive lines.
Proposed: **New recording** the only primary, "Generate note" secondary, one overflow (Copy + Export), speakers as a
count chip, summary settings in one popover, one line per utterance with a fixed time column, custom `AudioPlayer`.

### Alarms (`views/AlarmsView.tsx`)
Before: first row at ~345 px; squint: **fail** (`07:00` hero with a red meter).
- P1 [§3.9] Native time and date inputs (`yyyy-mm-dd`), three native selects, native checkbox; [§3.1] `window.confirm`.
- P2 The "New alarm" form is always open as a full panel.
Proposed: next alarm as the lit row, editor as a side panel on selection, custom inputs.

### PIP device, Settings
Not fully audited: the device view without a board is one panel and a "Connect a PIP" button (one filled, passes);
Settings has one filled button ("Send error report") in General. Both use the 34 px title and 26 px panels.
Not verified: a running focus step, a recording in progress, a reminder card firing, 125–200 % scaling, snapped half
width, Windows contrast themes. These need a live board or more set-up.

### Gradient stops (D2), measured
| Token | Light | Dark | Text on it | Lowest contrast |
|---|---|---|---|---|
| `--grad-action` | `#a81d14` → `#d6300e` | `#ff6a5c` → `#ff6a1f` | white / `#1a0c0a` | 4.90 : 1 / 6.66 : 1 |
| `--grad-live` | `#c42318` → `#f24a00` (no text on it) | `#ff6a5c` → `#ff6a1f` | none | non-text: 3.65 : 1 on white |
| `--grad-glow` | `#f24a00` at 10 % | `#ff6a1f` at 10 % | none | n/a |
White text on pure `timer` orange is 3.65 : 1 (fails), so the light action gradient stops at `#d6300e`.

## v3 redesign: after (15 Dec 2026)

Built with the default for every open decision (D1–D10, ADR-069). Same method as the "before" above: the working
tree's UI on the test host with the same fictional data, Playwright + Edge at 1920 × 1080, light and dark, blurred
copies for the squint test.

### Shell and code, measured
| What | Before | After |
|---|---|---|
| Navigation | 212 px sidebar | 48 px rail (Ctrl+B: 200 px with a folded "Pinned and recent") |
| Page header | ~90 px title block + a toolbar row | one 40 px top bar, the view's one primary on the right |
| Ask PIP | floating pill over content | 380 px side panel that pushes the view, collapsed |
| Notices | top-left, over the title | bottom-right region |
| Panels | 26 px corners, 20–28 px padding | 12 px / 12 px (8 px for lists) |
| Arbitrary radii `rounded-[Npx]` | 202 | 0 |
| Native select / date-time / checkbox / audio controls | 41 / 29 / 26 / 4 | 0 / 0 / 0 / 0 |
| `window.confirm` for one item | 4 | 0 (the folder delete keeps one, allowed) |
| Borders or rings of 2 px | many | 0 |
| Filled buttons per view (outside dialogs) | up to 3 | 1 (Settings: 0) |

### First item and rows (1920 × 1080, light)
| View | First row (before → after) | Rows | Squint (after) |
|---|---|---|---|
| Today | ~570 px → ~200 px (after the date strip and Now focusing) | 32 px | pass: Start focus + the lit next item |
| Upcoming | ~445 px → 128 px | 32 px, 24 in view | pass: the lit next item |
| Tasks | ~452 px → 128 px | 32 px, 14 in view | pass: Add task + the lit first row |
| Reminders | ~345 px → 92 px | 32 px | pass |
| Alarms | ~345 px → 92 px | 32 px | pass |
| Meetings | ~224 px → 130 px | one line per transcript line, 34 px | pass: New recording |
| Notes | ~280 px → editor under a docked 36 px format bar | | pass: New page |
| Calendar | grid at ~235 px → ~135 px, 44 px an hour (14+ hours visible) | | pass: red numeral + now-line only |
| Brain Dump | | | pass: Break it down, no empty plan panel |
| Focus, Review | | | pass |

### What changed, by finding
- Today: greeting band, hero and idle focus panel gone; Now focusing is one row (lit while running); date strip one
  32 px line with a red numeral + underline; Parked and Tomorrow fold.
- Upcoming, Tasks, Reminders, Alarms: hero readouts removed (D9), the next item is the lit row (G5); kind pills off
  rows (D8); deletes with Undo.
- Calendar: floating New bar → top-bar split button; no zoom; overlapping blocks share lanes per overlap cluster; the
  editor sits in the side panel, which opens only when asked.
- Notes: New page in the top bar (Ctrl+N), format bar docked, page delete with Undo, selected page = accent-soft.
- Meetings: List/Graph tabs and New recording in the top bar, the shared AudioPlayer, one-line transcript rows.
- Brain Dump: Segmented destination, one primary (Break it down → Accept all), plan panel only with a plan.
- Keyboard: j/k between rows and Delete on a focused row (shell-wide), Ctrl+N in Tasks and Notes.

### Not verified
A running focus step and a recording in progress on the real board, a reminder card firing, 125–200 % scaling,
snapped half width, Windows contrast themes, a screen reader pass.
